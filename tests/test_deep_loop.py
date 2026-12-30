"""Found by testing the loop hard: steps judged too early, push-backs that were wrong, pages the reader could not read."""
from types import SimpleNamespace

import pytest

import done_gate
import fresh
import guard
import human
import page_dialogs
import runtime
import whole_list
import worklist
from actions import Action, execute_turn
from loop_rig import act, browser, click, rig  # noqa: F401  (fixtures)
from page_moves import key_name, option_of
from perception import observe
from propose import _press


def tried(ran):
    return [(r["type"], r["reason"]) for r in ran.episode.state.failures]


@pytest.mark.parametrize("name", ["getAttribute", "attributes", "matches", "closest", "querySelector", "querySelectorAll", "getElementById", "id"])
def test_a_page_whose_names_hide_the_browsers_own_can_be_read(rig, name):  # noqa: F811
    ran = rig(f'<form name={name}><input name={name} aria-label=Field></form><form method=post><input name={name} aria-label=Two><button>Go</button></form>')
    assert len(ran.views[0].elements) == 3


def test_a_send_that_answers_late_is_waited_for_and_counts_as_done(rig):  # noqa: F811
    html = """<button onclick="fetch('/api',{method:'POST'}).then(()=>p.innerText='Sent')">Send</button><p id=p></p>"""
    ran = rig(html, [click("Send")], task="Send it", slow={"/api": 1200})
    assert ran.episode.state.completed[0]["type"] == "click_element" and len(ran.episode.state.commits) == 1


def test_a_send_that_shows_nothing_is_not_sent_twice(rig):  # noqa: F811
    ran = rig("<button onclick=\"fetch('/api',{method:'POST'})\">Send</button>", [click("Send"), click("Send")], task="Send it")
    assert [path for _, path, _ in ran.sent].count("/api") == 1
    assert tried(ran)[1][1].startswith("already_done")


@pytest.mark.parametrize("ms", [60, 300])
def test_a_page_that_opens_a_moment_after_the_click_is_a_success(rig, ms):  # noqa: F811
    ran = rig(f"<button onclick=\"setTimeout(()=>location.href='/n',{ms})\">Go on</button>", [click("Go on")])
    assert not tried(ran) and ran.page.url.endswith("/n")


def test_a_popover_and_a_focused_field_count_as_a_change(rig):  # noqa: F811
    ran = rig('<div id=m popover>Menu</div><button popovertarget=m>More</button><input aria-label=Field>', [click("More")])
    assert not tried(ran)
    assert not tried(rig('<input aria-label=Field>', [click("Field")]))


def test_an_approval_holds_on_a_page_with_a_clock_but_not_when_the_words_change(rig):  # noqa: F811
    html = """<p id=c>12:00:01</p><p id=t>Total 10</p><form method=post action=/pay><button>Pay now</button></form>"""
    for change, runs in (("c.innerText = '12:00:09'", True), ("t.innerText = 'Total 99'", False)):
        ran = rig(html, [click("Pay now")], task="Pay it", answer=None)
        assert ran.episode.status == "waiting_for_human" and not ran.episode.state.failures  # waiting is no failure
        ran.page.evaluate(change)
        human.resolve_approval(ran.episode, ran.page, True)
        assert bool([s for s in ran.sent if s[0] == "POST"]) is runs
        if not runs:
            assert ran.episode.state.last_failure["reason"].startswith("page_changed")


def test_a_no_is_told_to_the_policy(rig):  # noqa: F811
    ran = rig("<form method=post action=/s><button>Send</button></form>", [click("Send")], task="Send it", answer=None)
    human.resolve_approval(ran.episode, ran.page, False)
    assert ran.episode.state.last_failure["reason"] == "not_approved" and not ran.sent


def test_a_confirm_window_nobody_approved_gets_no_then_a_card(rig):  # noqa: F811
    html = """<button aria-label="Bin" onclick="if(confirm('Delete this order?'))fetch('/gone',{method:'POST'})">x</button>"""
    ran = rig(html, [click("Bin"), click("Bin")], task="Delete the order")
    assert tried(ran)[0][1].startswith("page_asked: 'Delete this order?'")
    assert len(ran.cards) == 1 and [s[1] for s in ran.sent] == ["/gone"]


