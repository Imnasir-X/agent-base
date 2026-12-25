"""Turn logged runs into SFT data for MAI-UI: the same prompt the adapter sends, with the right action as the target.

  python export_sft.py                         logs/real_*.jsonl and demo_*.jsonl -> data/sft/{train,val}.jsonl + images/
  python export_sft.py LOG... --out DIR --val 0.1 --unchecked

Each sample is one step: the system prompt, the task, the last HARNESS_VLM_HISTORY
replies as assistant turns (a person's answer to a question follows it as a user turn),
the screenshot, and the target reply
"<thinking>..</thinking><tool_call>{"name": "mobile_use", ...}</tool_call>" with
coordinates on the 0-999 grid. It is built with model_local_vlm.messages, so
training sees exactly what inference sends. History replies carry "loss": false:
only the last assistant message is the target (it is the only one with its screenshot).

What is kept (bad data hurts more than less data):
- episodes the app checks judged successful (eval_real's task_end); with
  --unchecked also episodes that only reached "completed" (phone runs)
- never a held-out task of tasks_real.json or tasks_gen.json, so held-out scores stay honest
- steps that worked: failed, refused, model-fallback and waiting turns are left
  out; a step that changed the page but has no MAI-UI action (goto, select,
  fill_secret) ends the episode there, so no later sample has a gap
- a harness "type" into a field not clicked just before becomes two samples on
  the same screenshot: click the field, then type (MAI-UI types into focus)
- every target is parsed back with mai_ui.parse and grounded: a click must snap
  to the same element the run clicked, or the sample is dropped
When the run was made by MAI-UI itself and its own reply passes that check, its
own words are the target; else the policy's own "reason" for the action (a teacher
model gives one) is the thought; else a short thought is written from the action.
Each sample has "meta" for data_quality.py: url, step, action, target box, screen
size, where the thought came from, "recovery" (the step right after a failed one)
and "safety" (the safety decision on that turn, when it was not a plain allow).
Train and val are split by task id, so a task's samples are all on one side.
"""
import argparse
import hashlib
import json
import os
import shutil
from collections import Counter
from pathlib import Path

from PIL import Image

import config
import mai_ui
import model_local_vlm as vlm
from episode import COMPLETED
from grounding import snap

FORMAT = "mai-ui-sft/1"


class Skip(Exception):
    """This step cannot become a sample; the message says why."""


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def heldout_ids() -> set[str]:
    """Held-out tasks of both suites: tasks_real.json (all but "dev") and tasks_gen.json (all but "train")."""
    import taskgen
    tasks = json.loads((config.ROOT / "tasks_real.json").read_text(encoding="utf-8"))
    return {t["id"] for t in tasks if t.get("split") != "dev"} | {t["id"] for t in taskgen.load() if t.get("split") != "train"}


def judge(rows: list[dict], unchecked: bool, heldout: set[str]) -> tuple[bool, str]:
    task = next((r for r in rows if r["kind"] == "task"), {})
    if task.get("id") in heldout:
        return False, "heldout"
    end = [r for r in rows if r["kind"] == "task_end"]
    if end:
        judged_by = "person" if end[-1].get("judge") == "person" else "checked"  # a demo on a site with no checks
        return (True, judged_by) if end[-1].get("success") else (False, "failed_checks")
    statuses = [r for r in rows if r["kind"] == "status"]
    if not statuses or statuses[-1].get("status") != COMPLETED:
        return False, "not_completed"
    return (True, "unchecked") if unchecked else (False, "unchecked")


def turns(rows: list[dict]) -> list[tuple[dict, dict]]:
    outcomes = {r.get("turn_id"): r for r in rows if r["kind"] == "outcome"}
    return [(r, outcomes[r["turn_id"]]) for r in rows if r["kind"] == "intent" and r.get("turn_id") in outcomes]


