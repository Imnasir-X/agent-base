"""Answers that must hold with any model: the right link is listed, prices are counted by the program, no made-up numbers,
page messages are kept, and list items are ticked off when the model goes straight on. Each case failed on a live site."""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import amounts
import context_builder
import done_gate
import notes
import worklist
from loop_rig import act, browser, click, rig  # noqa: F401
from policy_prompt import turn
from settings import Settings
from state import TaskState

ROOT = Path(__file__).resolve().parents[1]


def test_the_link_the_task_is_about_is_listed_on_a_long_article():
    def link(n, text, y, **more):
        return {"id": n, "tag": "a", "text": text, "x": 5, "y": y, **more}
    crowd = [link(n, f"The history of the tower to {n}", 5000 + n) for n in range(400)]
    page = SimpleNamespace(elements=[*crowd, link(900, "Stephen Sauvestre", 1900, row="Architect")])
    kept = context_builder._budget(page.elements, "Follow the link to the architect of the tower and tell me the year", 50)
    assert 900 in [el["id"] for el in kept] and len(kept) == 50
    near = context_builder._budget([link(1, "a", 9000), link(2, "b", 900), link(3, "c", 5000)], "Read", 1)
    assert near[0]["id"] == 2


def test_a_table_row_names_its_links_and_buttons(rig):  # noqa: F811
    view = rig("<table><tr><th>Architect</th><td><a href=/s>Stephen Sauvestre</a></td></tr>"
               "<tr><td><input type=checkbox></td><td>Order 12</td><td><button>Edit</button></td></tr></table>").views[0]
    rows = {el["text"] or el["tag"]: el.get("row") for el in view.elements}
    assert rows["Stephen Sauvestre"] == "Architect" and rows["Edit"] == "Order 12"


def test_prices_are_counted_by_the_program():
    page = "A £47.82 In stock B £56.50 C £50.00 D £1,054.21 E £13.92"
    told = lambda task, text=page: amounts.told(task, text)  # noqa: E731
    assert told("How many books cost more than £50?").startswith("2 of the 5 prices on this page are more than 50 (56.50, 1,054.21)")
    assert told("How many books cost at least £50?").startswith("3 of the 5") and told("How many books cost no more than £50?").startswith("3 of the 5")
    assert told("How many cost under £10?").startswith("0 of the 5")
    assert "lowest of the 5 prices on this page is 13.92" in told("Which is the cheapest book?")
    assert "highest of the 2 prices on this page is 900" in told("Which phone is the most expensive?", "X ৳500 Y 900 টাকা")
    assert not told("How many orders are more than 50 days old?") and not told("Buy the book for £50") and not told("How many books are there?")


def test_the_price_count_reaches_the_model():
    snap = SimpleNamespace(elements=[], url="u", title="", dom_hash="", raw_screenshot_path="", som_screenshot_path="", text="£60 £40 £70")
    state = TaskState.new("How many books cost more than £50?")
    assert "2 of the 3 prices" in turn(context_builder.build(snap, state, Settings()), state)


def test_a_made_up_count_is_sent_to_the_pages_that_have_it(rig):  # noqa: F811
    home = "<a href=/sharp title='Sharp Objects'>Sharp Obj...</a> £47 In stock <a href=/sapiens>Sapiens</a> £54 In stock"
    task = "Compare 'Sharp Objects' and 'Sapiens': how many copies of each are in stock?"
    ran = rig(home, [act("done", answer="1 copy each"), click("Sharp"), act("done", answer="Sharp Objects 20 copies, Sapiens 1 copy"),
                     act("goto", url="http://form.test/sapiens"), act("done", answer="20 and 7 copies")], task=task,
              pages={"/sharp": "In stock (20 available)", "/sapiens": "In stock (7 available)"})
    said = [rec["reason"] for rec in ran.episode.state.failures]
    assert "Not opened yet: 'Sharp Objects' (id 1), then 'Sapiens' (id 2)" in said[0] and "'Sapiens'" in said[1] and "'Sharp Objects'" not in said[1]
    assert ran.episode.status == "completed"


def test_a_count_the_page_shows_is_accepted(rig):  # noqa: F811
    ran = rig("<a href=/p>Sharp Objects</a> 20 copies", [act("done", answer="20 copies")], task="How many copies of 'Sharp Objects' are there?")
    assert not ran.episode.state.failures
    assert not done_gate.uncounted(SimpleNamespace(task="How many orders are open?", failures=[], trail=[], notes=[]), "12")


def test_what_the_page_said_after_a_step_is_kept(rig):  # noqa: F811
    bar = "<div class=alert>Demo site</div>"
    ran = rig(bar + "<a href=/in>Log in</a>", [click("Log in"), click("Log out")], task="Log in, tell me the message, then log out",
              pages={"/in": bar + "<div id=flash class='flash success'>You logged into a secure area! <a href=#>x</a></div><a href=/out>Log out</a>"})
    kept = [note["note"] for note in ran.episode.state.notes]
    assert len(kept) == 1 and "After you pressed 'Log in'" in kept[0] and "You logged into a secure area!" in kept[0]


