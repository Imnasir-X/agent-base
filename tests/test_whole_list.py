"""A question about a whole list runs page by page. Pure rules first, then Chromium on the Shop app and on made-up
pages (served by the test, no network). No model."""
import json

import pytest

import config
import episode
import guard
import list_pages
import runtime
import whole_list
import worklist
from actions import Action, ActionResult
from apps.shop import Shop
from apps.web import AppServer
from progress import decide
from settings import Settings
from state import TaskState
from verifier import check_turn

pytest.importorskip("playwright")

CHEAPEST = "Which order is the cheapest one?"


@pytest.mark.parametrize("task, kind", [
    ("Find the cheapest book in the Mystery category and tell me its title and price.", "most"),
    ("In the first table, which person owes the most?", "most"),
    ("How many books does this shop list in total?", "count_all"),
    ("How many quotes on this site are tagged humor in total, over all pages?", "count_all"),
    ("How many orders are pending right now?", "count"),
    ("Count the products in Tea.", "count"),
    ("\u0995\u09a4\u0997\u09c1\u09b2\u09cb \u0985\u09b0\u09cd\u09a1\u09be\u09b0 \u0986\u099b\u09c7", "count"),
    ("List all the orders from Ada Lovelace.", "every"),
    ("Look up the Eiffel Tower and the Burj Khalifa on Wikipedia and tell me the total height of each in metres.", None),
    ("What's the phone number of Karim Rahman?", None),
    ("Who sent the latest email about 'the cheapest hosting'?", None),
    ("What is the newest and most recent order?", None),
    ("Choose a plan with at least 5 seats.", None),
    ("What is the cheapest book on this page?", None),
    ("Delete the cheapest product.", None),
    ("Mark every pending order as overdue.", None),
])
def test_which_tasks_are_about_a_whole_list(task, kind):
    assert whole_list.kind(task) == kind


def test_only_a_total_or_a_sorted_page_answers_for_the_whole_list():
    books = "1000 results - showing 1 to 20. Page 1 of 50"
    assert list_pages.stated("count_all", "There are 1,000 books.", books)
    assert list_pages.stated("count_all", "48", "48 orders, page 1 of 5, newest first.")
    assert not list_pages.stated("count_all", "10", "1-10 of 48 results")
    assert not list_pages.stated("count_all", "20", books) and not list_pages.stated("count_all", "5", "page 1 of 5")
    assert not list_pages.stated("count_all", "10", "Quote. Quote. Next")
    assert list_pages.stated("count", "9", "Pending: 9") and not list_pages.stated("count", "3", "2026-11-03 order #1003")


def test_the_flag_needs_a_policy_that_reads_it(monkeypatch):
    import planner
    monkeypatch.setattr(config, "MODEL", "stub")
    assert "whole_list" not in planner.context(CHEAPEST, "u")
    monkeypatch.setattr(config, "MODEL", "gemini")
    assert planner.context(CHEAPEST, "u")["whole_list"] == "most"


def _listing(task=CHEAPEST, kind="most"):
    start = TaskState.new(task, "gemini")
    run = episode.start(start, mirror=False)
    run.emit("context", hints={"whole_list": kind}, batch=False)
    return start, run


def _done(run, answer, reason, url):
    run.emit("intent", actions=[{"type": "done", "params": {"answer": answer}}], observation={"url": url})
    run.emit("outcome", results=[{"success": True, "reason": reason}])
    return decide(run.state, [Action("done", {})], [ActionResult(True, reason)], None, Settings())


def test_pages_are_answered_one_by_one_then_put_together():
    start, run = _listing()
    assert "do not press Next" in run.state.subgoal and run.state.subgoal.startswith(CHEAPEST)
    decision = _done(run, "#1: $5", whole_list.MORE, "p1")
    assert (decision.kind, decision.reason) == ("continue", "next_page")
    assert "next page of the list is open" in run.state.subgoal and "#1: $5" not in run.state.subgoal
    assert _done(run, "#2: $4", whole_list.LAST, "p2").kind == "continue"
    assert "This is the last page" in run.state.subgoal
    assert _done(run, "#2 at $4", "", "p3").kind == "complete"
    assert [(n["page"], n["note"], n["list"]) for n in run.state.notes] == [("p1", "#1: $5", "list_more"),
                                                                            ("p2", "#2: $4", "list_last")]
    assert episode.rebuild(start, run.log.events) == run.state