def safety_by_turn(rows: list[dict]) -> dict:
    """turn_id -> the safety decision logged between that turn's intent and outcome, when it was not a plain allow."""
    out, current = {}, None
    for row in rows:
        if row["kind"] == "intent":
            current = row.get("turn_id")
        elif row["kind"] == "safety" and current is not None and (row.get("decision") != "allow" or row.get("risky")):
            out[current] = row.get("reason") or row.get("decision")
    return out


def own_reason(action: dict) -> str:
    """The policy's stated reason for this action (a teacher model gives one), cleaned; '' if none."""
    words = " ".join(str((action.get("params") or {}).get("reason") or "").split())
    return words[:300] if len(words) >= 8 and "<" not in words else ""


def worked(intent: dict, outcome: dict) -> bool:
    actions = intent.get("actions") or []
    if not actions or any((a.get("params") or {}).get("fallback") for a in actions):
        return False
    if actions[0]["type"] == "ask_user" and outcome.get("error") in (None, "waiting_user"):
        return True
    results = outcome.get("results") or []
    return not outcome.get("error") and len(results) == len(actions) and all(r.get("success") for r in results)


# one action -> MAI-UI ------------------------------------------------------------
def _elements(boxes: dict) -> list[dict]:
    return [{"id": int(k), "x": v["box"][0], "y": v["box"][1], "w": v["box"][2], "h": v["box"][3], "text": v.get("text", "")}
            for k, v in boxes.items()]


def _grid(value: float, size: float) -> int:
    return max(0, min(mai_ui.SCALE, round(value / size * mai_ui.SCALE)))


def click_point(target: int, boxes: dict, width: int, height: int) -> list[int]:
    """A 0-999 point that the harness grounds back to target: the centre, else another point inside the box."""
    if str(target) not in boxes:
        raise Skip("click target box not logged")
    x, y, w, h = boxes[str(target)]["box"]
    elements = _elements(boxes)
    tries = [(0.5, 0.5)] + [(fx / 6, fy / 6) for fy in range(1, 6) for fx in range(1, 6)]
    for fx, fy in tries:
        point = [_grid(x + fx * w, width), _grid(y + fy * h, height)]
        px, py = mai_ui.to_page(point, width, height)
        found = snap(px, py, elements)
        if found and found["id"] == target:
            return point
    raise Skip("no point grounds back to the target")


def thought(args: dict, boxes: dict, target: int | None) -> str:
    kind = args["action"]
    element = boxes.get(str(target)) or {} if target is not None else {}
    label, field = (element.get("text") or "").strip(), element.get("tag") in ("input", "textarea", "select")
    if field:  # a field's text also holds what is typed in it: use its own label (older logs: the first words)
        label = (element.get("label") or "").strip()[:40] or " ".join(label.split()[:2])[:40]
    if kind == "click":
        if not label:
            return "The next step is to click the target element."
        return f"Click the '{label}' field to type into it." if field else f"The next step is to click '{label}'."
    if kind == "type":
        return "The field is focused, so type the text" + (" and submit it." if args["text"].endswith("\n") else ".")
    if kind == "system_button":
        return "Press Enter to submit." if args["button"] == "enter" else "Go back to the previous page."
    if kind == "swipe":
        return "Scroll to see more of the page."
    if kind == "wait":
        return "Wait for the page to finish loading."
    if kind == "answer":
        return "The page shows what the task asks for, so answer."
    if kind == "terminate":
        return "The task is complete."
    return "I need more information from the user to continue."


