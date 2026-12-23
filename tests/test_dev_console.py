"""The dev console (/dev) in Chromium against a live server with the fake runner: every card, stop, retry, reconnect."""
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
    server = uvicorn.Server(uvicorn.Config(create_app(hub, runner, TOKEN, "fake", PRESETS, FakeFeed(hub, runner.submit)), host="127.0.0.1", port=port,
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", hub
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
    assert page.inner_text("[data-feed] .count") == "2"
    page.click("[data-feed]")
    page.wait_for_selector("[data-suggestion]")
    assert page.locator("[data-suggestion]").count() == 3
    assert "never sent this sender's mail" in page.inner_text("[data-suggestion='2']")
    assert "Why: When an email from karim@" in page.inner_text("[data-suggestion='1']")
    assert "What it has learned" in page.inner_text("#pane") and page.locator(".belief").count() == 3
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
    assert page.locator("[data-feed] .count").count() == 0
    page.reload()  # the cards come back from the server, as they are now
    page.wait_for_selector("#dot.on")
    page.click("[data-feed]")
    page.wait_for_selector("[data-suggestion='2'][data-status=dismissed]")
    assert page.locator("button:has-text('+1 hour')").count() == 0  # the fake feed has no world to move