def test_an_approved_press_does_not_say_yes_to_something_else(rig):  # noqa: F811
    html = """<form method=post action=/s><button onclick="return confirm('Also pay $50?')">Send</button></form>"""
    ran = rig(html, [click("Send")], task="Send it")
    assert not ran.sent and "Also pay" in tried(ran)[0][1]
    ran = rig(html.replace("Also pay $50?", "Send now?"), [click("Send")], task="Send it")
    assert ran.sent


def test_an_alert_is_read_to_the_model(rig):  # noqa: F811
    ran = rig("<button onclick=\"alert('Saved as draft')\">Keep</button>", [click("Keep")])
    assert ran.episode.state.completed[0]["reason"] == "page_said: 'Saved as draft'"


def test_the_card_carries_the_pages_question():
    state = SimpleNamespace(failures=[{"reason": page_dialogs.ASKED + "'Delete it?', and it was answered with No", "at": "u", "params": {"id": 4}}])
    assert page_dialogs.question(state, 4, "u") == "Delete it?" and page_dialogs.question(state, 5, "u") == ""


OPTIONS = [{"text": t, "value": v, "off": False, "on": False} for t, v in (("1", "2"), ("2", "3"), ("New York", "ny"), ("York", "yo"))]


@pytest.mark.parametrize("wanted, text", [("2", "2"), ("ny", "New York"), ("new york", "New York"), (" York ", "York"), ("New", "New York")])
def test_an_option_is_found_by_its_words_first(wanted, text):
    assert option_of(OPTIONS, wanted)["text"] == text


def test_an_option_that_fits_two_or_none_is_not_guessed():
    assert option_of(OPTIONS, "ork") is None and option_of(OPTIONS, "Boston") is None


def test_select_says_what_there_is_and_keeps_earlier_choices(rig):  # noqa: F811
    page = rig("<select aria-label=One><option>Red<option>Blue</select><select multiple aria-label=Many><option>A<option>B</select>").page
    ids = {e["label"]: e["id"] for e in observe(page).elements}
    pick = lambda name, option: execute_turn(page, [Action("select", {"id": ids[name], "option": option})])[0]  # noqa: E731
    assert "['Red', 'Blue']" in pick("One", "Green").reason and pick("One", "Red").success
    assert pick("Many", "A").success and pick("Many", "B").success
    assert page.evaluate("[...document.querySelectorAll('select')[1].selectedOptions].length") == 2


@pytest.mark.parametrize("said, key", [("Ctrl+A", "Control+a"), ("enter", "Enter"), ("Esc", "Escape"), ("cmd+shift+k", "Meta+Shift+k"),
                                       ("+", "+"), ("a", "a"), ("page down", "PageDown"), ("\n", "Enter")])
def test_key_names_are_read_as_meant(said, key):
    assert key_name(said) == key


def test_scroll_moves_the_list_inside_the_page_and_says_when_it_ends(rig):  # noqa: F811
    html = ('<div style="display:flex;height:400px;overflow:hidden"><nav style="width:200px">Side</nav>'
            '<main id=m style="flex:1;overflow:auto"><div style="height:700px">List</div></main></div>')
    page = rig(html).page
    results = [execute_turn(page, [Action("scroll", {})])[0] for _ in range(3)]
    assert results[0].success and page.evaluate("m.scrollTop") > 200 and results[-1].reason.startswith("at_the_bottom")


def test_the_same_small_failure_on_three_pages_is_no_loop():
    fails = [{"type": "scroll", "params": {}, "reason": "at_the_bottom", "at": at, "step": n, "after": n} for n, at in enumerate("abc")]
    done = [{"type": "click_element"}] * 3
    assert not guard.repeated(SimpleNamespace(failures=fails, completed=done, step=6, visited=list("abc")))


def typed(**params):
    return SimpleNamespace(completed=[{"type": "type", "params": {"id": 1, **params}}], visited=["u", "u"], batch=False, plan=None,
                           hints={}, notes=[], worklist=None, failures=[])


