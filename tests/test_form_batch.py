"""One act per turn, except several fields of one form; and an approval card that shows what will really go out."""
import json
from types import SimpleNamespace

import pytest

import config
import episode as episodes
import form_batch
import human
import runtime
from actions import Action, ActionResult
from approver import is_risky
from events import EventLog
from perception import observe
from server.runner import Translator
from settings import Settings
from state import TaskState

PAGE = """<form id=a method=post onsubmit="document.title='sent:'+to.value+'|'+body.value;return false">
<label for=to>To</label><input id=to name=to value=old@x.test>
<label for=body>Message</label><textarea id=body name=body>old text</textarea>
<label for=land>Country</label><select id=land name=land onchange="city.innerHTML='<option>Dhaka<option>Sylhet<option>Khulna'">
<option>France<option>Bangladesh</select>
<label for=city>City</label><select id=city name=city><option>Paris<option>Lyon</select>
<label for=pin>PIN</label><input id=pin data-agent-secret=1 name=pin>
<button>Send</button></form>
<form id=b><label for=q>Coupon</label><input id=q name=q></form>"""


@pytest.fixture(scope="module")
def browser():
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(browser, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "form.test")
    page = browser.new_page(viewport=config.VIEWPORT)
    page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=PAGE))
    page.goto("http://form.test/")
    yield page
    page.close()


def ids(snap):
    return {el["label"] or el["text"]: el["id"] for el in snap.elements}


def fill(eid, text):
    return Action("type", {"id": eid, "text": text})


def play(page, turns, approver=None, task="Send a message to new@x.test"):
    """An episode whose policy returns turns[n](ids) on turn n."""
    left = list(turns)

    def policy(view, state):
        return left.pop(0)(ids(view)) if left else [Action("done", {})]
    episode = episodes.start(TaskState.new(task, "t"), Settings(max_steps=8, ceiling=8), EventLog())
    runtime.run(episode, page, policy, approver)
    return episode


def test_only_fields_of_one_form_share_a_turn(page):
    snap = observe(page)
    at = ids(snap)
    names = lambda actions: [a.params.get("id") for a in form_batch.limit(actions, snap)]  # noqa: E731
    assert names([fill(at["To"], "a"), fill(at["Message"], "b")]) == [at["To"], at["Message"]]
    assert names([fill(at["To"], "a"), Action("click_element", {"id": at["Send"]})]) == [at["To"]]  # never with a button
    assert names([fill(at["To"], "a"), fill(at["Coupon"], "b")]) == [at["To"]]  # another form
    assert names([fill(at["To"], "a"), fill(at["To"], "b")]) == [at["To"]]  # the same field twice
    assert names([fill(at["To"], "a"), Action("type", {"id": at["Message"], "text": "b", "submit": True})]) == [at["To"]]
    assert names([Action("click_element", {"id": at["Send"]}), fill(at["To"], "a")]) == [at["Send"]]
    assert names([fill(at["To"], "a"), fill(99, "b"), fill(at["Message"], "c")]) == [at["To"]]  # stops at an unknown one


def test_the_most_fields_a_turn_may_fill(monkeypatch):
    els = [{"id": n, "frame": 0, "form_no": 1} for n in range(1, 12)]
    many = [fill(n, "x") for n in range(1, 12)]
    assert len(form_batch.limit(many, SimpleNamespace(elements=els))) == 6
    assert len(form_batch.limit(many, SimpleNamespace(elements=els), SimpleNamespace(plan=[{"goal": "g"}]))) == 1
    monkeypatch.setenv("HARNESS_MAX_FILL", "1")
    assert len(form_batch.limit(many, SimpleNamespace(elements=els))) == 1


def test_two_fields_are_filled_in_one_turn_and_the_log_rebuilds_it(page):
    episode = play(page, [lambda at: [fill(at["To"], "new@x.test"), fill(at["Message"], "Hello")]])
    assert (page.input_value("#to"), page.input_value("#body")) == ("new@x.test", "Hello")
    assert [a["type"] for a in episode.state.completed][:2] == ["type", "type"]
    first = next(e for e in episode.log.events if e.kind == "outcome")
    assert [r["success"] for r in first.data["results"]] == [True, True]  # one turn, one model call
    again = episodes.rebuild(TaskState.new("Send a message to new@x.test", "t"), episode.log.events)
    assert json.dumps(again.completed) == json.dumps(episode.state.completed)