def test_a_message_is_noted_once():
    state = notes.hear(TaskState.new("t"), ["Hello there"], "u")
    assert state.notes == [] and state.heard == ["Hello there"]


def items(*done):
    return [{"item": n, "status": "done" if n in done else "todo", "at": "p"} for n in ("Tech News", "Daily Deals", "Book Club")]


def test_going_straight_to_the_next_item_ticks_off_the_one_before():
    state = lambda after: [entry["item"] for entry in after if entry["status"] == "done"]  # noqa: E731
    worked = ["pressed 'Tech News' (now on /3)", "pressed 'Archive' (now on /inbox)"]
    assert state(worklist.moved_on(items(), worked, ["Daily Deals"])) == ["Tech News"]
    assert state(worklist.moved_on(items(), [*worked, "pressed 'Inbox'"], ["Daily Deals"])) == ["Tech News"]
    for trail in (worked[:1], [worked[0], "pressed 'Back to inbox'"], []):  # only opened: nothing was done for it
        assert state(worklist.moved_on(items(), trail, ["Daily Deals"])) == []
    assert state(worklist.moved_on(items(), worked, ["Archive"])) == [] and worklist.moved_on(None, worked, ["Daily Deals"]) is None
    assert state(worklist.moved_on(items("Tech News"), worked, ["Daily Deals"])) == ["Tech News"]


def test_a_saved_password_can_be_filled_whatever_starts_the_loop():
    for first in ("server.runner", "runtime", "vault", "actions"):
        out = subprocess.run([sys.executable, "-c", f"import {first}, actions; print('fill_secret' in actions._RUN)"], cwd=ROOT, capture_output=True, text=True)
        assert out.stdout.strip() == "True", (first, out.stderr[-500:])


LOGIN = "<form method=post action=/in><input name=user aria-label=User><input type=password name=pw aria-label=Password><button>Log in</button></form>"


def test_a_login_is_not_sent_with_an_empty_password(rig, monkeypatch):  # noqa: F811
    monkeypatch.setenv("VAULT_shop_pw", "s3cret-word")
    monkeypatch.setenv("VAULT_shop_pw_DOMAINS", "form.test")
    ran = rig(LOGIN, [act("type", id="User", text="tom"), click("Log in"), act("fill_secret", id="Password", secret_name="shop_pw"), click("Log in")],
              task="Log in as tom", answer=True)
    refused = [rec["reason"] for rec in ran.episode.state.failures]
    assert len(refused) == 1 and refused[0].startswith("password_empty: 'Password' (id 2)")
    posts = [body for method, path, body in ran.sent if method == "POST"]
    assert posts == ["user=tom&pw=s3cret-word"] and len(ran.cards) == 1


def test_the_message_of_an_earlier_step_is_the_answer():
    state = SimpleNamespace(task="Log in, tell me the message it shows, and then log out again.", failures=[], notes=[
        {"note": "After you pressed 'Login', the page said: You logged into a secure area!"},
        {"note": "After you pressed 'Logout', the page said: You logged out of the secure area!"}])
    assert "You logged into" in done_gate.later_message(state, "You logged out of the secure area!")
    assert not done_gate.later_message(state, "You logged into a secure area! Then: You logged out of the secure area!")
    assert not done_gate.later_message(SimpleNamespace(**{**vars(state), "task": "Log out and tell me the message"}), "You logged out of the secure area!")


def test_a_site_that_refuses_automated_visits_is_handed_over(rig):  # noqa: F811
    refused = "<h1>Error</h1><p>We suspect this request is automated: please respect our robot policy.</p><a href=/x>Status</a>"
    assert rig(refused).episode.state.handoffs["denied|form.test/"]["asks"] >= 1
    assert not rig("<p>How to deal with Error 429 in your own API</p><a href=/x>Read</a>").episode.state.handoffs


def test_next_is_not_pressed_on_a_list_that_is_still_filling(rig):  # noqa: F811
    html = "<div id=q></div><a href=/page/2>Next →</a><script>setTimeout(() => q.innerText = 'Albert Einstein: '.repeat(40), 2500)</script>"
    ran = rig(html, [click("Next"), act("done", answer="Albert Einstein")], task="Who said the first quote on this page?")
    assert [rec["type"] for rec in ran.episode.state.completed] == ["wait", "done"] and "Einstein" in ran.views[1].text
    full = rig("<p>" + "A row of words. " * 40 + "</p><a href=/page/2>Next →</a>", [click("Next")], task="Read the second page")
    assert full.episode.state.completed[0]["type"] == "click_element"
