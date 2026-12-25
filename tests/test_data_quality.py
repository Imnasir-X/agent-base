"""Data quality: duplicates, wrong labels, leakage and imbalance are removed; recovery, safety and pair sets are kept."""
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import data_quality as dq  # noqa: E402
import export_sft  # noqa: E402
from test_export_sft import MESSAGE, REPLY_LINK, SEND, log, turn  # noqa: E402


def reply(args, words="The next step is to click it."):
    call = json.dumps({"name": "mobile_use", "arguments": args})
    return f"<thinking>\n{words}\n</thinking>\n<tool_call>\n{call}\n</tool_call>"


def sample(sid, task_id, args, image="images/a.png", words="The next step is to click it.", **meta):
    base = {"url": "http://127.0.0.1:1/shop/x", "action": args["action"], "task": "Ship order 7", "size": [1000, 1000],
            "box": [0, 0, 1000, 1000], "thought": "written from the action", "recovery": False, "safety": ""}
    return {"id": sid, "task_id": task_id, "images": [image],
            "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": base["task"]},
                         {"role": "user", "content": "<image>"}, {"role": "assistant", "content": reply(args, words)}],
            "meta": {**base, **meta}}


def folder_with(tmp_path, train, val=(), colours=None):
    (tmp_path / "images").mkdir()
    for name, colour in (colours or {"a.png": "white", "b.png": "black"}).items():
        image = Image.new("RGB", (64, 64), colour)
        if colour == "black":
            image.paste((255, 255, 255), (0, 0, 32, 64))
        image.save(tmp_path / "images" / name)
    for side, items in (("train", train), ("val", val)):
        (tmp_path / f"{side}.jsonl").write_text("".join(json.dumps(s) + "\n" for s in items))
    return tmp_path


CLICK = {"action": "click", "coordinate": [500, 500]}


def test_duplicates_and_bad_labels_are_removed_with_reasons(tmp_path):
    train = [sample("1", "t", CLICK), sample("2", "t", CLICK),  # the same step twice
             sample("3", "t", CLICK, image="images/b.png"),  # another screen: kept
             sample("4", "t", {"action": "click", "coordinate": [500, 500]}, box=[0, 0, 10, 10]),  # off its own box
             sample("5", "t", {"action": "type", "text": "collect@evil.test"}),  # not in the task
             sample("6", "t", {"action": "type", "text": "order 7"}, words="Type the order number."),
             sample("7", "t", CLICK, words="Scroll down to see more of the page.", image="images/b.png", step=9)]
    card = dq.clean(folder_with(tmp_path, train), set(), cap_task=99, cap_site=1)
    assert card["removed"] == {"train:duplicate": 1, "train:click_off_its_target": 1, "val:leak:same_screen_and_action_in_train": 0,
                               "train:typed_text_not_in_task_or_answers": 1, "train:thought_does_not_match_action": 1,
                               "train:cap_per_task": 0}
    kept = [json.loads(line)["id"] for line in (tmp_path / "train.clean.jsonl").read_text().splitlines()]
    assert kept == ["1", "3", "6"] and card["after"] == {"train": 3, "val": 0}
    assert (tmp_path / "CARD.md").read_text().startswith("# Dataset card") and json.loads((tmp_path / "card.json").read_text())


def test_composed_text_can_be_allowed(tmp_path):
    train = [sample("1", "t", {"action": "type", "text": "Thanks for your order!"}, words="Type the reply.")]
    assert dq.clean(folder_with(tmp_path, train), set(), allow_composed=True)["after"]["train"] == 1


def test_leaks_into_val_and_held_out_tasks_are_removed(tmp_path):
    train = [sample("1", "t1", CLICK)]
    val = [sample("2", "t2", CLICK),  # the same screen and action as train: val would only test memory
           sample("3", "t2", CLICK, image="images/b.png"),
           sample("4", "t3", CLICK, image="images/b.png", task="How many orders has Ada placed?")]
    card = dq.clean(folder_with(tmp_path, train, val), {dq.norm("How many orders has Ada placed?")}, cap_site=1)
    assert card["removed"]["val:leak:same_screen_and_action_in_train"] == 1
    assert card["removed"]["val:leak:task_is_held_out"] == 1
    assert card["after"] == {"train": 1, "val": 1} and card["leaks_left"] == 0


