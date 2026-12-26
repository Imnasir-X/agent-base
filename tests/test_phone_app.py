"""The phone app (/app) in Chromium against the fake runner, at phone and wide-window sizes: question, approval, result."""
import pytest

pytest.importorskip("fastapi")

from tests.test_dev_console import TOKEN, browser, site  # noqa: F401  (shared fixtures: a live server with the fake runner)

pytestmark = pytest.mark.browser


def _open(browser, site, width, height):  # noqa: F811
    context = browser.new_context(viewport={"width": width, "height": height})
    tab = context.new_page()
    errors = []
    tab.on("pageerror", lambda exc: errors.append(str(exc)))
    tab.goto(f"{site[0]}/app#token={TOKEN}")
    tab.wait_for_selector("#dot.on")
    return context, tab, errors


def _answer_then_approve(tab):
    tab.fill("#text", "Search React jobs on jobs.example.com")
    tab.click("#send")
    tab.wait_for_function("document.querySelector('#text').placeholder.startsWith('Answer')")
    tab.fill("#text", "Dhaka")
    tab.click("#send")
    card = tab.wait_for_selector(".need .go")
    assert "Dhaka" in tab.inner_text(".need >> nth=-1")
    assert tab.is_visible("#alert")  # the orange Action Required button
    card.click()
    tab.wait_for_selector(".need .decided")
    tab.wait_for_function("document.querySelector('#chat').innerText.includes('Checked on the page') "
                          "|| document.querySelector('#chat').innerText.includes('Not checked')")
    assert not tab.is_visible("#alert")


def test_phone_tabs_question_approval_and_result(browser, site):  # noqa: F811
    context, tab, errors = _open(browser, site, 412, 880)
    assert tab.is_visible("[data-tab=home]") and tab.is_visible("#home")
    tab.click("[data-tab=chat]")
    _answer_then_approve(tab)
    assert tab.locator(".handoff .tag").last.inner_text().startswith("Browser specialist")
    tab.click("[data-tab=projects]")
    assert tab.locator("#projects .row").count() >= 1
    tab.click("#me")
    assert tab.is_visible("#sheet.on")
    context.close()
    assert errors == []


def test_wide_window_shows_home_beside_the_chat(browser, site):  # noqa: F811
    context, tab, errors = _open(browser, site, 1600, 900)
    assert not tab.is_visible("[data-tab=home]")  # Home is the left column, not a tab
    assert tab.is_visible("#home") and tab.is_visible("#chat")
    _answer_then_approve(tab)
    tab.click("[data-tab=projects]")
    assert tab.is_visible("#projects") and tab.is_visible("#chat") and not tab.is_visible("#home")
    tab.locator(".projlist .p:not(.new)").first.click()
    assert tab.locator("#chat .turn").count() == 1  # one project, its own conversation
    context.close()
    assert errors == []


def test_a_rejected_approval_is_shown_as_not_approved(browser, site):  # noqa: F811
    context, tab, errors = _open(browser, site, 412, 880)
    tab.click("[data-tab=chat]")
    tab.fill("#text", "Search Go jobs on jobs.example.com")
    tab.click("#send")
    tab.wait_for_function("document.querySelector('#text').placeholder.startsWith('Answer')")
    tab.fill("#text", "Sylhet")
    tab.click("#send")
    tab.wait_for_selector(".need .no").click()
    tab.wait_for_selector(".need .decided")
    assert "Not approved" in tab.locator(".need .decided").last.inner_text()
    context.close()
    assert errors == []
