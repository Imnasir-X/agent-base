"""wait and hover (page_actions.py), and the done that comes while the page still loads."""
import secrets
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from action_schema import InvalidAction, validate
from actions import Action, ActionResult, execute_turn
from approver import is_risky
from grounding import ground, snap
from local_site import Site
from page_actions import busy
from perception import observe
from policy_prompt import turn
from state import TaskState
from verifier import check_turn

pytest.importorskip("playwright")
WORD = "w" + secrets.token_hex(4)
GIF = "data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACwAAAAAAQABAAACAkQBADs="
LATER = "<script>setTimeout(() => {{ document.getElementById('loading').remove(); document.body.append('{word}') }}, {ms})</script>"


@pytest.fixture(scope="module")
def world():
    from playwright.sync_api import sync_playwright
    site = Site()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield site, browser.new_page(viewport={"width": 900, "height": 700})
        browser.close()
    site.stop()


def _open(world, body: str):
    site, page = world
    site.pages = {"/": body, "/other.css": "p:hover span { display: inline }"}
    page.mouse.move(899, 699)
    page.goto(site.url("/"))
    return page


def _run(page, raw) -> tuple[ActionResult, float]:
    started = time.monotonic()
    result = execute_turn(page, [validate(raw)])[0]
    return result, time.monotonic() - started


@pytest.mark.parametrize("given, millis", [({"seconds": 5}, 5000), ({"seconds": "5"}, 5000), ({"duration": 99}, 10000),
                                           ({"milliseconds": 5}, 5000), ({"milliseconds": 30}, 10000),
                                           ({"milliseconds": 200}, 200), ({}, None), ({"milliseconds": 0}, None)])
def test_every_way_of_saying_how_long(given, millis):
    assert validate({"type": "wait", "params": given}).params.get("milliseconds") == millis


def test_too_long_in_milliseconds_stays_invalid():
    with pytest.raises(InvalidAction):
        validate({"type": "wait", "params": {"milliseconds": 10001}})


@pytest.mark.parametrize("params", [{}, {"milliseconds": 0}])
def test_a_wait_is_never_zero(world, params):
    result, took = _run(_open(world, "<p>still</p>"), {"type": "wait", "params": params})
    assert result.success and result.reason == "" and took >= 1.0


def test_a_wait_ends_when_loading_ends(world):
    page = _open(world, "<div id='loading'>x</div>" + LATER.format(word=WORD, ms=700))
    result, took = _run(page, {"type": "wait", "seconds": 9})
    assert result.success and result.reason == "" and took < 4 and WORD in page.inner_text("body")


def test_a_wait_that_ends_while_loading_says_so(world):
    result, _ = _run(_open(world, "<p><span>Loading...</span></p>"), {"type": "wait", "seconds": "1"})
    assert result.success and result.reason == "still_loading"


@pytest.mark.parametrize("body, loading", [("<i id='loading'>.</i>", True), ("<b>Loading…</b>", True),
                                           ("<b> loading .. </b>", True), ("<h2>Loading docks</h2>", False),
                                           ("<b style='display:none'>Loading...</b>", False), ("<button>Loading</button>", False)])
def test_what_counts_as_loading(world, body, loading):
    assert busy(_open(world, body)) is loading


def test_done_while_loading_is_pushed_back_twice_at_most(world):
    page = _open(world, "<div id='loading'>x</div>" + LATER.format(word=WORD, ms=1200))
    state = TaskState.new("What is the word?", "t")
    done = Action("done", {"answer": "The page is still loading, so the word has not appeared yet."})
    for _ in range(2):
        out = check_turn(page, [done], [ActionResult(True)], None, state)[0][0]
        assert not out.success and out.reason.startswith("done_check:loading ")
        assert WORD in page.inner_text("body")  # it waited for the page
        state = replace(state, failures=[*state.failures, {"type": "done", "reason": out.reason}])
    assert check_turn(page, [done], [ActionResult(True)], None, state)[0][0].success