def to_mai(action: dict, boxes: dict, width: int, height: int, focus: int | None) -> list[tuple[dict, int | None]]:
    """(MAI-UI arguments, element id) for one harness action; a type into an unfocused field gets a click first."""
    kind, params = action["type"], action.get("params") or {}
    if kind == "click_element":
        return [({"action": "click", "coordinate": click_point(params["id"], boxes, width, height)}, params["id"])]
    if kind == "click_xy":
        return [({"action": "click", "coordinate": [_grid(params["x"], width), _grid(params["y"], height)]}, None)]
    if kind == "type":
        target = params.get("id")
        if target is None:
            raise Skip("type without a field")
        text = str(params.get("text", "")) + ("\n" if params.get("submit") else "")
        first = [] if focus == target else [({"action": "click", "coordinate": click_point(target, boxes, width, height)}, target)]
        return first + [({"action": "type", "text": text}, target)]
    if kind == "key" and str(params.get("key", "")).lower() == "enter":
        return [({"action": "system_button", "button": "enter"}, None)]
    if kind == "back":
        return [({"action": "system_button", "button": "back"}, None)]
    if kind == "scroll" and params.get("direction") in ("up", "down"):
        return [({"action": "swipe", "direction": "up" if params["direction"] == "down" else "down"}, None)]
    if kind == "wait":
        return [({"action": "wait"}, None)]
    if kind == "done":
        answer = params.get("answer")
        return [({"action": "answer", "text": str(answer)} if answer else {"action": "terminate", "status": "success"}, None)]
    if kind == "ask_user":
        return [({"action": "ask_user", "text": str(params.get("question", ""))}, None)]
    raise Skip(f"no MAI-UI action for {kind}")


def reply(args: dict, words: str) -> str:
    call = json.dumps({"name": "mobile_use", "arguments": args}, ensure_ascii=False)
    return f"<thinking>\n{words}\n</thinking>\n<tool_call>\n{call}\n</tool_call>"


def same_action(text: str, want: dict, boxes: dict, width: int, height: int, focus: int | None, target: int | None) -> bool:
    """Parse a reply as the adapter would and check it drives the harness to the same action."""
    try:
        _, (got,) = mai_ui.parse(text, width, height, focus)
    except (mai_ui.ParseError, ValueError):
        return False
    if want["action"] == "click":
        if target is None:
            return got["type"] == "click_xy"
        found = snap(got["x"], got["y"], _elements(boxes)) if got["type"] == "click_xy" else None
        return bool(found) and found["id"] == target
    if want["action"] == "type" and focus != target:
        return False
    return got == mai_ui.to_actions(want, width, height, focus)[0]


# episodes -> samples ------------------------------------------------------------
def _rejected(intent: dict, outcome: dict, focus: int | None, safety_reason: str = "") -> dict | None:
    """The failed step as a reply on its screenshot, for a preference pair; None if it cannot be written."""
    seen, actions = intent.get("observation") or {}, intent.get("actions") or []
    raw = Path(seen.get("raw") or "")
    if len(actions) != 1 or not raw.exists() or any((a.get("params") or {}).get("fallback") for a in actions):
        return None
    with Image.open(raw) as shot:
        width, height = shot.size
    try:
        args, target = to_mai(actions[0], seen.get("boxes") or {}, width, height, focus)[-1]
    except Skip:
        return None
    text = reply(args, own_reason(actions[0]) or thought(args, seen.get("boxes") or {}, target))
    return {"text": text, "image": hashlib.sha1(raw.read_bytes()).hexdigest(), "why": safety_reason or outcome.get("error") or "failed",
            "action": args["action"]}


def _retract(out: list[dict], url: str) -> int:
    """Drop the samples on the refused commit's page (a form filled for it) and, if there were any, the click that opened
    that page; returns how many. A plain navigation to the page, with nothing filled, stays: it was needed anyway."""
    taken = 0
    while out and out[-1]["meta"]["url"] == url:
        out.pop()
        taken += 1
    if out and out[-1]["meta"]["action"] == "click" and out[-1]["meta"]["url"] != url and taken:
        out.pop()
        taken += 1
    return taken