def test_another_list_starts_with_empty_notes():
    """Two quotes counted on the front page were added to the count of the humor tag's own list."""
    _, run = _listing()
    site = "https://quotes.test"
    _done(run, "2", whole_list.MORE, site + "/")
    run.emit("intent", actions=[{"type": "click_element", "params": {"id": 56}}], observation={"url": site + "/page/2/"})
    run.emit("outcome", results=[{"success": True, "reason": ""}])
    _done(run, "10", whole_list.MORE, site + "/tag/humor/")
    _done(run, "2 more", whole_list.LAST, site + "/tag/humor/page/2/")
    assert [note["note"] for note in run.state.notes] == ["10", "2 more"]


def test_the_harness_adds_up_the_counts_of_earlier_pages():
    _, run = _listing("How many orders are pending in total?", "count_all")
    _done(run, "10", whole_list.MORE, "p1")
    assert "add up to" not in run.state.subgoal  # said on the last page only
    _done(run, "There are 7 pending orders.", whole_list.LAST, "p2")
    assert "The earlier pages add up to 17." in run.state.subgoal and "17 + this page's count" in run.state.subgoal
    for kind, answer in (("count_all", "7 of 20"), ("count_all", "none"), ("count_all", "1,200"), ("most", "7")):
        _, run = _listing(kind=kind)
        _done(run, answer, whole_list.LAST, "p1")
        assert "add up to" not in run.state.subgoal  # not a plain count: nothing is guessed


def test_pages_of_one_list_are_told_from_another_list():
    same = whole_list.same_list
    assert same("https://q/", "https://q/page/2/") and same("https://q/c/a_3/index.html", "https://q/c/a_3/page-2.html")
    assert same("https://q/orders?page=1", "https://q/orders?page=2")
    assert not same("https://q/page/2/", "https://q/tag/humor/") and not same("https://q/orders", "https://q/products")


def test_the_page_limit_is_said_out_loud():
    _, run = _listing()
    for page in range(1, 9):
        _done(run, "x", whole_list.MORE, f"p{page}")
    _done(run, "x", whole_list.CAPPED, "p9")
    assert "only the first 10 pages" in run.state.subgoal


def test_next_is_refused_once_per_page_before_this_page_is_answered():
    _, run = _listing()
    elements = [{"id": 3, "tag": "a", "text": "Next page"}, {"id": 4, "tag": "a", "text": "2"}, {"id": 5, "tag": "a", "text": "Ada"}]
    click = Action("click_element", {"id": 3})
    run.emit("intent", actions=[], observation={"url": "p1"})
    assert guard.refusal(click, run.state, elements).startswith("page_first:")
    assert guard.refusal(Action("composite", {"name": "open_link", "params": {"id": 4}}), run.state, elements)
    assert guard.refusal(Action("click_element", {"id": 5}), run.state, elements) == ""
    run.emit("intent", actions=[{"type": "click_element", "params": {"id": 3}}], observation={"url": "p1"})
    run.emit("outcome", results=[{"success": False, "reason": whole_list.FIRST}])
    assert guard.refusal(click, run.state, elements) == ""  # said again: the model may be right
    run.emit("intent", actions=[], observation={"url": "p2"})
    assert guard.refusal(click, run.state, elements).startswith("page_first:")
    assert guard.refusal(click, TaskState.new("Open the next page"), elements) == ""


@pytest.fixture(scope="module")
def tab():
    from playwright.sync_api import sync_playwright
    server = AppServer([Shop()]).start()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 800})
        yield server, page
        browser.close()
    server.stop()


def _state(kind="most", task=CHEAPEST):
    return _listing(task, kind)[1].state


def _say(page, state, answer="#1040: $12"):
    done = Action("done", {"answer": answer})
    return check_turn(page, [done], [ActionResult(True)], None, state)[0][0]


def test_shop_orders_open_page_two_and_a_written_total_is_accepted(tab):
    server, page = tab
    server.reset()
    page.goto(server.url("/shop/orders"))
    assert _say(page, _state("count_all"), "There are 48 orders.") == ActionResult(True, "")
    assert "page=" not in page.url
    assert _say(page, _state()).reason == whole_list.MORE and "page=2" in page.url


