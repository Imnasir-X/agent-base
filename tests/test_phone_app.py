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


def test_a_task_shows_the_live_window_while_it_runs_and_a_receipt_when_done(browser, site):  # noqa: F811
    import os
    from server import contract
    from server.fake_screens import frame
    hub = site[1]
    for width, height, name in ((412, 880, "phone_15"), (1280, 820, "wide_15")):
        record = hub.create("Reply to Karim's invoice email")
        say = lambda kind, **data: hub.publish(contract.message(kind, record.id, **data))  # noqa: E731
        shot = lambda n: say("screenshot", image=frame("Inbox", [f"Invoice INV-2291 ({n})", "Reply", "Send"], n % 3))  # noqa: E731
        shot(0)
        for n, text in enumerate(("Opening the inbox", "Clicking 'Invoice INV-2291'", "Typing the reply"), 1):
            say("status", text=text)
            shot(n)
        say("approval", id="a1", action="Send", url="http://127.0.0.1/mail/compose",
            fields={"To": "karim@supplier.example.com", "Subject": "Re: Invoice INV-2291"})
        hub.set_status(record.id, "waiting")
        context, tab, errors = _open(browser, site, width, height)
        tab.locator(".pulse .pc.hot").wait_for()  # Home first; the task list loads after the socket opens
        assert "needs you" in tab.inner_text(".pulse")
        tab.click("[data-tab=chat]") if width < 900 else tab.locator(".pulse .pc.hot").click()
        turn = tab.locator("#t-" + record.id)
        turn.locator(".need .go").wait_for()
        assert turn.locator(".browser").count() == 1  # the live window shows what it is doing: no list of steps
        assert "Step" not in turn.inner_text() and "Opening the inbox" not in turn.inner_text()
        assert turn.locator(".need .hold").inner_text() == "Nothing happens until you approve."
        turn.locator(".need .go").click()
        turn.locator("[data-approval=a1] .decided").wait_for()
        assert "Approved" in turn.locator("[data-approval=a1]").inner_text()
        say("status", text="Clicking 'Send'")
        shot(4)
        say("done", result="Replied to Karim: payment goes out on Monday.", verified=True)
        receipt = turn.locator("[data-receipt]")
        receipt.wait_for()
        text = receipt.inner_text()
        assert "Checked on the page" in text and "Send" in text and "karim@supplier.example.com" in text
        assert "step" not in text.lower()
        assert receipt.locator("figure").all_inner_texts()[0].startswith("Before") and receipt.locator("figure").count() == 2
        if os.environ.get("SAVE_UI_SHOTS"):
            receipt.scroll_into_view_if_needed()
            tab.wait_for_timeout(3300)  # the toast ("not running": this test has no runner) goes
            tab.screenshot(path=f"docs/ui/{name}_receipt.jpg", quality=82, type="jpeg")
        receipt.locator("figure").first.click()  # the page before, not the live one
        tab.locator("#viewer.on").wait_for()
        assert "Before" in tab.inner_text("#viewerBar")
        tab.click("#closeViewer")
        context.close()
        assert errors == []


def test_a_suggestion_is_two_lines_and_a_swipe_left_is_not_now(browser, site):  # noqa: F811
    context, tab, errors = _open(browser, site, 412, 880)
    if tab.locator("[data-tab=home]").is_visible():
        tab.click("[data-tab=home]")
    tab.locator(".sugwrap").first.wait_for()
    first = tab.locator(".sugwrap").first
    ident = first.get_attribute("data-suggestion")
    assert first.locator(".why").count() == 0  # the why waits behind a tap
    first.locator(".ttl").click()
    assert first.locator(".sug.open .why").count() == 1
    box = first.locator(".sug").bounding_box()
    x, y = box["x"] + box["width"] - 60, box["y"] + 20
    tab.mouse.move(x, y)
    tab.mouse.down()
    for i in range(1, 9):
        tab.mouse.move(x - i * 20, y)
    tab.mouse.up()
    tab.wait_for_function(f"!document.querySelector('[data-suggestion=\"{ident}\"]')")
    context.close()
    assert errors == []