def test_a_spinner_alone_never_holds_back_a_done(world):
    page = _open(world, "<div class='spinner'>x</div>")
    done = Action("done", {"answer": f"The word is {WORD}."})
    assert check_turn(page, [done], [ActionResult(True)], None, TaskState.new("What is the word?", "t"))[0][0].success


PICTURE = f"""<link rel="stylesheet" href="CSS">
<style>.cap {{ display: none }} img:hover + .cap {{ display: block }}</style>
<div><img src="{GIF}" width="120" height="90" alt="A lighthouse"><div class="cap">{WORD}</div></div>"""


def test_hover_on_a_bare_picture_shows_its_text_in_the_next_snapshot(world):
    site, _ = world
    page = _open(world, PICTURE.replace("CSS", site.url("/other.css", "localhost")))  # a cross-origin sheet cannot be read
    before = observe(page)
    picture = next(el for el in before.elements if el.get("hover_only"))
    assert picture["text"] == "A lighthouse" and picture["hover"] and WORD not in before.text
    assert '"hover": true' in turn(before, TaskState.new("Read the caption", "t"))
    result, _ = _run(page, {"type": "hover", "id": picture["id"]})
    assert result.success, result.reason
    assert WORD in observe(page).text


def test_hover_by_point(world):
    page = _open(world, PICTURE.replace("CSS", "/none.css"))
    box = page.locator("img").bounding_box()
    result, _ = _run(page, {"type": "hover", "x": box["x"] + 5, "y": box["y"] + 5})
    assert result.success and WORD in observe(page).text


def test_a_menu_marks_its_listed_link_and_adds_no_id(world):
    menu = f"<ul><li class='m'><a href='#a'>Products</a><ul class='sub'><li><a href='#b'>{WORD}</a></li></ul></li></ul>"
    plain = observe(_open(world, "<style>.sub { display: none }</style>" + menu)).elements
    page = _open(world, "<style>.sub { display: none } li.m:hover > .sub { display: block }</style>" + menu)
    found = observe(page).elements
    assert len(found) == len(plain) == 1 and found[0]["hover"] and not found[0].get("hover_only")
    assert _run(page, {"type": "hover", "id": found[0]["id"]})[0].success
    assert WORD in [el["text"] for el in observe(page).elements]


def test_hover_that_shows_nothing_says_so(world):
    page = _open(world, "<a href='#'>Plain</a>")
    result, _ = _run(page, {"type": "hover", "id": observe(page).elements[0]["id"]})
    assert not result.success and result.reason == "nothing_appeared"


def _snapshot(*elements):
    return type("O", (), {"elements": list(elements), "url": "http://127.0.0.1/"})()


def test_hover_is_never_risky_but_a_click_on_a_hover_only_element_is():
    delete = {"id": 1, "tag": "button", "text": "Delete", "submit": True, "x": 0, "y": 0, "w": 50, "h": 20}
    picture = {"id": 2, "tag": "img", "text": "picture", "hover": True, "hover_only": True, "x": 100, "y": 0, "w": 50, "h": 50}
    seen = _snapshot(delete, picture)
    assert not is_risky([Action("hover", {"id": 1})], seen) and not is_risky([Action("hover", {"x": 900, "y": 900})], seen)
    assert is_risky([Action("hover", {"id": 1}), Action("click_element", {"id": 1})], seen)
    assert is_risky([Action("click_element", {"id": 2})], seen)
    assert snap(110, 10, seen.elements) is None
    assert ground(Action("click_xy", {"x": 110, "y": 10}), seen.elements).type == "click_xy"
    assert ground(Action("hover", {"x": 10, "y": 5}), seen.elements) == Action("hover", {"x": 10, "y": 5})
    assert ground(Action("hover", {"id": 9}), seen.elements).params["grounded_by"] == "dom_missing"


def test_hover_needs_a_target():
    with pytest.raises(InvalidAction):
        validate({"type": "hover", "x": 3})
