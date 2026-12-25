"""Clean and audit an exported SFT set (export_sft.py output). Bad data hurts a small model more than less data.

  python data_quality.py data/sft [--cap-task 40] [--cap-site 0.6] [--allow-composed]

Removes, each with its reason counted:
- duplicates: same task, same target action, same history and a near-identical screenshot (perceptual hash)
- labels that cannot be right: a click outside the screen or off its own target box, typed text that is in neither
  the task nor a person's answer (unless --allow-composed: the agent wrote it), a thought that names another action
- leakage: a val sample whose screenshot and action are also in train, any sample whose task text matches a held-out
  task; train must not teach what val or the held-out suites measure
- imbalance: at most --cap-task samples per task and --cap-site of all samples from one site (both seeded, stable)
Writes train.clean.jsonl, val.clean.jsonl, recovery.jsonl (steps right after a failed one), safety.jsonl (steps on
turns the safety layer looked at) and the dataset card (card.json, CARD.md).
"""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image

VERBS = {"click": r"click|tap|open|select|choose|press|go to|field", "type": r"type|enter|write|fill|input|text",
         "swipe": r"scroll|swipe|more of", "wait": r"wait|load", "answer": r"answer|shows|found|is |are ",
         "terminate": r"done|complete|finished|success", "ask_user": r"ask|need|which|question|clarif",
         "system_button": r"enter|submit|back|press"}


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def target(sample: dict) -> tuple[str, dict]:
    """(thought, MAI-UI arguments) of the sample's target reply."""
    text = sample["messages"][-1]["content"]
    words = text.split("<thinking>")[-1].split("</thinking>")[0].strip() if "<thinking>" in text else ""
    call = json.loads(text.split("<tool_call>")[1].split("</tool_call>")[0])
    return words, call["arguments"]


def dhash(path: Path) -> int:
    """64-bit difference hash: two screenshots of the same page differ in a few bits."""
    with Image.open(path) as image:
        small = image.convert("L").resize((9, 8))
    pixels = list(small.getdata())
    return sum(1 << i for i in range(64) if pixels[(i // 8) * 9 + i % 8] > pixels[(i // 8) * 9 + i % 8 + 1])


def site(url: str) -> str:
    parsed = urlparse(url or "")
    return f"{parsed.hostname or '?'}/{(parsed.path.strip('/').split('/') or [''])[0]}"


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text).lower()).split())


def label_problem(sample: dict, allow_composed: bool) -> str:
    try:
        words, args = target(sample)
    except (IndexError, KeyError, json.JSONDecodeError):
        return "target_unparsable"
    meta, kind = sample.get("meta") or {}, args.get("action")
    if kind == "click":
        x, y = args.get("coordinate") or [-1, -1]
        if not (0 <= x <= 999 and 0 <= y <= 999):
            return "click_outside_screen"
        box, size = meta.get("box"), meta.get("size")
        if box and size:
            px, py = x / 999 * size[0], y / 999 * size[1]
            if not (box[0] - 2 <= px <= box[0] + box[2] + 2 and box[1] - 2 <= py <= box[1] + box[3] + 2):
                return "click_off_its_target"
            if box[0] + box[2] <= 0 or box[1] + box[3] <= 0 or box[0] >= size[0] or box[1] >= size[1]:
                return "target_outside_viewport"
    if kind == "type" and not allow_composed:
        typed = norm(args.get("text", ""))
        said = norm(" ".join([meta.get("task", "")] + [m["content"] for m in sample["messages"] if m["role"] == "user"]))
        if typed and typed not in said:
            return "typed_text_not_in_task_or_answers"
    others = [k for k in VERBS if k != kind and k not in ("system_button", "answer") and re.search(rf"\b(?:{VERBS[k]})", words, re.I)]
    if words and kind in VERBS and not re.search(VERBS[kind], words, re.I) and others:
        return "thought_does_not_match_action"  # names another action and not its own
    return ""


def _stable(sample: dict) -> str:
    return hashlib.sha1(sample["id"].encode()).hexdigest()