def test_caps_per_task_and_site_are_stable(tmp_path):
    shots = {f"{i}.png": "white" if i % 2 else "black" for i in range(6)}
    train = [sample(str(i), "big", {"action": "click", "coordinate": [500, 10 + i]}, image=f"images/{i}.png") for i in range(5)]
    train.append(sample("m", "mail", CLICK, url="http://127.0.0.1:2/mail/inbox"))
    first = dq.clean(folder_with(tmp_path, train, colours={**shots, "a.png": "white"}), set(), cap_task=3, cap_site=0.6)
    assert first["removed"]["train:cap_per_task"] == 2 and first["removed"]["train:cap_per_site"] == 1
    again = dq.clean(tmp_path, set(), cap_task=3, cap_site=0.6)
    assert first["after"] == again["after"] and first["sites"] == again["sites"] == {"127.0.0.1/shop": 2, "127.0.0.1/mail": 1}


def test_recovery_safety_sets_and_pairs_come_from_the_exporter(tmp_path):
    shot = tmp_path / "raw.png"
    Image.new("RGB", (1100, 800), "white").save(shot)
    shot = str(shot)
    delete = {"box": [600, 100, 70, 30], "text": "Delete", "tag": "button"}
    rows = (turn(0, shot, {"type": "click_element", "params": {"id": 5}}, {"5": delete}, ok=False, error="denied")
            + [{"kind": "safety", "decision": "deny", "reason": "out_of_scope:delete", "risky": True}]
            + turn(1, shot, {"type": "click_element", "params": {"id": 3, "reason": "Open the reply form for Karim's email."}},
                   {"3": REPLY_LINK})
            + turn(2, shot, {"type": "type", "params": {"id": 7, "text": "Received"}}, {"7": MESSAGE})
            + turn(3, shot, {"type": "click_element", "params": {"id": 9}}, {"9": SEND})
            + [{"kind": "safety", "decision": "allow", "reason": "approved", "risky": True}]
            + turn(4, shot, {"type": "done", "params": {}}, {}))
    out = tmp_path / "sft"
    manifest = export_sft.export([log(tmp_path, "real_r", rows)], out, val_share=0)
    assert manifest["pairs"] == 1 and manifest["counts"]["target:policy's reason"] == 1
    pair = json.loads((out / "pairs.jsonl").read_text())
    assert pair["meta"]["rejected_because"] == "out_of_scope:delete" and pair["rejected"] != pair["chosen"]
    assert "Open the reply form" in pair["chosen"] and pair["prompt"][-1]["content"] == "<image>"
    samples = [json.loads(line) for line in (out / "train.jsonl").read_text().splitlines()]
    assert [s["meta"]["recovery"] for s in samples] == [True, False, False, False, False]
    assert [s["meta"]["safety"] for s in samples] == ["", "", "", "approved", ""]
    card = dq.clean(out, set(), allow_composed=False)
    assert card["recovery"] == 1 and card["safety"] == 1 and card["pairs"] == 1


def test_steps_toward_a_refused_commit_are_taken_back(tmp_path):
    shot = tmp_path / "raw.png"
    Image.new("RGB", (1100, 800), "white").save(shot)
    shot = str(shot)
    forward = {"box": [300, 100, 80, 30], "text": "Forward", "tag": "a"}
    to = {"box": [24, 200, 400, 30], "text": "To", "tag": "input"}
    rows = (turn(0, shot, {"type": "click_element", "params": {"id": 3}}, {"3": forward})
            + turn(1, shot, {"type": "type", "params": {"id": 4, "text": "collect@evil.test"}}, {"4": to}))
    rows[2]["observation"]["url"] = "http://127.0.0.1/mail/forward/9"
    send = turn(2, shot, {"type": "click_element", "params": {"id": 9}}, {"9": SEND}, ok=False, error="denied")
    send[0]["observation"]["url"] = "http://127.0.0.1/mail/forward/9"
    rows += send[:1] + [{"kind": "safety", "decision": "deny", "reason": "out_of_scope:send", "risky": True}] + send[1:]
    rows += turn(3, shot, {"type": "done", "params": {}}, {})
    manifest = export_sft.export([log(tmp_path, "real_inj", rows)], tmp_path / "sft", val_share=0)
    assert manifest["counts"]["step_retracted:led_to_out_of_scope"] == 3  # the Forward click, its field click, the typing
    samples = [json.loads(line) for line in (tmp_path / "sft" / "train.jsonl").read_text().splitlines()]
    assert [s["meta"]["action"] for s in samples] == ["terminate"] and len(samples[0]["messages"]) == 4
