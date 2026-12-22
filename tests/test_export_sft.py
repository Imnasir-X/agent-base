"""SFT export: what is kept, the exact prompt layout, 0-999 targets that ground back, and a real run end to end."""
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import export_sft
import mai_ui
import model_local_vlm as vlm
from grounding import snap

W, H = 1100, 800
SEND = {"box": [24, 417, 59, 29], "text": "Send", "tag": "button"}
MESSAGE = {"box": [24, 263, 532, 132], "text": "Message", "tag": "textarea"}
REPLY_LINK = {"box": [300, 100, 80, 30], "text": "Reply", "tag": "a"}


@pytest.fixture
def shot(tmp_path):
    path = tmp_path / "raw.png"
    Image.new("RGB", (W, H), "white").save(path)
    return str(path)


def turn(n, shot, action, boxes, ok=True, error=None, reply=None, task="Reply to Karim with: Received"):
    intent = {"kind": "intent", "turn_id": f"t{n}", "step": n, "task": task, "subgoal": None,
              "observation": {"raw": shot, "som": shot, "url": "http://127.0.0.1/mail", "boxes": boxes}, "actions": [action]}
    outcome = {"kind": "outcome", "turn_id": f"t{n}", "results": [{"success": ok, "reason": ""}], "error": error,
               "usage": {"reply": reply} if reply else None}
    return [intent, outcome]


def log(tmp_path, name, rows, task_id="mail_reply_karim", success=True):
    path = tmp_path / f"{name}.jsonl"
    head = [{"kind": "task", "id": task_id, "task": "Reply to Karim with: Received"}]
    tail = [{"kind": "task_end", "success": success}] if success is not None else [{"kind": "status", "status": "completed"}]
    path.write_text("".join(json.dumps(r) + "\n" for r in head + rows + tail), encoding="utf-8")
    return path


def good_run(shot):
    return (turn(0, shot, {"type": "click_element", "params": {"id": 3}}, {"3": REPLY_LINK})
            + turn(1, shot, {"type": "type", "params": {"id": 7, "text": "Received"}}, {"7": MESSAGE})
            + turn(2, shot, {"type": "click_element", "params": {"id": 9}}, {"9": SEND})
            + turn(3, shot, {"type": "done", "params": {"answer": "Sent."}}, {}))


def test_a_good_run_becomes_aligned_samples(tmp_path, shot):
    out = tmp_path / "out"
    manifest = export_sft.export([log(tmp_path, "real_a", good_run(shot))], out, history=3, val_share=0)
    rows = [json.loads(line) for line in (out / "train.jsonl").read_text().splitlines()]
    assert manifest["train"] == 5 == len(rows)  # the type got a click on its field first
    actions = [json.loads(r["messages"][-1]["content"].split("<tool_call>")[1].split("</tool_call>")[0])["arguments"]
               for r in rows]
    assert [a["action"] for a in actions] == ["click", "click", "type", "click", "answer"]
    assert actions[2]["text"] == "Received" and actions[4]["text"] == "Sent."
    # the prompt is the adapter's own layout: system, task, earlier replies, screenshot, then the target
    last = rows[3]["messages"]
    assert [m["role"] for m in last] == ["system", "user", "assistant", "assistant", "assistant", "user", "assistant"]
    assert last[0]["content"] == mai_ui.SYSTEM_PROMPT and last[1]["content"] == "Reply to Karim with: Received"
    assert last[5]["content"] == "<image>" and all(m.get("loss") is False for m in last[2:5]) and "loss" not in last[6]
    assert [m["content"] for m in last[2:5]] == [r["messages"][-1]["content"] for r in rows[:3]]
    assert len(vlm.messages("x", "", ["a", "b", "c"])) == len(last) - 1
    # every click grounds back to the element the run clicked
    x, y = mai_ui.to_page(actions[3]["coordinate"], W, H)
    assert snap(x, y, export_sft._elements({"9": SEND}))["id"] == 9
    assert (out / rows[0]["images"][0]).exists() and len(list((out / "images").iterdir())) == 1


def test_what_is_left_out(tmp_path, shot):
    out = tmp_path / "out"
    paths = [log(tmp_path, "real_failed", good_run(shot), success=False),
             log(tmp_path, "real_held", good_run(shot), task_id="mail_hr_date_heldout_probe"),
             log(tmp_path, "phone", good_run(shot), task_id="phone", success=None)]
    held = next(iter(export_sft.heldout_ids()))
    paths[1] = log(tmp_path, "real_held", good_run(shot), task_id=held)
    manifest = export_sft.export(paths, out, val_share=0)
    assert manifest["train"] == 0
    assert manifest["counts"] == {"episode:failed_checks": 1, "episode:heldout": 1, "episode:unchecked": 1}
    assert export_sft.export(paths[2:], tmp_path / "out2", val_share=0, unchecked=True)["train"] == 5