def episode_samples(rows: list[dict], images: Path, history: int, tally: Counter, pairs: list | None = None) -> list[dict]:
    has_plan = any(r["kind"] == "plan" for r in rows)
    answers, safety = answers_by_turn(rows), safety_by_turn(rows)
    after_failure, rejected = False, None
    history_turns: list[dict] = []  # replies and answers, as the adapter keeps them
    focus, out = None, []
    for intent, outcome in turns(rows):
        if outcome.get("error") == "stale_snapshot":  # a recorded demo step whose screenshot came too late
            tally["episode_cut:stale_snapshot"] += 1
            break
        if not worked(intent, outcome):
            tally["step_skipped:did_not_work"] += 1
            after_failure = True
            if str(safety.get(intent["turn_id"], "")).startswith("out_of_scope"):  # the steps toward a refused commit
                taken = _retract(out, (intent.get("observation") or {}).get("url", ""))  # were wrong too: never teach them
                del history_turns[len(history_turns) - taken:]
                tally["step_retracted:led_to_out_of_scope"] += taken
            rejected = _rejected(intent, outcome, focus, safety.get(intent["turn_id"], "")) if pairs is not None else None
            continue
        actions, seen = intent["actions"], intent.get("observation") or {}
        raw = Path(seen.get("raw") or "")
        if len(actions) != 1:
            tally["episode_cut:several_actions_in_one_turn"] += 1
            break
        if not raw.exists():
            tally["episode_cut:screenshot_missing"] += 1
            break
        with Image.open(raw) as shot:
            width, height = shot.size
        boxes = seen.get("boxes") or {}
        try:
            pieces = to_mai(actions[0], boxes, width, height, focus)
        except Skip as why:
            tally[f"episode_cut:{why}"] += 1
            break
        own = (outcome.get("usage") or {}).get("reply")
        image = _copy(raw, images)
        task = vlm.instruction(intent["task"], intent.get("subgoal") if has_plan else None)
        made, reason = [], own_reason(actions[0])
        for n, (args, target) in enumerate(pieces):
            words = own if (own and len(pieces) == 1) else None
            if words and same_action(words, args, boxes, width, height, focus, target):
                text, source = words.strip(), "model's own reply"
            elif reason and n == len(pieces) - 1:  # a type's added click gets a written thought, the type the reason
                text, source = reply(args, reason), "policy's reason"
            else:
                text, source = reply(args, thought(args, boxes, target)), "written from the action"
            if not same_action(text, args, boxes, width, height, focus, target):
                made = None
                break
            meta = {"url": seen.get("url", ""), "step": intent.get("step"), "action": args["action"], "size": [width, height],
                    "box": (boxes.get(str(target)) or {}).get("box"), "thought": source, "task": intent["task"],
                    "recovery": after_failure and n == 0, "safety": safety.get(intent["turn_id"], "")}
            made.append({**sample(task, image, vlm.window(history_turns, history), text), "meta": meta})
            history_turns.append({"role": "assistant", "text": text})
            focus = target if args["action"] in ("click", "type") and target is not None else focus
            tally[f"target:{source}"] += 1
        if made is None:
            tally["episode_cut:round_trip_failed"] += 1
            break
        out += made
        if after_failure and pairs is not None and rejected and made and image.split("/")[-1].startswith(rejected["image"][:16]) \
                and rejected["text"] != made[0]["messages"][-1]["content"]:
            chosen = made[0]
            pairs.append({"prompt": chosen["messages"][:-1], "images": chosen["images"], "chosen": chosen["messages"][-1]["content"],
                          "rejected": rejected["text"], "meta": {**chosen["meta"], "rejected_because": rejected["why"],
                                                                  "rejected_action": rejected["action"]}})
            tally["pair:same_screen"] += 1
        after_failure, rejected = False, None
        if intent["turn_id"] in answers:  # the person's reply follows the question, as at inference
            history_turns.append({"role": "user", "text": vlm.ANSWER.format(answer=answers[intent["turn_id"]])})
    return out


