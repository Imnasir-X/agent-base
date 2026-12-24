"""The dev console (/dev) in Chromium against a live server with the fake runner: every card, stop, retry, reconnect."""
import json
import socket
import threading
import time

import pytest

pytest.importorskip("fastapi")
import uvicorn

from server.app import create_app
from server.fake import PRESETS, FakeRunner
from server.feed import FakeFeed
from server.hub import Hub
from server.watches import WatchService

pytestmark = pytest.mark.browser
TOKEN = "console-token"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    hub = Hub(tmp_path_factory.mktemp("console"))
    runner = FakeRunner(hub, delay=0.05)
    port = _free_port()
    feed = FakeFeed(hub, runner.submit)
    watches = WatchService(hub, runner.submit, hub.dir.parent / "watches.json", interval=0.1)
    server = uvicorn.Server(uvicorn.Config(create_app(hub, runner, TOKEN, "fake", PRESETS, feed, watches), host="127.0.0.1", port=port,
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", hub, watches
    watches.close()
    runner.close()
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(site, browser):
    context = browser.new_context(viewport={"width": 1280, "height": 860})
    tab = context.new_page()
    errors = []
    tab.on("pageerror", lambda exc: errors.append(str(exc)))
    tab.goto(f"{site[0]}/dev#token={TOKEN}")
    tab.wait_for_selector("#dot.on")
    yield tab
    context.close()
    assert errors == []


def test_the_whole_flow_question_approval_result(page, site):
    page.click("[data-preset=fake_full]")
    assert page.input_value("#text") == "Search React jobs on jobs.example.com"
    page.click("#send")
    page.wait_for_selector("[data-question]")
    assert page.inner_text("#send") == "Answer" and "Which city" in page.get_attribute("#text", "placeholder")
    assert page.is_visible("#liveImg") and page.is_visible("#stop")
    assert "#token" not in page.url  # the token left the address bar
    page.fill("#text", "Khulna")
    page.press("#text", "Enter")
    page.wait_for_selector("[data-approval] button.primary")
    assert "Khulna" in page.inner_text("[data-approval]")
    page.click("[data-approval] button.primary")
    page.wait_for_selector(".card.done")
    assert "in Khulna" in page.inner_text(".card.done") and "not checked" in page.inner_text(".card.done")
    assert page.inner_text("[data-approval]").strip().endswith("Approved")
    assert not page.is_visible("#stop")
    task_id = page.get_attribute(".item.sel", "data-task")
    assert site[1].get(task_id).status == "done"


def test_reject_stop_and_retry(page):
    page.click("[data-preset=fake_full]")
    page.click("#send")
    page.wait_for_selector("[data-question]")
    page.click("#stop")
    page.wait_for_selector(".card.error")
    assert "Stopped." in page.inner_text(".card.error")
    first = page.get_attribute(".item.sel", "data-task")
    page.click(".card.error button")  # Retry starts the same task again, as a new task
    page.wait_for_function(f"document.querySelector('.item.sel') && document.querySelector('.item.sel').dataset.task !== '{first}'")
    page.wait_for_selector("[data-question]")
    page.wait_for_function("document.querySelector('#send').textContent === 'Answer'")
    page.fill("#text", "Dhaka")
    page.click("#send")
    page.wait_for_selector("[data-approval] button.danger")
    page.click("[data-approval] button.danger")
    page.wait_for_selector(".card.error")
    assert "not_approved" in page.inner_text(".card.error")


def test_failing_task_and_history_after_reload(page, site):
    page.click("[data-preset=fake_fail]")
    page.click("#send")
    page.wait_for_selector(".card.error")
    task_id = page.get_attribute(".item.sel", "data-task")
    page.reload()  # a reconnect: history comes back from the server
    page.wait_for_selector("#dot.on")
    page.click(f"[data-task='{task_id}']")
    page.wait_for_selector(".card.error")
    assert "model_error" in page.inner_text(".card.error") and page.is_visible(".card.error button")


def test_a_wrong_token_opens_settings(browser, site):
    tab = browser.new_page()
    tab.goto(f"{site[0]}/dev#token=wrong")
    tab.wait_for_selector("#settings[open]")
    tab.fill("#tokenIn", TOKEN)
    tab.click("#saveSettings")
    tab.wait_for_selector("#dot.on")
    tab.wait_for_selector("[data-preset=fake_quick]")
    tab.close()


def test_suggestion_cards(page):
    page.wait_for_selector("[data-feed] .count")
    assert page.inner_text("[data-feed] .count") == "3"
    page.click("[data-feed]")
    page.wait_for_selector("[data-suggestion]")
    assert page.locator("[data-suggestion]").count() == 4
    assert "never sent this sender's mail" in page.inner_text("[data-suggestion='2']")
    assert "Why: When an email from karim@" in page.inner_text("[data-suggestion='1']")
    assert page.locator("[data-suggestion='1'] details").count() == 0  # one item: no list
    batch = page.locator("[data-suggestion='3'] details")
    assert batch.locator("summary").inner_text() == "3 items" and not batch.locator("li").first.is_visible()
    batch.locator("summary").click()
    assert batch.locator("li").count() == 3 and batch.locator("li").first.is_visible()
    assert "What it has learned" in page.inner_text("#pane") and page.locator(".belief").count() == 2
    page.click("[data-suggestion='1'] button.primary")  # Do it: a task does it, and the card links to it
    page.wait_for_selector("[data-suggestion='1'][data-status=accepted]")
    page.click("[data-suggestion='1'] button:has-text('See how')")
    page.wait_for_selector(".card.done")
    assert "quick: Forward the email" in page.inner_text("#thread")
    page.click("[data-feed]")
    page.wait_for_selector("[data-suggestion]")
    page.click("[data-suggestion='3'] button")  # Undo on the automatic action
    page.wait_for_selector("[data-suggestion='3'][data-status=undone]")
    page.click("[data-suggestion='2'] button:has-text('Not now')")
    page.wait_for_selector("[data-suggestion='2'][data-status=dismissed]")
    asked = page.locator("[data-suggestion='2000001']")  # a habit question: one button per option, then the follow-up
    assert asked.locator("button").all_inner_texts() == ["Always", "Never", "Only sometimes", "Not sure"]
    asked.locator("[data-option=sometimes]").click()
    asked.locator("button:has-text('only for returning customers')").click()
    page.wait_for_selector("[data-suggestion='2000001'][data-status=answered]")
    assert page.locator("[data-feed] .count").count() == 0
    page.reload()  # the cards come back from the server, as they are now
    page.wait_for_selector("#dot.on")
    page.click("[data-feed]")
    page.wait_for_selector("[data-suggestion='2'][data-status=dismissed]")
    assert page.locator("button:has-text('+1 hour')").count() == 0  # the fake feed has no world to move


def test_forget_a_belief_and_watch_a_page(page, site):
    sent = []
    page.on("websocket", lambda ws: ws.on("framesent", lambda frame: sent.append(frame)))
    page.reload()  # a new socket, watched from the start
    page.wait_for_selector("#dot.on")
    page.click("[data-feed]")
    page.wait_for_selector("[data-belief='fake-forward']")
    page.click("[data-belief='fake-forward'] button:has-text('Forget')")
    page.wait_for_selector("[data-belief='fake-forward']", state="detached")
    assert page.locator(".belief").count() == 1
    assert {"type": "belief_reply", "id": "fake-forward", "reply": "forget"} in [json.loads(frame) for frame in sent]
    page.fill("#watchForm [name=task]", "New React jobs")
    page.fill("#watchForm [name=url]", "https://jobs.example.com/")
    page.click("#watchForm button")
    watches = site[2]
    end = time.monotonic() + 10
    while not any(w["seen"] for w in watches.list()) and time.monotonic() < end:
        time.sleep(0.05)  # the scheduler takes the first look: the baseline, no card
    [watch] = watches.list()
    assert watch["every_hours"] == 6 and watch["seen"] == 3 and not watches.runs
    assert page.locator("[data-suggestion]:has-text('New React jobs')").count() == 0
    assert watches.run(watch["id"])
    card = page.locator("[data-suggestion]:has-text('1 new result for: New React jobs')")
    card.wait_for()
    assert card.locator("li").all_inner_texts() == ["React Developer #4 - Acme Ltd"]
    card.locator("button:has-text('Stop watching')").click()
    page.wait_for_selector("[data-suggestion][data-status=stopped]")
    assert watches.list()[0]["status"] == "stopped"