def test_a_whole_run_reads_every_page_and_rebuilds_from_its_log(tab, monkeypatch):
    server, page = tab
    server.reset()
    monkeypatch.setattr(config, "MODEL", "gemini")
    page.goto(server.url("/shop/orders"))
    pressed = []

    def policy(view, state):
        if not pressed:  # the model reaches for Next before answering
            pressed.append(next(el["id"] for el in view.elements if el["text"] == "Next page"))
            return [Action("click_element", {"id": pressed[0]})]
        return [Action("done", {"answer": f"answer {len(state.notes) + 1}"})]

    start = TaskState.new(CHEAPEST, "gemini")
    run = episode.start(start, Settings(max_steps=3), mirror=False)  # six turns; the harness's page turns cost no step
    out = runtime.run(run, page, policy)
    assert out["status"] == "completed" and out["answer"] == "answer 5" and "page=5" in page.url
    assert [note["list"] for note in run.state.notes] == ["list_more"] * 3 + ["list_last"]
    assert any(rec["reason"].startswith("page_first") for rec in run.state.failures)
    assert episode.rebuild(start, run.log.events) == run.state


def _serve(page, html: dict):
    page.unroute_all()
    page.route("http://lists.test/**", lambda route: route.fulfill(
        content_type="text/html", body=html.get(route.request.url.removeprefix("http://lists.test"), "<p>elsewhere</p>")))
    page.goto("http://lists.test/a")


@pytest.mark.parametrize("body", [
    '<div class="carousel"><button onclick="window.hit=1">Next</button></div>',
    '<a rel="next" href="/install">next article</a>',  # a manual's chapter link is no list
    '<ul><li>Lamp 5</li><li>Desk 9</li></ul>',  # a small set shown whole
    '<a href="http://other.test/list?page=2">Next</a>',
])
def test_what_is_not_a_pager_is_left_alone(tab, body):
    _, page = tab
    _serve(page, {"/a": body})
    assert _say(page, _state()) == ActionResult(True, "") and page.url == "http://lists.test/a"
    assert not page.evaluate("() => window.hit || 0")


@pytest.mark.parametrize("body", [
    '<h1>Step 1 of 3</h1><button type="button" onclick="window.hit=1">Next</button>',
    '<form method="post" action="/b"><div class="pager"><button type="button" onclick="window.hit=1">Next</button></div></form>',
    '<form method="post" action="/b" id="f"></form><div class="pager"><button form="f">Next</button></div>',
    '<div class="pager"><button type="submit" onclick="window.hit=1">Next</button></div>',
    '<a href="#" onclick="window.hit=1">Next</a>',
])
def test_a_wizards_next_button_is_never_pressed(tab, body):
    _, page = tab
    _serve(page, {"/a": body, "/b": "<p>paid</p>"})
    from dataclasses import replace
    batch = replace(TaskState.new("Archive every email.", "gemini"), batch=True)
    assert not worklist.more_pages(page, batch)
    assert _say(page, _state()) == ActionResult(True, "")
    assert page.url.split("#")[0] == "http://lists.test/a" and not page.evaluate("() => window.hit || 0")


def test_a_button_inside_a_pager_is_followed(tab):
    _, page = tab
    button = ("<p id='p'>page one</p><div class='pagination'><button type='button' "
              "onclick=\"p.textContent='page two'; this.remove()\">Next</button></div>")
    _serve(page, {"/a": button})
    assert _say(page, _state()).reason == whole_list.LAST and "page two" in page.inner_text("body")


def test_a_very_long_list_is_pushed_back_once(tab):
    _, page = tab
    _serve(page, {"/a": '<p>Page 1 of 50</p><nav class="pager"><a href="/b?page=2">Next</a></nav>'})
    _, run = _listing()
    first = _say(page, run.state)
    assert not first.success and first.reason.startswith("long_list: this list has about 50 pages")
    run.emit("intent", actions=[{"type": "done", "params": {}}], observation={"url": page.url})
    run.emit("outcome", results=[{"success": False, "reason": first.reason}])
    assert _say(page, run.state) == ActionResult(True, "") and page.url == "http://lists.test/a"
    assert json.dumps(run.state.notes) == "[]"