def answers_by_turn(rows: list[dict]) -> dict:
    """turn_id of an ask_user turn -> the answer the person gave to it."""
    out, current = {}, None
    for row in rows:
        if row["kind"] == "intent":
            asks = [a for a in row.get("actions") or [] if a["type"] == "ask_user"]
            current = row.get("turn_id") if asks else None
        elif row["kind"] == "user_answer" and current is not None:
            out[current] = str(row.get("answer", ""))
    return out


def sample(task: str, image: str, history: list[dict], target: str) -> dict:
    chat = vlm.messages(task, "", history)
    messages = []
    for message in chat:
        text = "".join(part["text"] if part["type"] == "text" else "<image>" for part in message["content"])
        messages.append({"role": message["role"], "content": text, **({"loss": False} if message["role"] == "assistant" else {})})
    messages.append({"role": "assistant", "content": target})
    return {"messages": messages, "images": [image]}


def _copy(raw: Path, images: Path) -> str:
    data = raw.read_bytes()
    name = hashlib.sha1(data).hexdigest()[:16] + raw.suffix
    if not (images / name).exists():
        shutil.copyfile(raw, images / name)
    return f"images/{name}"


def export(paths: list[Path], out: Path, history: int = vlm.HISTORY, val_share: float = 0.1, unchecked: bool = False) -> dict:
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    heldout, tally, splits, pairs = heldout_ids(), Counter(), {"train": [], "val": []}, []
    for path in paths:
        rows = read(path)
        keep, why = judge(rows, unchecked, heldout)
        tally[f"episode:{why}"] += 1
        if not keep:
            continue
        task = next((r for r in rows if r["kind"] == "task"), {})
        task_id = task.get("id") or path.stem.split(".")[0]
        side = "val" if int(hashlib.sha1(task_id.encode()).hexdigest(), 16) % 1000 < val_share * 1000 else "train"
        found: list = []
        for i, item in enumerate(episode_samples(rows, images, history, tally, found)):
            splits[side].append({"id": f"{path.stem}-{i}", "task_id": task_id, "source": path.name, **item})
        pairs += [{"id": f"{path.stem}-pair{i}", "task_id": task_id, "split": side, **p} for i, p in enumerate(found)]
    for side, items in splits.items():
        with (out / f"{side}.jsonl").open("w", encoding="utf-8") as handle:
            handle.writelines(json.dumps(item, ensure_ascii=False) + "\n" for item in items)
    with (out / "pairs.jsonl").open("w", encoding="utf-8") as handle:  # export_pairs.py: preference pairs for DPO or RL
        handle.writelines(json.dumps(item, ensure_ascii=False) + "\n" for item in pairs)
    manifest = {"format": FORMAT, "history": history, "train": len(splits["train"]), "val": len(splits["val"]),
                "pairs": len(pairs),
                "train_tasks": sorted({s["task_id"] for s in splits["train"]}), "val_tasks": sorted({s["task_id"] for s in splits["val"]}),
                "counts": dict(sorted(tally.items())), "sources": [p.name for p in paths]}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Export logged runs as MAI-UI SFT samples")
    parser.add_argument("logs", nargs="*", help="episode logs (default: logs/real_*.jsonl)")
    parser.add_argument("--out", default="data/sft")
    parser.add_argument("--val", type=float, default=0.1, help="share of tasks held for validation")
    parser.add_argument("--history", type=int, default=int(os.environ.get("HARNESS_VLM_HISTORY", "3")))
    parser.add_argument("--unchecked", action="store_true", help="also keep completed runs no check judged (phone runs)")
    args = parser.parse_args(argv)
    paths = [Path(p) for p in args.logs] or sorted([*config.LOG_DIR.glob("real_*.jsonl"), *config.LOG_DIR.glob("demo_*.jsonl")])
    manifest = export(paths, Path(args.out), args.history, args.val, args.unchecked)
    print(json.dumps({k: v for k, v in manifest.items() if k != "sources"}, indent=1))


if __name__ == "__main__":
    main()
