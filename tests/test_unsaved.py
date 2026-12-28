"""The three causes of the hard-task failures, on the real Shop app in Chromium (no model):

  a price typed and never saved, then reported done;
  the agent's own typing read back as the page's value, so 10% was applied twice;
  a status filter chosen and never applied, then an empty list made from page 1 of 5.
"""
from dataclasses import replace
from types import SimpleNamespace

import pytest

import done_gate
import model_gemini
import worklist
from actions import ActionResult
from apps.mail import Mail
from apps.shop import Shop
from apps.web import AppServer
from perception import observe
from state import TaskState
from verifier import check_turn

pytest.importorskip("playwright")


@pytest.fixture(scope="module")
def tab():
    from playwright.sync_api import sync_playwright
    server = AppServer([Shop(), Mail()]).start()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 800})
        yield server, page
        browser.close()
    server.stop()


def _state(task="Raise the price of every product in the Tea category by 10%.", batch=True):
    return replace(TaskState.new(task, "t"), batch=batch)


def _field(snap, label):
    return next(el for el in snap.elements if el.get("label", "").lower().startswith(label))


def test_a_typed_price_shows_its_saved_value_and_done_waits_for_save(tab):
    server, page = tab
    server.reset()
    page.goto(server.url("/shop/products/1"))
    assert done_gate.unsaved(page, _state()) is None and "saved" not in _field(observe(page), "price")
    page.get_by_label("Price").fill("9.35")
    price = _field(observe(page), "price")
    assert (price["value"], price["saved"]) == ("9.35", "8.50")
    prompt = model_gemini._prompt(observe(page), _state())
    assert '"value": "9.35", "saved": "8.50"' in prompt and "start any calculation from saved" in prompt

    done = SimpleNamespace(type="done", params={"answer": "Raised Darjeeling Tea to 9.35"})
    out, _ = check_turn(page, [done], [ActionResult(True)], None, _state())
    assert not out[0].success and out[0].reason.startswith("done_check:unsaved ") and "'Price'" in out[0].reason
    assert "press 'Save product'" in out[0].reason
    pushed = replace(_state("Raise the price of Darjeeling Tea by 10%.", batch=False),
                     failures=[{"type": "done", "reason": out[0].reason}])
    assert check_turn(page, [done], [ActionResult(True)], None, pushed)[0][0].success  # said again: accepted
    refused = replace(_state(), last_failure={"reason": "not_approved"})
    assert done_gate.unsaved(page, refused) is None  # the person said no to the save: leaving it is right

    page.get_by_role("button", name="Save product").click()
    page.wait_for_load_state()
    assert done_gate.unsaved(page, _state()) is None


def test_a_filter_chosen_but_not_applied_is_pushed_back_before_the_list(tab):
    server, page = tab
    server.reset()
    page.goto(server.url("/shop/orders"))
    page.get_by_label("Status").select_option(label="Pending")
    status = _field(observe(page), "status")
    assert (status["chosen"], status["saved"]) == ("Pending", "All statuses")
    listing = SimpleNamespace(type="worklist", params={"items": []})
    state = _state("Mark every pending order placed before 1 November 2026 as overdue.")
    out, _ = check_turn(page, [listing], [ActionResult(True)], None, state)
    assert not out[0].success and "'Status'" in out[0].reason and "press 'Filter'" in out[0].reason
    again = SimpleNamespace(type="select", params={"id": status["id"], "option": "Pending"})
    out, _ = check_turn(page, [again], [ActionResult(False, "no_screen_change")], None, state)
    assert out[0].reason.startswith("already_set:") and "Press 'Filter' now" in out[0].reason


def test_a_list_with_more_pages_opens_the_next_page_until_the_last(tab):
    server, page = tab
    server.reset()
    page.goto(server.url("/shop/orders"))  # 48 orders, 5 pages
    state = _state("Mark every pending order placed before 1 November 2026 as overdue.")
    listing = SimpleNamespace(type="worklist", params={"items": []})
    out, _ = check_turn(page, [listing], [ActionResult(True)], None, state)
    assert out[0].success and out[0].reason == worklist.MORE and "page=2" in page.url
    page.goto(server.url("/shop/orders?page=5"))
    assert check_turn(page, [listing], [ActionResult(True)], None, state)[0][0].reason == ""  # the last page: final
    assert not worklist.more_pages(page, _state(batch=False))  # only a batch task gathers pages


def test_a_search_box_left_typed_does_not_block_a_question(tab):
    server, page = tab
    server.reset()
    page.goto(server.url("/shop/orders"))
    page.get_by_label("Search orders (number or customer)").fill("Ada")
    page.get_by_role("button", name="Filter").click()
    page.wait_for_load_state()
    assert done_gate.unsaved(page, _state("How many orders has Ada placed?", batch=False)) is None  # applied: the page loaded with it