def test_a_second_tag_or_search_may_be_typed_but_not_a_second_price():
    again = Action("type", {"id": 1, "text": "Django"})
    assert guard.refusal(again, typed(text="Python"), [{"id": 1, "value": ""}]) == ""
    assert guard.refusal(again, typed(text="lamp", submit=True), [{"id": 1, "value": "lamp"}]) == ""
    assert guard.refusal(Action("type", {"id": 1, "text": "11"}), typed(text="10"), [{"id": 1, "value": "10"}]).startswith("already_typed")


@pytest.mark.parametrize("html, turn", [
    ('<form onsubmit="return false"><input aria-label=Search name=q><button>Search</button></form>', act("type", id="Search", text="lamp", submit=True)),
    ('<form onsubmit="return false"><input aria-label=Name name=q><button>Saved</button></form>', act("type", id="Name", text="Sami"))])
def test_a_form_that_was_sent_by_script_is_not_called_unsaved(rig, html, turn):  # noqa: F811
    assert not [r for r in tried(rig(html, [turn])) if "unsaved" in r[1]]


def test_the_model_sees_ticks_and_disabled_buttons(rig):  # noqa: F811
    from policy_prompt import turn
    ran = rig('<label><input type=checkbox checked> News</label><button disabled>Pay</button>'
              '<style>.h{position:absolute;opacity:0;z-index:-1}</style><input id=t type=checkbox class=h><label for=t>Terms</label>')
    said = turn(ran.views[0], ran.episode.state)
    assert '"checked": true' in said and '"disabled": true' in said and '"checked": false' in said and "Terms" in said


@pytest.mark.parametrize("task", ["Add up the totals of all orders", "Update me on all open orders"])
def test_a_question_about_all_is_no_batch(task):
    assert not worklist.is_batch(task)
    assert worklist.is_batch("Archive all newsletters")


@pytest.mark.parametrize("task", ["Send me the list of open jobs", "Share what the top story is", "Post office opening hours, please find them",
                                  "Submit deadline: when is it?", "Buy or rent: which is cheaper"])
def test_a_question_that_starts_like_a_command_is_not_pushed_back(task):
    state = SimpleNamespace(task=task, risky_turns=0, mandate=None, failures=[], worklist=None, completed=[], batch=False)
    assert done_gate.push_back(state) is None
    state.task = "Send the report to Karim"
    assert "unacted" in done_gate.push_back(state)


def test_which_questions_are_about_a_whole_list():
    assert whole_list.kind("Open the cheapest laptop") is None and whole_list.kind("What is the cheapest laptop?") == "most"
    assert whole_list.kind("কতজন গ্রাহক আছে") == "count" and whole_list.kind("সবচেয়ে কম দাম কত") == "most"


def test_a_day_in_a_calendar_is_not_a_page_number():
    state = SimpleNamespace(plan=None, hints={"whole_list": "count"}, notes=[], failures=[], visited=["http://x.test/jobs?page=1"])
    day, page = {"id": 1, "text": "15", "tag": "button"}, {"id": 1, "text": "2", "tag": "a", "path": "/jobs?page=2"}
    press = Action("click_element", {"id": 1})
    assert whole_list.page_first(press, state, [day]) == "" and whole_list.page_first(press, state, [page]) == whole_list.FIRST


def test_too_many_items_are_said_so():
    from actions import _RUN
    out = _RUN["worklist"](None, {"items": [f"Job {n}" for n in range(51)]})
    assert out.reason.startswith("worklist_too_long")


def test_a_list_that_swaps_in_place_is_followed(rig):  # noqa: F811
    page = rig("""<h1>Jobs</h1><p id=c>Job A</p><nav class=pagination><a rel=next href="/jobs2" onclick="event.preventDefault();
        setTimeout(()=>{history.pushState(0,'','/jobs2');c.textContent='Job B';this.remove()},400)">Next</a></nav>""").page
    state = SimpleNamespace(batch=True, worklist=None)
    assert worklist.more_pages(page, state) and "Job B" in page.inner_text("#c")


