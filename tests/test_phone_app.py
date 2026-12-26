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


def test_each_specialist_of_a_handed_off_task_has_its_own_part_of_the_turn(browser, site):  # noqa: F811
    from server import contract
    from server.legs import handoff
    from specialists.note import Note
    from specialists.router import route
    hub = site[1]
    task = "According to HR's email, on what date does the office reopen? Then put it in cell B2 of plan.xlsx."
    record = hub.create(task)
    first, second = route(task)
    for msg in (handoff(record.id, first, 1, 2, None), contract.message("status", record.id, text="Reading the email"),
                contract.message("status", record.id, text="Found: Monday, 21 December 2026"),
                handoff(record.id, second, 2, 2, Note("browser", found="Monday, 21 December 2026", where="http://x/mail/2")),
                contract.message("done", record.id, result="Wrote it into B2 in plan.v2.xlsx", verified=True)):
        hub.publish(msg)
    hub.set_status(record.id, "done")
    context, tab, errors = _open(browser, site, 412, 880)
    tab.click("[data-tab=chat]")
    turn = tab.locator(f"#t-{record.id}")
    turn.wait_for()
    assert [c.get_attribute("data-specialist") for c in turn.locator(".handoff").all()] == ["browser", "office"]
    assert turn.locator(".handoff .count").all_inner_texts() == ["1 of 2", "2 of 2"]
    assert "Monday, 21 December 2026" in turn.locator(".baton").inner_text()
    assert "Checked in the file" in turn.inner_text()
    context.close()
    assert errors == []


def test_the_social_specialists_advice_comes_before_the_buttons(browser, site):  # noqa: F811
    import os
    from server import contract
    from specialists.router import route
    hub = site[1]
    task = "Publish a post on my page about the fresh bread"
    record = hub.create(task)
    advice = {"level": "advise", "title": "This would be post number 4 today; your line is 3.",
              "reasons": ["This would be post number 4 today; your line is 3."],
              "evidence": "From your record: none of your last 6 posting days went past 3 posts. This would be the first.",
              "suggestion": "Schedule it for tomorrow morning, or join it with today's last post."}
    from server.legs import handoff
    for msg in (handoff(record.id, route(task)[0], 1, 1, None),
                contract.message("status", record.id, text="Writing the post"),
                contract.message("approval", record.id, id="a9", action="Publish now", url="http://127.0.0.1/social/compose",
                                 fields={"Post text": "Fresh bread is out at 9!"}, advice=advice)):
        hub.publish(msg)
    hub.set_status(record.id, "waiting")
    for width, height, name in ((412, 880, "phone_11_advice"), (1280, 820, "wide_11_advice")):
        context, tab, errors = _open(browser, site, width, height)
        tab.click("[data-tab=chat]") if width < 900 else None
        card = tab.locator("#t-" + record.id + " [data-approval=a9]")
        card.wait_for()
        assert "MY ADVICE FIRST" in card.inner_text().upper() and "Better: Schedule it for tomorrow" in card.inner_text()
        assert card.locator("button").all_inner_texts() == ["Take advice", "Do it anyway"]
        if os.environ.get("SAVE_UI_SHOTS"):
            card.scroll_into_view_if_needed()
            tab.wait_for_timeout(400)  # the tab pill's transition
            tab.screenshot(path=f"docs/ui/{name}.jpg", quality=82, type="jpeg")
        context.close()
        assert errors == []


def test_the_weekly_social_review_is_a_card_on_home(browser, site):  # noqa: F811
    import json
    import os
    from social.review import SAMPLE_WEEK as week
    for width, height, name in ((412, 880, "phone_12_week"), (1280, 820, "wide_12_week")):
        context, tab, errors = _open(browser, site, width, height)
        tab.route("**/social/review", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(week)))
        tab.reload()
        card = tab.locator("[data-review]")
        card.wait_for()
        text = card.inner_text()
        assert "9 posts on 4 days, 14 replies." in text and "610 people" in text and "keep to 3 a day" in text
        if os.environ.get("SAVE_UI_SHOTS"):
            tab.evaluate("document.querySelector('[data-review]').scrollIntoView({block: 'center'})")
            tab.wait_for_timeout(300)
            tab.screenshot(path=f"docs/ui/{name}.jpg", quality=82, type="jpeg")
        context.close()
        assert errors == []