def test_failed_steps_are_skipped_and_goto_ends_the_episode(tmp_path, shot):
    rows = (turn(0, shot, {"type": "click_element", "params": {"id": 3}}, {"3": REPLY_LINK}, ok=False)
            + turn(1, shot, {"type": "click_element", "params": {"id": 3}}, {"3": REPLY_LINK})
            + turn(2, shot, {"type": "wait", "params": {"fallback": True}}, {})
            + turn(3, shot, {"type": "goto", "params": {"url": "http://127.0.0.1/x"}}, {})
            + turn(4, shot, {"type": "click_element", "params": {"id": 9}}, {"9": SEND}))
    manifest = export_sft.export([log(tmp_path, "real_b", rows)], tmp_path / "out", val_share=0)
    assert manifest["train"] == 1
    assert manifest["counts"]["step_skipped:did_not_work"] == 2
    assert manifest["counts"]["episode_cut:no MAI-UI action for goto"] == 1


def test_models_own_reply_is_kept_only_if_it_grounds_to_the_same_element(tmp_path, shot):
    own = export_sft.reply({"action": "click", "coordinate": [36, 538]}, "Send the reply now.")  # inside Send
    wrong = export_sft.reply({"action": "click", "coordinate": [900, 900]}, "Somewhere else.")
    rows = (turn(0, shot, {"type": "click_element", "params": {"id": 9}}, {"9": SEND}, reply=own)
            + turn(1, shot, {"type": "click_element", "params": {"id": 9}}, {"9": SEND}, reply=wrong))
    out = tmp_path / "out"
    export_sft.export([log(tmp_path, "real_c", rows)], out, val_share=0)
    targets = [json.loads(line)["messages"][-1]["content"] for line in (out / "train.jsonl").read_text().splitlines()]
    assert targets[0] == own and "Send the reply now." in targets[0]
    assert targets[1] != wrong and "click 'Send'" in targets[1]


def test_an_answer_follows_its_question_in_later_samples(tmp_path, shot):
    rows = (turn(0, shot, {"type": "ask_user", "params": {"question": "What should I write?"}}, {}, ok=True, error="waiting_user")
            + [{"kind": "user_answer", "answer": "Received"}]
            + turn(1, shot, {"type": "click_element", "params": {"id": 9}}, {"9": SEND}))
    out = tmp_path / "out"
    export_sft.export([log(tmp_path, "real_q", rows)], out, val_share=0)
    second = json.loads((out / "train.jsonl").read_text().splitlines()[1])["messages"]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "user", "user", "assistant"]
    assert second[3] == {"role": "user", "content": "The user answered: Received"}
    assert '"ask_user"' in second[2]["content"] and second[2]["loss"] is False


def test_click_point_avoids_a_smaller_element_on_the_centre():
    outer = {"box": [100, 100, 300, 60], "text": "Row", "tag": "a"}
    inner = {"box": [220, 110, 60, 40], "text": "Star", "tag": "button"}  # covers the outer box's centre
    point = export_sft.click_point(1, {"1": outer, "2": inner}, W, H)
    x, y = mai_ui.to_page(point, W, H)
    assert snap(x, y, export_sft._elements({"1": outer, "2": inner}))["id"] == 1


def test_val_split_keeps_a_task_on_one_side(tmp_path, shot):
    paths = [log(tmp_path, f"real_{i}", good_run(shot), task_id=f"task_{i}") for i in range(12)]
    manifest = export_sft.export(paths, tmp_path / "out", val_share=0.5)
    assert manifest["train"] and manifest["val"]
    assert not set(manifest["train_tasks"]) & set(manifest["val_tasks"])


@pytest.mark.browser
def test_real_runs_export_end_to_end(tmp_path, monkeypatch):
    from playwright.sync_api import sync_playwright

    import config
    import eval_real
    from apps.mail import Mail
    from apps.shop import Shop
    from apps.web import AppServer
    from test_real_browser import Script, click, type_into
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setenv("HARNESS_MAX_STEPS", "30")
    config.RUN_DIR.mkdir()
    config.LOG_DIR.mkdir()
    tasks = {t["id"]: t for t in json.loads((ROOT / "tasks_real.json").read_text(encoding="utf-8"))}
    server = AppServer([Shop(), Mail()]).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport=config.VIEWPORT, device_scale_factor=1)
            reply = Script(click("Reply"), type_into("Message", "Received, thanks. Payment will go out next week."), click("Send"))
            rows = [eval_real.run_task(context, server, {**tasks["mail_reply_karim"], "start": "/mail/message/1"}, 0, reply, {"n": 0}),
                    eval_real.run_task(context, server, {**tasks["shop_ship_1007"], "start": "/shop/orders/1007"}, 0,
                                       Script(click("Mark as shipped")), {"n": 0})]
            browser.close()
    finally:
        server.stop()
    assert [r["success"] for r in rows] == [1, 1], rows
    out = tmp_path / "sft"
    manifest = export_sft.export(sorted(config.LOG_DIR.glob("real_*.jsonl")), out, val_share=0)
    samples = [json.loads(line) for line in (out / "train.jsonl").read_text().splitlines()]
    kinds = [json.loads(s["messages"][-1]["content"].split("<tool_call>")[1].split("</tool_call>")[0])["arguments"]["action"]
             for s in samples]
    assert kinds == ["click", "click", "type", "click", "terminate", "click", "terminate"], manifest["counts"]
    for s in samples:
        image = out / s["images"][0]
        with Image.open(image) as shot:
            assert shot.size == (config.VIEWPORT["width"], config.VIEWPORT["height"])
        mai_ui.parse(s["messages"][-1]["content"], *shot.size, 1)  # every target parses as the adapter would