def test_approval_needed_on_a_control_is_the_press_itself():
    assert _press(Action("approval_needed", {"id": 3})).type == "click_element" and _press(Action("approval_needed", {})).type == "approval_needed"


def test_a_clock_is_not_a_change_but_a_price_is():
    assert fresh.calm("At 12:04:31 pm, 3 min ago. Total 10") == fresh.calm("At 1:05, 9 minutes ago. Total 10") != fresh.calm("At 1:05, 9 min ago. Total 99")
    assert runtime.fresh is fresh


def test_gemini_points_on_its_own_grid():
    import config
    import model_gemini
    point = model_gemini.on_page([Action("click_xy", {"x": 500, "y": 1000}), Action("click_xy", {"x": "?"}), Action("key", {"key": "a"})])
    assert point[0].params == {"x": config.VIEWPORT["width"] / 2, "y": round(config.VIEWPORT["height"] * 0.999, 1)}
    assert point[1].params == {"x": "?"} and point[2].params == {"key": "a"}
    import policy_prompt
    assert "with screenshot pixel x and y" in policy_prompt.RULES  # what the Gemini adapter replaces


def test_a_column_head_that_sorts_is_listed(rig):  # noqa: F811
    table = "<table class={}><tr><th>Due</th><th>Name</th></tr><tr><td>5</td><td>Ada</td></tr></table>"
    assert [e["text"] for e in rig(table.format("tablesorter")).views[0].elements] == ["Due", "Name"]
    assert not rig(table.format("plain")).views[0].elements


ENDLESS = """<div id=l></div><script>let n = 0, busy = false;
  const more = () => { for (let i = 0; i < 20; i++) l.insertAdjacentHTML('beforeend', '<p style="height:60px">Row ' + (++n) + '</p>'); busy = false; };
  more(); addEventListener('scroll', () => { if (!busy && n < 80 && innerHeight + scrollY > document.body.scrollHeight - 50) { busy = true; setTimeout(more, 500); } });</script>"""


def test_a_page_that_loads_as_you_scroll_is_read_to_its_end(rig):  # noqa: F811
    ran = rig(ENDLESS, [act("done", answer="Row 20"), act("scroll", direction="end"), act("done", answer="Row 80")],
              task="Scroll until no more rows load and tell me the last one")
    assert tried(ran)[0][1].startswith("not_done_yet: scroll") or "scroll" in tried(ran)[0][1]
    assert "Row 80" in ran.page.inner_text("body") and ran.episode.state.completed[0]["reason"].startswith("at_the_bottom")


def test_a_page_that_fills_itself_late_is_looked_at_again_before_the_person_is_asked(rig):  # noqa: F811
    html = "<h1>Quotes</h1><p id=q></p><script>setTimeout(() => q.textContent = 'Albert Einstein: The world as we have created it.', 2500)</script>"
    ran = rig(html, [act("ask_user", question="The page appears to be empty of quotes. Is this the right page?"),
                     act("done", answer="Einstein")], task="Who said the first quote?")
    kinds = [r["type"] for r in ran.episode.state.completed]
    assert kinds == ["wait", "done"] and ran.episode.state.completed[0]["reason"].startswith("more_loaded")


def test_the_item_that_was_done_is_ticked_off_not_the_first_one():
    items = [{"item": name, "status": "todo", "at": "p"} for name in ("#1017", "#1012", "#1004")]
    done = lambda answer: [e["item"] for e in worklist.record(items, {"type": "done", "params": {"answer": answer}}) if e["status"] == "done"]  # noqa: E731
    assert done("Marked order #1004 as overdue.") == ["#1004"] and done("Marked it.") == ["#1017"]
    assert done("#1012 and #1004 are left") == ["#1017"] and done("Order #10040 done") == ["#1017"]


def test_a_finished_list_opens_the_page_of_its_first_item():
    went = []
    page = SimpleNamespace(url="p5", goto=went.append)
    state = SimpleNamespace(batch=True, worklist=[{"item": "#1017", "status": "todo", "at": "p4"}], completed=[{"type": "worklist", "reason": ""}])
    worklist.back(page, state, "")
    state.completed[-1]["reason"] = worklist.MORE
    worklist.back(page, state, "")
    assert went == ["p4"]