def test_the_vault_page_lists_adds_and_removes_logins_without_showing_a_value(browser, site):  # noqa: F811
    import json
    import os
    for width, height, name in ((412, 880, "phone_13_vault"), (1280, 820, "wide_13_vault")):
        context, tab, errors = _open(browser, site, width, height)
        tab.click("#me")
        tab.click("text=Accounts and vault")
        tab.locator("[data-secret=SHOP_PASSWORD]").wait_for()
        assert "shop.example.com" in tab.inner_text("[data-secret=SHOP_PASSWORD]")
        assert "Last used" in tab.inner_text("[data-secret=SHOP_PASSWORD]")
        assert "null" not in tab.inner_text("#sheetIn") and "undefined" not in tab.inner_text("#sheetIn")
        if width < 600:
            tab.fill("#vHosts", "www.daraz.com.bd")
            assert tab.input_value("#vName") == "DARAZ_PASSWORD"  # named from the site until you type a name
            tab.fill("#vValue", "s3cret-value")
            tab.click("text=Save login")
            tab.locator("[data-secret=DARAZ_PASSWORD]").wait_for()
            assert "s3cret-value" not in tab.content()
            row = tab.locator("[data-secret=DARAZ_PASSWORD]")
            row.locator("text=Remove").click()
            row.locator("text=Yes").click()
            tab.wait_for_function("!document.querySelector('[data-secret=DARAZ_PASSWORD]')")
        if os.environ.get("SAVE_UI_SHOTS"):
            tab.wait_for_timeout(3300)  # the "Removed" toast has gone
            tab.screenshot(path=f"docs/ui/{name}.jpg", quality=82, type="jpeg")
        context.close()
        assert errors == []
    # from a phone over plain http the page says why it cannot add, and still lists what is saved
    context, tab, errors = _open(browser, site, 412, 880)
    blocked = {"available": True, "store": "Windows Credential Manager", "can_add": False, "plain_file": False,
               "why_not": "Adding a password from another device needs the server started with --tls.", "secrets": []}
    tab.route("**/vault", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(blocked)))
    tab.click("#me")
    tab.click("text=Accounts and vault")
    tab.wait_for_selector("text=needs the server started with --tls")
    assert tab.locator("#vaultAdd").count() == 0
    context.close()
    assert errors == []


def test_a_login_page_shows_a_login_card_in_the_chat(browser, site):  # noqa: F811
    import os
    for width, height, name in ((412, 880, "phone_14_login"), (1280, 820, "wide_14_login")):
        context, tab, errors = _open(browser, site, width, height)
        if width < 600:
            tab.click("[data-tab=chat]")
        tab.fill("#text", "Log in to jobs.example.com and search React jobs")
        tab.click("#send")
        card = tab.locator("[data-login]").last
        card.wait_for()
        assert "Log in to jobs.example.com" in card.inner_text() and "never sees it" in card.inner_text()
        card.locator("input[name=username]").fill("me@exa")  # a message arriving mid-typing redraws the chat
        tab.evaluate("render()")
        assert tab.locator("[data-login] input[name=username]").last.input_value() == "me@exa"
        tab.locator("[data-login] input[name=username]").last.fill("")
        if os.environ.get("SAVE_UI_SHOTS"):
            tab.evaluate("[...document.querySelectorAll('[data-login]')].pop().scrollIntoView({block: 'center'})")
            tab.wait_for_timeout(600)
            tab.screenshot(path=f"docs/ui/{name}.jpg", quality=82, type="jpeg")
        if width < 600:
            card.locator("input[name=username]").fill("me@example.com")
            card.locator("input[name=password]").fill("s3cret-login")
            card.get_by_role("button", name="Save and log in").click()
            tab.locator("[data-login] .decided").last.wait_for()
            assert "Saved in the vault" in tab.locator("[data-login]").last.inner_text()
            tab.wait_for_function("document.querySelector('#text').placeholder.startsWith('Answer')")  # the task went on
            assert "s3cret-login" not in tab.content()
            tab.fill("#text", "Dhaka")  # answer the task's next question, so the composer starts a new task again
            tab.click("#send")
            tab.wait_for_selector(".need .go")
        else:
            card.get_by_role("button", name="I logged in myself").click()
            tab.locator("[data-login] .decided").last.wait_for()
            assert "You logged in" in tab.locator("[data-login]").last.inner_text()
        context.close()
        assert errors == []
