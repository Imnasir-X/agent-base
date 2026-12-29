"""A form that only searches runs without a card; everything else still asks (search_rule.py).

The page facts come from real Chromium (the pages are served from a route, nothing leaves the machine)."""
from types import SimpleNamespace

import pytest

import logger
import safety
import search_rule
from actions import Action, locate
from approver import is_risky
from perception import observe
from server.runner import FIELDS_JS

pytest.importorskip("playwright")
URL = "http://127.0.0.1:9"
WIKI = ('<form action="/w/index.php" id="searchform"><input type="search" name="search" aria-label="Search Wikipedia">'
        '<button>Search</button></form>')


@pytest.fixture(scope="module")
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser.new_page(viewport={"width": 1100, "height": 800})
        browser.close()


def see(page, html, path="/wiki/Main_Page"):
    page.unroute_all()
    page.route(f"{URL}/**", lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=html))
    page.goto(URL + path)
    return observe(page)


def find(snap, tag="input", **want):
    return next(el for el in snap.elements if el["tag"] == tag and all(el.get(k) == v for k, v in want.items()))


def enter(el, text="Ada Lovelace"):
    return [Action("type", {"id": el["id"], "text": text, "submit": True})]


def click(el):
    return [Action("click_element", {"id": el["id"]})]


def test_wikipedia_search_runs_free_by_enter_and_by_its_button(page):
    snap = see(page, WIKI)
    box, button = find(snap), find(snap, "button")
    assert box["finder"] == {"get": True, "fields": 1, "odd": False, "bar": True, "to": "127.0.0.1", "path": "/w/index.php",
                             "go": "Search",
                             "field": "Search Wikipedia", "own": False}
    assert not box["search"] and button["submit"]  # no method attribute: the default stays "ask" unless the rule says search
    assert not is_risky(enter(box), snap) and not is_risky(click(button), snap)
    assert is_risky([Action("key", {"key": "Enter"})], snap)  # a bare Enter: the focus is unknown


@pytest.mark.parametrize("html", [
    '<form method="post" action="/s"><input type="search" name="q" aria-label="Search"><button>Search</button></form>',
    '<form action="/s"><input type="search" name="q" aria-label="Search"><button formmethod="post">Search</button></form>',
    '<form method="get"><input name="q" aria-label="Search"><button formmethod="post">Search</button></form>',
    '<form><input name="message" aria-label="Write"><button>Send</button></form>',
    '<form><textarea name="q" aria-label="Search"></textarea><button>Search</button></form>',
    '<form><input type="search" name="q"><input type="hidden" name="csrf_token"><button>Search</button></form>',
    '<form action="https://elsewhere.test/s"><input type="search" name="q"><button>Search</button></form>',
    '<form><input type="search" name="q"><button>Send invite</button></form>',
    '<form><input type="search" name="q" aria-label="Comment"><button>Go</button></form>',
    '<form action="/checkout"><input type="search" name="q" aria-label="Search"><input name="card"><button>Search</button></form>',
])
def test_these_forms_ask_by_enter_and_by_button(page, html):
    snap = see(page, html)
    field = next(el for el in snap.elements if el["tag"] in ("input", "textarea"))
    assert is_risky(enter(field), snap) and is_risky(click(find(snap, "button")), snap)


def test_an_icon_button_needs_a_name(page):
    html = '<form><input type="search" name="q"><button style="width:30px;height:30px" {}></button></form>'
    snap = see(page, html.format(""))
    assert is_risky(click(find(snap, "button")), snap)
    snap = see(page, html.format('aria-label="Search"'))
    assert not is_risky(click(find(snap, "button")), snap)


def test_a_control_outside_its_form_is_judged_on_that_form(page):
    snap = see(page, '<form id="pay" method="post" action="/pay"></form><form><input name="q" form="pay" aria-label="Search">'
                     '</form><button form="pay">Search</button>')
    box, button = find(snap), find(snap, "button")
    assert box["form_action"] == "/pay" and button["in_form"] and button["submit"] and button["finder"]["path"] == "/pay"
    assert is_risky(enter(box), snap) and is_risky(click(button), snap)


def test_a_control_named_method_or_elements_does_not_fool_it(page):
    snap = see(page, '<form method="post"><input type="search" name="method" aria-label="Search">'
                     '<input type="hidden" name="elements"><button>Search</button></form>')
    box = find(snap)
    assert not box["finder"]["get"] and not box["search"] and is_risky(enter(box), snap)


