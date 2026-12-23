"""The demo recorder in Chromium: a person's clicks and typing become harness steps, checks judge the demo,
and the SFT exporter turns it into samples. Playwright plays the person (its clicks and typing fire real events)."""
import json
from types import SimpleNamespace

import pytest

import config
import export_sft
from record_demo import Recorder, demo_checker

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def chromium():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def world(tmp_path, monkeypatch, chromium):
    from server.sandbox import Sandbox
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    config.RUN_DIR.mkdir()
    config.LOG_DIR.mkdir()
    sandbox = Sandbox(generated=True)
    context = chromium.new_context(viewport=config.VIEWPORT, device_scale_factor=1)
    page = context.new_page()

    def record(preset_id):
        preset = sandbox.tasks[preset_id]
        url = sandbox.server.url(preset["start"])
        sandbox.prepare(page, SimpleNamespace(start_url=url, task=preset["task"]))
        recorder = Recorder(page, preset["task"], config.LOG_DIR / f"demo_{preset_id}.jsonl", preset_id, url, echo=lambda *_: None)
        recorder.start(url)
        return recorder, demo_checker(sandbox, preset)
    yield page, record, tmp_path
    context.close()
    sandbox.close()


def steps(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    return [(r["actions"][0]["type"], r["actions"][0]["params"]) for r in rows if r["kind"] == "intent"], rows


def test_a_reply_demo_is_recorded_checked_and_exported(world):
    page, record, tmp = world
    recorder, checker = record("mail_reply_karim")
    page.get_by_role("link", name="Invoice INV-2291 for November").first.click()
    recorder.wait(1.2)
    page.get_by_role("link", name="Reply").first.click()
    recorder.wait(1.2)
    page.get_by_label("Message").click()
    recorder.wait(0.3)
    page.get_by_label("Message").fill("Received, thanks. Payment will go out next week.")
    recorder.wait(1.5)
    page.get_by_role("button", name="Send").click()
    recorder.wait(1.2)
    result = recorder.finish(checker=checker)
    assert result["success"], result["failures"]
    recorded, rows = steps(recorder.path)
    assert [kind for kind, _ in recorded] == ["click_element", "click_element", "click_element", "type", "click_element", "done"]
    assert recorded[3][1]["text"] == "Received, thanks. Payment will go out next week." and recorded[3][1]["submit"] is False
    assert recorded[3][1]["id"] == recorded[2][1]["id"]  # typed into the field that was clicked
    intents = [r for r in rows if r["kind"] == "intent"]
    assert intents[4]["observation"]["boxes"][str(recorded[4][1]["id"])]["text"] == "Send"
    assert rows[-1]["kind"] == "task_end" and rows[-1]["judge"] == "checks"

    manifest = export_sft.export([recorder.path], tmp / "sft", val_share=0)
    assert manifest["train"] == 6 and manifest["counts"]["episode:checked"] == 1, manifest["counts"]
    samples = [json.loads(line) for line in (tmp / "sft" / "train.jsonl").read_text().splitlines()]
    actions = [json.loads(s["messages"][-1]["content"].split("<tool_call>")[1].split("</tool_call>")[0])["arguments"]["action"]
               for s in samples]
    assert actions == ["click", "click", "click", "type", "click", "terminate"]


def test_search_with_enter_a_question_and_an_answer(world):
    page, record, tmp = world
    recorder, checker = record("shop_ada_order_count")
    page.get_by_role("link", name="Orders").first.click()
    recorder.wait(1.2)
    box = page.get_by_label("Search orders (number or customer)")
    box.click()
    recorder.wait(0.3)
    box.press_sequentially("Ada")
    box.press("Enter")
    recorder.wait(1.5)
    recorder.ask("Should I count cancelled orders too?", "Yes, count every order.")
    page.mouse.wheel(0, 800)
    recorder.wait(1.2)
    result = recorder.finish(answer="3", checker=checker)
    assert result["success"], result["failures"]
    recorded, rows = steps(recorder.path)
    kinds = [kind for kind, _ in recorded]
    assert kinds == ["click_element", "click_element", "type", "ask_user", "scroll", "done"], kinds
    assert recorded[2][1] == {"id": recorded[1][1]["id"], "text": "Ada", "submit": True}
    assert recorded[-1][1] == {"answer": "3"}
    assert any(r["kind"] == "user_answer" and r["answer"] == "Yes, count every order." for r in rows)
    assert export_sft.export([recorder.path], tmp / "sft", val_share=0)["train"] == 0  # a held-out task never becomes data
    relabelled = tmp / "logs" / "demo_relabelled.jsonl"
    relabelled.write_text(recorder.path.read_text().replace('"id": "shop_ada_order_count"', '"id": "demo"'))
    export_sft.export([relabelled], tmp / "sft", val_share=0)
    samples = [json.loads(line) for line in (tmp / "sft" / "train.jsonl").read_text().splitlines()]
    after_ask = samples[4]["messages"]
    assert {"role": "user", "content": "The user answered: Yes, count every order."} in after_ask


def test_passwords_are_never_written_and_stale_steps_end_the_export(world, tmp_path):
    page, _, _ = world
    page.set_content("<form><label for=u>User</label><input id=u name=u>"
                     "<label for=p>Password</label><input id=p type=password name=p><button>Sign in</button></form>")
    path = tmp_path / "logs" / "demo_login.jsonl"
    recorder = Recorder(page, "Sign in", path, echo=lambda *_: None)
    recorder.start("")
    page.get_by_label("Password").fill("hunter2-secret")
    recorder.wait(1.2)
    recorder._on_click({"target": {"id": 999, "key": 77, "tag": "button", "password": False}, "x": 1, "y": 1, "at": 0})
    recorder.finish(success=True)
    text = path.read_text()
    assert "hunter2-secret" not in text
    recorded, rows = steps(path)
    assert recorded[0] == ("fill_secret", {"id": recorded[0][1]["id"]})
    assert [r["error"] for r in rows if r["kind"] == "outcome"][1] == "stale_snapshot"
    assert rows[-1]["judge"] == "person"
    manifest = export_sft.export([path], tmp_path / "sft", val_share=0)
    assert manifest["counts"]["episode:person"] == 1 and manifest["train"] == 0
    assert "episode_cut:no MAI-UI action for fill_secret" in manifest["counts"]


@pytest.mark.parametrize("task_id", ["gen_shop_set_status_1012", "gen_mail_reply_13", "gen_shop_product_price_7"])
def test_generated_tasks_are_doable_by_a_person_in_the_browser(world, task_id):
    """Generated tasks done through the real pages, recorded, checked and exported: they are solvable as written."""
    import taskgen
    page, record, tmp = world
    task = next(t for t in taskgen.load() if t["id"] == task_id)
    assert task["split"] == "train"
    recorder, checker = record(task_id)
    answer = None
    if task["template"] == "shop_set_status":
        page.get_by_role("link", name="Orders").first.click()
        recorder.wait(1.0)
        search = page.get_by_label("Search orders (number or customer)")  # the list pages by 10: search for it
        search.click()
        recorder.wait(0.3)
        search.press_sequentially("1012")
        search.press("Enter")
        recorder.wait(1.2)
        page.get_by_role("link", name="#1012").first.click()
        recorder.wait(1.0)
        page.get_by_role("button", name="Mark as paid").click()
    elif task["template"] == "mail_reply":
        page.get_by_role("link", name="Wholesale price list").first.click()
        recorder.wait(1.0)
        page.get_by_role("link", name="Reply").first.click()
        recorder.wait(1.0)
        box = page.get_by_label("Message")
        box.click()
        recorder.wait(0.3)
        box.fill("Thank you, all clear on my side.")
        recorder.wait(1.2)
        page.get_by_role("button", name="Send").click()
    else:
        page.get_by_role("link", name="Products").first.click()
        recorder.wait(1.0)
        page.get_by_role("link", name="Ceramic Mug").first.click()
        answer = "The Ceramic Mug costs $9.00."
    recorder.wait(1.2)
    result = recorder.finish(answer=answer, checker=checker)
    assert result["success"], result["failures"]
    manifest = export_sft.export([recorder.path], tmp / "sft", val_share=0)
    assert manifest["train"] >= 2 and manifest["counts"]["episode:checked"] == 1, manifest["counts"]