def test_a_filled_field_names_the_button_to_press():
    form = {"in_form": True, "form_action": "/p/1"}
    elements = [{"id": 1, "value": "9.35", **form}, {"id": 2, "text": "Search", "submit": True, "in_form": True, "form_action": "/s"},
                {"id": 3, "text": "Save changes", "submit": True, **form}]
    said = guard.refusal(Action("type", {"id": 1, "text": "10.29"}), typed(text="9.35"), elements)
    assert "press 'Save changes' (id 3) now" in said


def test_the_model_is_told_its_earlier_steps_by_name(rig):  # noqa: F811
    from policy_prompt import turn
    ran = rig("<a href=/in>Log in</a>", [click("Log in"), click("Log out")], pages={"/in": "<h1>Hello</h1><a href=/out>Log out</a>"},
              task="Log in and then log out again")
    assert ran.episode.state.trail == ["pressed 'Log in' (now on /in)", "pressed 'Log out' (now on /out)"]
    assert "pressed 'Log out' (now on /out)" in turn(ran.views[-1], ran.episode.state)


def test_the_words_the_model_reads_follow_the_screen(rig):  # noqa: F811
    html = "<h1>First</h1>" + "".join(f"<p style='height:4px;margin:0;overflow:hidden'>Row number {n}</p>" for n in range(1, 2001))
    ran = rig(html, [act("scroll"), act("scroll"), act("scroll"), act("scroll", direction="end"), act("done", answer="ok")],
              task="What is the last row? Scroll to the end")
    top, end = ran.views[0].text, ran.views[-1].text
    assert top.startswith("First") and "Row number 2000" not in top
    assert "left out" in end and "Row number 2000" in end and len(end) < 6100


def test_the_part_around_the_screen_is_cut_out():
    from context_builder import cut
    text = " ".join(f"w{n}" for n in range(5000))
    half = cut(text, 0.5)
    assert cut(text) == text[:6000] and half.startswith("w0 ") and " w2500 " in half and " w4900 " not in half
    assert cut(text, 1.0).endswith("w4999") and cut("short", 1.0) == "short"


def test_how_many_needs_a_number():
    asked = SimpleNamespace(task="Which is cheaper, and how many copies of each are in stock?", failures=[])
    said = lambda answer: done_gate.uncounted(asked, answer)  # noqa: E731
    assert "gives no number" in said("'Sharp Objects' costs £47.82 and is in stock.")
    assert "gives no number" in said("Both books are in stock, so at least one copy is there")
    assert not said("Sharp Objects: 20 copies") and not said("None are left") and not said("The page does not say")
    asked.failures = [{"reason": said("in stock")}]
    assert not said("in stock") and not done_gate.uncounted(SimpleNamespace(task="Is it in stock?", failures=[]), "yes")


def test_a_secret_that_is_not_saved_says_what_to_do_and_never_its_name():
    import vault
    page = SimpleNamespace(url="https://x.test/login")
    result = vault.fill_secret(page, {"id": 3, "secret_name": "SuperSecretPassword!"})
    assert not result.success and "use type with that text" in result.reason and "SuperSecret" not in result.reason


def test_after_logging_out_it_does_not_log_in_again():
    import once
    page = SimpleNamespace(url="https://x.test/login", elements=[{"id": 1, "label": "Username"}, {"id": 2, "text": "Login"}, {"id": 3, "text": "Help"}])
    state = lambda task, trail: SimpleNamespace(task=task, trail=trail, commits=[], failures=[], worklist=None)  # noqa: E731
    out, press = ["pressed 'Login' (now on /home)", "pressed 'Logout' (now on /login)"], Action("click_element", {"id": 2})
    task = "Log in, tell me the message, and then log out again."
    for action in (press, Action("type", {"id": 1, "text": "tom"})):
        assert once.again(action, state(task, out), page).startswith("logged_out")
    assert not once.again(press, state(task, out[:1]), page) and not once.again(Action("click_element", {"id": 3}), state(task, out), page)
    assert not once.again(press, state("Log out, then log in as Ada", out), page) and not once.again(press, state("Update my profile", out), page)