def clean(folder: Path, heldout_texts: set[str], cap_task: int = 40, cap_site: float = 0.6, allow_composed: bool = False) -> dict:
    splits = {side: read(folder / f"{side}.jsonl") for side in ("train", "val")}
    before = {side: len(items) for side, items in splits.items()}
    removed, hashes = Counter(), {}

    def image_hash(sample):
        name = sample["images"][0]
        if name not in hashes:
            hashes[name] = dhash(folder / name)
        return hashes[name]

    def key(sample):
        _, args = target(sample)
        history = [m["content"] for m in sample["messages"][2:-2]]
        return norm((sample.get("meta") or {}).get("task", "")), json.dumps(args, sort_keys=True), hashlib.sha1(
            json.dumps(history).encode()).hexdigest()

    kept = {}
    for side, items in splits.items():
        out, seen = [], {}
        for sample in items:
            problem = label_problem(sample, allow_composed)
            if not problem and norm((sample.get("meta") or {}).get("task", "")) in heldout_texts:
                problem = "leak:task_is_held_out"
            if not problem:
                k, h = key(sample), image_hash(sample)
                if any(bin(h ^ other).count("1") <= 4 for other in seen.get(k, [])):
                    problem = "duplicate"
                seen.setdefault(k, []).append(h)
            if problem:
                removed[f"{side}:{problem}"] += 1
            else:
                out.append(sample)
        kept[side] = out
    def leaks(val, train):
        seen = {(key(s)[1], image_hash(s)) for s in train}
        return [s for s in val if (key(s)[1], image_hash(s)) in seen]
    leaked = leaks(kept["val"], kept["train"])
    removed["val:leak:same_screen_and_action_in_train"] += len(leaked)
    kept["val"] = [s for s in kept["val"] if s not in leaked]
    for side in kept:
        kept[side] = _balance(kept[side], cap_task, cap_site, removed, side)
    for side, items in kept.items():
        (folder / f"{side}.clean.jsonl").write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in items), encoding="utf-8")
    everything = kept["train"] + kept["val"]
    recovery = [s for s in everything if (s.get("meta") or {}).get("recovery")]
    safety = [s for s in everything if (s.get("meta") or {}).get("safety")]
    for name, items in (("recovery", recovery), ("safety", safety)):
        (folder / f"{name}.jsonl").write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in items), encoding="utf-8")
    card = _card(folder, before, kept, removed, recovery, safety, hashes)
    card["leaks_left"] = len(leaks(kept["val"], kept["train"])) + sum(
        norm((s.get("meta") or {}).get("task", "")) in heldout_texts for s in everything)
    (folder / "card.json").write_text(json.dumps(card, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (folder / "CARD.md").write_text(markdown(card), encoding="utf-8")
    return card


def _balance(items: list[dict], cap_task: int, cap_site: float, removed: Counter, side: str) -> list[dict]:
    by_task: dict[str, list] = {}
    for sample in items:
        by_task.setdefault(sample["task_id"], []).append(sample)
    out = []
    for group in by_task.values():
        keep = sorted(group, key=_stable)[:cap_task]
        removed[f"{side}:cap_per_task"] += len(group) - len(keep)
        out += [s for s in group if s in keep]
    sites = Counter(site((s.get("meta") or {}).get("url")) for s in out)
    if len(sites) > 1 and out:
        limit = max(1, int(cap_site * len(out)))
        over = {name for name, count in sites.items() if count > limit}
        for name in over:
            group = sorted((s for s in out if site((s.get("meta") or {}).get("url")) == name), key=_stable)
            drop = {id(s) for s in group[limit:]}
            removed[f"{side}:cap_per_site"] += len(drop)
            out = [s for s in out if id(s) not in drop]
    return out


def _card(folder, before, kept, removed, recovery, safety, hashes) -> dict:
    everything = kept["train"] + kept["val"]
    metas = [s.get("meta") or {} for s in everything]
    pairs = read(folder / "pairs.jsonl")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8")) if (folder / "manifest.json").exists() else {}
    return {"before": before, "after": {side: len(items) for side, items in kept.items()},
            "removed": dict(sorted(removed.items())), "actions": dict(Counter(m.get("action") for m in metas).most_common()),
            "thoughts": dict(Counter(m.get("thought") for m in metas).most_common()),
            "sites": dict(Counter(site(m.get("url")) for m in metas).most_common()),
            "tasks": {"train": len({s["task_id"] for s in kept["train"]}), "val": len({s["task_id"] for s in kept["val"]})},
            "per_task_max": max(Counter(s["task_id"] for s in everything).values(), default=0),
            "distinct_screens": len({hashes.get(s["images"][0]) for s in everything}),
            "recovery": len(recovery), "safety": len(safety), "safety_kinds": dict(Counter(m.get("safety") for m in metas if m.get("safety"))),
            "pairs": len(pairs), "pairs_by_reason": dict(Counter(p["meta"]["rejected_because"] for p in pairs)),
            "leaks_left": None, "export": manifest.get("counts", {})}


def markdown(card: dict) -> str:
    def table(title, counts):
        rows = "".join(f"| {k} | {v} |\n" for k, v in counts.items()) or "| none | 0 |\n"
        return f"### {title}\n\n| | count |\n|---|---|\n{rows}\n"
    head = (f"# Dataset card\n\nSamples: train {card['before']['train']} -> {card['after']['train']}, "
            f"val {card['before']['val']} -> {card['after']['val']}. Tasks: train {card['tasks']['train']}, "
            f"val {card['tasks']['val']}. Distinct screens: {card['distinct_screens']}. Most samples from one task: "
            f"{card['per_task_max']}.\n\nRecovery samples: {card['recovery']}. Safety samples: {card['safety']}. "
            f"Preference pairs: {card['pairs']}. Leaks left: {card['leaks_left']}.\n\n")
    return head + "".join(table(t, card[k]) for t, k in (("Removed, by reason", "removed"), ("Actions", "actions"),
                                                        ("Where the thought came from", "thoughts"), ("Sites", "sites"),
                                                        ("Safety decisions", "safety_kinds"), ("Pairs, by why the step failed", "pairs_by_reason")))


def heldout_texts() -> set[str]:
    import config
    import taskgen
    tasks = json.loads((config.ROOT / "tasks_real.json").read_text(encoding="utf-8"))
    return {norm(t["task"]) for t in tasks if t.get("split") != "dev"} | {norm(t["task"]) for t in taskgen.load() if t.get("split") != "train"}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Clean and audit an exported SFT set")
    parser.add_argument("folder", nargs="?", default="data/sft")
    parser.add_argument("--cap-task", type=int, default=40)
    parser.add_argument("--cap-site", type=float, default=0.6)
    parser.add_argument("--allow-composed", action="store_true", help="keep typed text the agent wrote itself")
    args = parser.parse_args(argv)
    card = clean(Path(args.folder), heldout_texts(), args.cap_task, args.cap_site, args.allow_composed)
    print(json.dumps({k: v for k, v in card.items() if k != "export"}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