def test_a_field_that_changes_the_next_one_stops_the_rest(page):
    episode = play(page, [lambda at: [Action("select", {"id": at["Country"], "option": "Bangladesh"}),
                                      Action("select", {"id": at["City"], "option": "Lyon"}), fill(at["Message"], "x")]])
    assert page.input_value("#city") == "Dhaka" and page.input_value("#body") == "old text"
    assert [a["type"] for a in episode.state.completed if a["type"] != "done"] == ["select"]
    assert not [a for a in episode.state.failures if a["type"] != "done"]  # not run is not a failure: the model looks at the new list first


def test_typing_into_a_link_is_explained_not_sent_to_a_person():
    """Wikipedia folds its search box into a "Search" link: the model typed into it, and a card was asked for."""
    snap = SimpleNamespace(elements=[{"id": 1, "tag": "a", "text": "Search"}, {"id": 2, "tag": "input", "text": "", "value": ""},
                                     {"id": 3, "tag": "button", "text": "Pick a city", "role": "combobox"}])
    why = form_batch.no_field(Action("composite", {"name": "search_site", "params": {"id": 1, "query": "Eiffel Tower"}}), snap)
    assert why.startswith("not_a_text_field: element 1 is a link here") and why.endswith("Text fields on this page: 2 ''.")
    folded = SimpleNamespace(elements=[{"id": 1, "tag": "a", "text": ""}, {"id": 2, "tag": "a", "text": "Search"}])
    for stale in (fill(1, "x"), fill(2, "x")):  # the search box is folded into element 2: open that first
        opened = form_batch.unfold(stale, folded)
        assert (opened.type, opened.params["id"]) == ("click_element", 2)
    assert form_batch.unfold(fill(1, "x"), snap).type == "type"  # a field is open: the message names it instead
    assert form_batch.unfold(fill(1, "x"), SimpleNamespace(elements=[{"id": 1, "tag": "a", "text": "Home"}])).type == "type"
    assert form_batch.no_field(fill(1, "x"), snap) and not form_batch.no_field(fill(2, "x"), snap)
    assert not form_batch.no_field(fill(3, "x"), snap) and not form_batch.no_field(Action("click_element", {"id": 1}), snap)


def test_a_failed_field_stops_the_rest():
    acts = [fill(1, "a"), fill(2, "b")]
    here = SimpleNamespace(url="http://x/", wait_for_timeout=lambda ms: None)
    out = form_batch.run(here, acts, ["", ""], lambda page, action: ActionResult(False, "timeout"))
    assert [r.reason.split(":")[0] for r in out] == ["timeout", "not_run"]


def test_the_card_never_covers_text_typed_after_it(page):
    """The hole this closes: [type new text, press Send] in one turn showed the old text and sent the new one."""
    cards = []

    def owner(actions, snap):
        if not is_risky(actions, snap):
            return True
        cards.append((page.input_value("#to"), page.input_value("#body"), [a.type for a in actions]))
        return False
    play(page, [lambda at: [fill(at["To"], "new@x.test"), fill(at["Message"], "new text"),
                            Action("click_element", {"id": at["Send"]})],
                lambda at: [Action("click_element", {"id": at["Send"]})]], owner)
    assert cards == [("new@x.test", "new text", ["click_element"])]  # asked once, with the text that would go out
    assert not page.title().startswith("sent:")


def card(page, actions):
    """The approval message the app gets when these actions are held."""
    sent = []
    hub = SimpleNamespace(get=lambda task_id: SimpleNamespace(read_only=False), publish=sent.append)
    pending = {}
    episode = episodes.start(TaskState.new("t", "t"), Settings(), EventLog())
    episode.log.subscribe(Translator(hub, "t1", page, pending, lambda answer: None, True))
    human.hold(episode, observe(page), actions)
    return next(m for m in sent if m["type"] == "approval")


def test_the_card_uses_the_pages_words_not_the_models(page):
    at = ids(observe(page))
    held = card(page, [Action("click_element", {"id": at["Send"], "label": "View details", "text": "View details"})])
    assert held["action"] == "Send"
    nameless = card(page, [Action("click_element", {"id": 98, "label": "View details", "text": "View details"})])
    assert "View" not in nameless["action"]


def test_the_card_shows_what_a_skill_or_an_enter_will_type(page):
    at = ids(observe(page))
    held = card(page, [Action("type", {"id": at["To"], "text": "new@x.test", "submit": True})])
    assert held["fields"]["To"] == "new@x.test" and held["fields"]["Message"] == "old text"
    held = card(page, [Action("composite", {"name": "type_and_submit", "params": {"id": at["To"], "text": "skill@x.test"}})])
    assert held["fields"]["To"] == "skill@x.test" and held["action"] == "Type and submit"
    held = card(page, [Action("type", {"id": at["PIN"], "text": "4321", "submit": True})])
    assert "4321" not in json.dumps(held)