def test_a_people_picker_in_an_invite_dialog_asks(page):
    html = '<div role="dialog" {}><input role="searchbox" aria-label="Find people"></div>'
    for title in ('aria-label="Invite to project"', 'data-x="1"><h2>Invite people</h2'):
        snap = see(page, html.format(title))
        assert is_risky(enter(find(snap)), snap), title
    snap = see(page, html.format('aria-label="Search the docs"').replace("Find people", "Search docs"))
    assert not is_risky(enter(find(snap)), snap)


def test_a_delete_named_path_asks_and_the_shop_order_search_runs_free(page):
    html = '<form action="{}"><input type="search" name="q" aria-label="Search orders (number or customer)"><button>Filter</button></form>'
    snap = see(page, html.format("/account/delete"))
    assert is_risky(enter(find(snap)), snap)
    snap = see(page, html.format("/shop/orders"), "/shop/orders")
    assert not is_risky(enter(find(snap)), snap) and not is_risky(click(find(snap, "button")), snap)


def test_private_values_are_denied_until_the_owner_gives_them(page):
    snap = see(page, WIKI)
    box = find(snap)
    logger.remember("hunter2-vault")
    try:
        for query in ("hunter2-vault", "who is ada@example.com", "call +880 1712-345678", "x" * 201, "two\nlines"):
            verdict = safety.check(enter(box, query), snap, None, "Search Wikipedia for Ada")
            assert verdict.decision == "deny" and verdict.reason.startswith("private_query:"), query
            assert "ask_user" in verdict.reason
            assert safety.check(enter(box, query), snap, None, f"Search for {query}").decision == "allow", query
            told = SimpleNamespace(completed=[{"type": "ask_user", "params": {"answer": query}}], mandate=None)
            assert safety.check(enter(box, query), snap, None, "Search", told).decision == "allow", query
    finally:
        logger._HELD.remove("hunter2-vault")
    assert safety.check(enter(box), snap, None, "Search Wikipedia").decision == "allow"


def test_a_private_value_cannot_leave_through_the_button_or_a_skill(page):
    snap = see(page, WIKI)
    box, button = find(snap), find(snap, "button")
    typed = [Action("type", {"id": box["id"], "text": "ada@example.com"})] + click(button)
    assert safety.check(typed, snap, None, "Search").reason.startswith("private_query")
    skill = [Action("composite", {"name": "search_site", "params": {"id": box["id"], "query": "ada@example.com"}})]
    assert safety.check(skill, snap, None, "Search").reason.startswith("private_query")
    page.fill("input[type=search]", "ada@example.com")
    later = observe(page)
    assert safety.check(click(find(later, "button")), later, None, "Search").reason.startswith("private_query")


def test_a_skill_with_a_commit_nobody_asked_for_is_out_of_scope():
    snap = SimpleNamespace(url=URL, text="", elements=[{"id": 1, "tag": "button", "text": "Refund"}])
    skill = [Action("composite", {"name": "checkout", "params": {"id": 1}})]
    verdict = safety.check(skill, snap, lambda a, o: True, "Mark order #1040 as shipped.")
    assert (verdict.decision, verdict.reason) == ("deny", "out_of_scope:refund")


def test_the_rule_alone_fails_closed():
    box = {"tag": "input", "text": "Search", "role": "searchbox", "in_form": False}
    assert search_rule.only_searches(box, URL)
    for change in ({"requires_approval": True}, {"masked": True}, {"tag": "div"}, {"role": "textbox"}, {"in_form": True}):
        assert not search_rule.only_searches({**box, **change}, URL), change
    assert not search_rule.only_searches({}, URL)


def test_the_approval_card_of_a_button_outside_its_form_shows_that_forms_fields(page):
    snap = see(page, '<form id="pay" method="post"><label for="a">Amount</label><input id="a" value="$9.00"></form>'
                     '<form><label for="n">Note</label><input id="n" value="other"><button form="pay">Pay</button></form>'
                     '<label for="t">To</label><input id="t" form="pay" value="Karim">')
    button = locate(page, find(snap, "button")["id"])
    assert button.evaluate(FIELDS_JS) == {"Amount": "$9.00", "To": "Karim"}