def test_money_and_deletes_are_approved_with_a_slide_not_a_tap(browser, site):  # noqa: F811
    import os
    from server import contract
    hub = site[1]
    record = hub.create("Refund order #1015 and delete the old draft")
    say = lambda kind, **data: hub.publish(contract.message(kind, record.id, **data))  # noqa: E731
    say("approval", id="a1", action="Refund", url="http://127.0.0.1/shop/orders/1015/refund",
        fields={"Order": "#1015", "Amount": "$42.00"}, weight="money")
    hub.set_status(record.id, "waiting")
    context, tab, errors = _open(browser, site, 412, 880)
    tab.click("[data-tab=chat]")
    card = tab.locator("#t-" + record.id + " [data-approval=a1]")
    card.locator("[data-slide]").wait_for()
    assert card.locator(".go").count() == 0  # no Approve button to tap
    assert card.locator(".heavy").inner_text() == "This moves money. It can't be taken back."
    assert card.locator(".slide .say").inner_text() == "Slide to refund" and card.locator(".no").inner_text() == "Don't"
    if os.environ.get("SAVE_UI_SHOTS"):
        card.scroll_into_view_if_needed()
        tab.wait_for_timeout(500)  # the tab bar settles
        tab.screenshot(path="docs/ui/phone_16_slide.jpg", quality=82, type="jpeg")
    thumb, track = card.locator(".thumb"), card.locator(".slide").bounding_box()
    box = thumb.bounding_box()
    y, x0 = box["y"] + box["height"] / 2, box["x"] + box["width"] / 2
    tab.mouse.move(x0, y)
    tab.mouse.down()
    tab.mouse.move(x0 + track["width"] * 0.5, y, steps=8)  # half way, then let go
    tab.mouse.up()
    tab.wait_for_timeout(600)
    assert card.locator(".decided").count() == 0 and thumb.get_attribute("aria-valuenow") == "0"  # sprang back, nothing sent
    tab.mouse.move(x0, y)
    tab.mouse.down()
    tab.mouse.move(x0 + track["width"], y, steps=12)
    tab.mouse.up()
    card.locator(".decided").wait_for()
    assert "Approved" in card.inner_text()

    say("approval", id="a2", action="Delete draft", url="http://127.0.0.1/mail/drafts/3", fields={}, weight="delete")
    second = tab.locator("#t-" + record.id + " [data-approval=a2]")
    second.locator("[data-slide]").wait_for()
    assert second.locator(".heavy").inner_text() == "This deletes it for good."
    second.locator(".thumb").focus()
    tab.keyboard.press("Enter")  # a tap's key does nothing here
    tab.wait_for_timeout(300)
    assert second.locator(".decided").count() == 0
    tab.keyboard.press("End")
    second.locator(".decided").wait_for()
    assert "Approved" in second.inner_text()
    assert not errors
    context.close()


def test_rules_and_trust_per_area(browser, site):  # noqa: F811
    import json
    import os
    hub = site[1]
    path = hub.dir.parent / "areas.json"
    path.unlink(missing_ok=True)
    context, tab, errors = _open(browser, site, 412, 880)
    tab.click("#me")
    tab.get_by_text("Rules and trust").click()
    tab.get_by_role("button", name="Support", exact=True).click()
    card = tab.locator("[data-area='0']")
    assert card.locator("input").first.input_value() == "Support"
    assert card.locator(".dial button.on").inner_text() == "Ask every time"  # a new area starts careful
    card.locator("input").nth(1).fill("127.0.0.1/shop, shop.example.com")
    card.locator("[data-level=edits]").click()
    card = tab.locator("[data-area='0']")  # a tap redraws the sheet
    assert card.locator(".dial button.on").inner_text() == "Changes alone"
    assert card.locator(".told").inner_text() == "Changes inside these sites run on their own. Sends, payments and deletes wait for your OK."
    assert card.locator("input").nth(1).input_value() == "127.0.0.1/shop, shop.example.com"  # typed text survives the redraw
    assert "always ask, whatever the dial says" in tab.locator(".floor").inner_text()
    if os.environ.get("SAVE_UI_SHOTS"):
        tab.wait_for_timeout(300)
        tab.screenshot(path="docs/ui/phone_17_areas.jpg", quality=82, type="jpeg")
    tab.click("#areasSave")
    tab.wait_for_function("document.getElementById('toast').textContent.startsWith('Saved')")
    saved = json.loads(path.read_text())["areas"][0]
    assert (saved["name"], saved["sites"], saved["dial"]) == ("Support", ["127.0.0.1/shop", "shop.example.com"], "edits")
    assert saved["rules"].startswith("Draft replies for my review.") and "refund" in saved["words"]

    tab.get_by_role("button", name="Finance", exact=True).click()
    tab.locator("[data-area='1'] input").first.fill("Support")  # the same name twice: refused, with the reason
    tab.click("#areasSave")
    tab.wait_for_function("document.getElementById('toast').textContent.includes('same name')")
    assert len(json.loads(path.read_text())["areas"]) == 1
    assert not errors
    context.close()
    path.unlink(missing_ok=True)


def test_files_both_ways_in_the_app(browser, site, tmp_path):  # noqa: F811
    import os
    from test_attachments import png
    picture = tmp_path / "receipt.png"
    picture.write_bytes(png((20, 120, 200), 300))
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x")
    context, tab, errors = _open(browser, site, 412, 880)
    tab.click("[data-tab=chat]")
    tab.set_input_files("#pick", [str(video)])
    tab.wait_for_function("document.getElementById('toast').textContent.startsWith('Videos')")
    tab.set_input_files("#pick", [str(picture)])
    chip = tab.locator("#tray [data-att='receipt.png']")
    chip.wait_for()
    tab.wait_for_function("!document.querySelector('#tray .att.up')")  # uploaded
    assert "Picture" in chip.inner_text() and tab.get_attribute("#text", "placeholder") == "Say what to do with it"
    tab.fill("#text", "quick report of React jobs as a spreadsheet")
    if os.environ.get("SAVE_UI_SHOTS"):
        tab.evaluate("document.getElementById('toast').classList.remove('on')")
        tab.wait_for_timeout(400)
        tab.screenshot(path="docs/ui/phone_18_attach.jpg", quality=82, type="jpeg")
    tab.click("#send")
    card = tab.locator(".made[data-file^='jobs']")
    card.wait_for()
    assert "Made for you · Text" in card.inner_text()
    turn = tab.locator(".turn", has=card)
    turn.locator(".given img.pic").wait_for()
    tab.wait_for_function("[...document.querySelectorAll('.given img.pic')].some((i) => i.naturalWidth === 300)")  # fetched with the token
    assert tab.locator("#tray .att").count() == 0  # the tray empties once sent
    if os.environ.get("SAVE_UI_SHOTS"):
        card.scroll_into_view_if_needed()
        tab.evaluate("document.getElementById('toast').classList.remove('on')")
        tab.wait_for_timeout(400)
        tab.screenshot(path="docs/ui/phone_19_made.jpg", quality=82, type="jpeg")
    with tab.expect_download() as got:
        card.locator(".open").click()
    assert got.value.suggested_filename.startswith("jobs") and open(got.value.path()).read().startswith("Title,Company,City")
    tab.click("#me")
    tab.get_by_text("Files", exact=True).click()
    tab.locator("#fileList [data-name='receipt.png']").wait_for()
    assert tab.locator("#fileList [data-name^='jobs']").count() >= 1
    assert not errors
    context.close()
