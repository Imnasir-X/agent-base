"""Worklist: a task about every/all/each item runs one item at a time. No browser, no model."""
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import done_gate
import guard
import worklist
from action_schema import validate
from actions import Action, ActionResult
from events import Event
from progress import decide
from reducer import reduce
from settings import Settings
from state import TaskState

TASK = "Archive every newsletter email in the inbox."


def _turn(state, *actions, ok=True, url="http://shop/list", reason=None):
    proposed = [{"type": a.type, "params": dict(a.params)} for a in actions]
    state = reduce(state, Event("intent", {"actions": proposed, "observation": {"url": url}}))
    results = [{"success": ok, "reason": reason if reason is not None else "" if ok else "worklist_needs_items"} for _ in actions]
    return reduce(state, Event("outcome", {"results": results}))


def _start(batch=True):
    return reduce(TaskState.new(TASK), Event("context", {"hints": {}, "batch": batch}))


def test_only_a_command_about_every_item_is_a_batch():
    assert worklist.is_batch(TASK)
    assert worklist.is_batch("Raise the price of every product in the Tea category by 10%.")
    assert not worklist.is_batch("Reply to Mei Chen's email 'Wholesale price list' with: Thank you, all clear on my side.")
    assert not worklist.is_batch("Are all orders shipped?")
    assert not worklist.is_batch("Archive the email from Karim.")


def test_the_policy_lists_first_then_does_one_item_at_a_time():
    state = _start()
    assert "worklist" in state.subgoal and "change nothing yet" in state.subgoal
    listed = validate({"type": "worklist", "params": {"items": ["TechWeekly", "Daily Deals", "Book Club", "TechWeekly"]}})
    state = _turn(state, listed)
    assert [e["item"] for e in state.worklist] == ["TechWeekly", "Daily Deals", "Book Club"]  # repeats dropped
    assert state.subgoal.startswith("Item 1 of 3: TechWeekly.")

    done = Action("done", {"answer": "Archived TechWeekly."})
    state = _turn(state, Action("click_element", {"id": 4}))
    state = _turn(state, done)
    assert state.subgoal.startswith("Item 2 of 3: Daily Deals.") and "['TechWeekly']" in state.subgoal
    assert decide(state, [done], [ActionResult(True)], None, Settings()).kind == "continue"  # not the end of the task

    state = _turn(_turn(state, done), done)
    assert not worklist.todo(state) and state.subgoal == "done"
    assert decide(state, [done], [ActionResult(True)], None, Settings()).kind == "complete"


def test_an_empty_list_finishes_at_once_and_a_bad_list_is_refused():
    state = _turn(_start(), Action("worklist", {"items": "all of them"}), ok=False)
    assert state.worklist is None and state.last_failure["reason"] == "worklist_needs_items"
    assert worklist._run(None, {"items": "all of them"}).reason.startswith("worklist_needs_items")
    assert worklist._run(None, {"items": [10, 12, 16]}).reason.endswith("not an element id")  # a real run sent ids
    state = _turn(state, Action("worklist", {"items": []}))
    assert state.worklist == [] and "No item matches" in state.subgoal


def test_without_a_worklist_the_old_path_holds():
    state = _start(batch=False)  # a policy that does not know the worklist action
    assert state.subgoal == TASK and worklist.subgoal(state) is None
    assert done_gate.push_back(state).startswith("done_check:batch")  # its done is still checked once
    listed = _turn(_start(), Action("worklist", {"items": ["A"]}))
    assert not done_gate.push_back(listed).startswith("done_check:batch")  # with a list, the list is the check


class _Page:
    def __init__(self, url):
        self.url, self.opened = url, []

    def goto(self, url):
        self.opened.append(url)
        self.url = url


def test_after_an_item_the_list_page_opens_again():
    state = _turn(_start(), Action("worklist", {"items": ["#1017", "#1012"]}), url="http://shop/orders?status=pending")
    state = _turn(state, Action("done", {}), url="http://shop/orders/1017")
    page = _Page("http://shop/orders/1017")
    worklist.back(page, state, "next_item")
    assert page.opened == ["http://shop/orders?status=pending"]  # a real run lost the filter here and went in circles
    worklist.back(page, state, "goal_not_met")
    assert len(page.opened) == 1  # only after a done that closed an item


def test_going_round_in_circles_is_told_to_the_policy():
    assert guard.looping(["a", "b", "a", "b", "a", "b"]) == "a, b"
    assert guard.looping(["a", "b", "c", "a", "b", "c"]) == "a, b, c"
    assert guard.looping(["a", "b", "a", "c", "a", "b"]) is None and guard.looping(["a"] * 6) is None
    state = _start(batch=False)
    for url in ["p1", "p2"] * 3:
        state = _turn(state, Action("click_element", {"id": 3}), url=url)
    assert state.last_failure["reason"].startswith("You are going round in circles between the same pages (p1, p2)")


def test_the_result_names_every_item():
    assert worklist.summary(["Assam Tea", "Green Tea"], "Raised Green Tea.") == "Done for all 2: Assam Tea, Green Tea."
    assert worklist.summary([], "Sent.") == "Sent." and worklist.summary(["A"], "Raised A.") == "Raised A."


def test_a_second_edit_of_the_field_just_filled_is_refused():
    # a real run typed 6.60, read 6.60 back as the price, typed 7.26, 7.99 ... thirteen times before saving
    state = _turn(_start(batch=False), Action("type", {"id": 7, "text": "6.60"}), url="http://shop/products/1")
    state = reduce(state, Event("intent", {"actions": [], "observation": {"url": "http://shop/products/1"}}))
    assert guard.refusal(Action("type", {"id": 7, "text": "7.26"}), state).startswith("already_typed: the last turn typed '6.60'")
    assert guard.refusal(Action("type", {"id": 8, "text": "x"}), state) == ""  # another field
    assert guard.refusal(Action("click_element", {"id": 9}), state) == ""  # save
    elsewhere = reduce(state, Event("intent", {"actions": [], "observation": {"url": "http://shop/products/2"}}))
    assert guard.refusal(Action("type", {"id": 7, "text": "9.35"}), elsewhere) == ""  # the next product's page
    assert guard.refusal(Action("click_element", {"id": 3, "grounded_by": "dom_missing"}), state) == "no_element_found"


def test_an_item_done_after_only_opening_it_is_pushed_back_once():
    state = _turn(_start(), Action("worklist", {"items": ["#1017", "#1012"]}))
    state = _turn(state, Action("click_element", {"id": 10}))  # opened the order, pressed nothing
    reason = done_gate.push_back(state)
    assert reason.startswith("done_check:item #1017: You only opened this item")
    state = _turn(state, Action("done", {}), ok=False)
    state = reduce(state, Event("outcome", {"results": []}))
    state = replace(state, failures=state.failures + [{"type": "done", "reason": reason}])
    assert done_gate.push_back(state) is None  # a second done is believed
    worked = _turn(_turn(_turn(_start(), Action("worklist", {"items": ["#1017"]})), Action("click_element", {"id": 10})),
                   Action("click_element", {"id": 7}))  # opened it and pressed "Mark as overdue"
    assert done_gate.push_back(worked) is None


def test_without_a_plan_the_subgoal_stays_the_task():
    state = _turn(_start(batch=False), Action("click_element", {"id": 3}))
    assert state.subgoal == TASK  # it used to say "done" here, and the model obeyed


def test_approvals_that_move_money_or_delete_are_heavy():
    import scope
    assert [scope.weight(label) for label in ("Refund", "Pay now", "Place order", "Transfer funds", "পেমেন্ট করুন")] == ["money"] * 5
    assert scope.weight("Delete product") == "delete"
    assert [scope.weight(label) for label in ("Send", "Mark as shipped", "Archive", "Orders")] == [None] * 4


def test_a_list_with_more_pages_is_gathered_page_by_page():
    listing = lambda *names: Action("worklist", {"items": list(names)})  # noqa: E731
    state = _turn(_start(), listing(), url="http://shop/orders?page=1", reason=worklist.MORE)  # nothing on page 1
    assert worklist.collecting(state.worklist) and not worklist.todo(state)
    assert "next one is open now" in state.subgoal and "Found on earlier pages: none" in state.subgoal
    state = _turn(state, listing("#1017", "#1012"), url="http://shop/orders?page=2", reason=worklist.MORE)
    assert "['#1017', '#1012']" in state.subgoal
    state = _turn(state, listing("#1012", "#1004"), url="http://shop/orders?page=3")  # the last page: final
    assert [(e["item"], e["at"]) for e in state.worklist] == [("#1017", "http://shop/orders?page=2"),
                                                              ("#1012", "http://shop/orders?page=2"),
                                                              ("#1004", "http://shop/orders?page=3")]
    assert state.subgoal.startswith("Item 1 of 3: #1017.")
    state = _turn(_start(), listing(), reason=worklist.MORE)
    state = _turn(state, listing())
    assert state.worklist == [] and state.subgoal.startswith("No item matches")  # empty on every page


def test_a_worklist_nothing_asked_for_is_refused():
    listing = Action("worklist", {"items": ["Eiffel Tower"]})
    assert guard.refusal(listing, _start(batch=False)).startswith("no_worklist:")
    assert guard.refusal(listing, _start()) == ""
    assert '{"type": "worklist", "params": {"items": [each item\'s name exactly as shown]}}' in _start().subgoal


def _fail(state, *actions, reason="no_screen_change", url="http://site/a"):
    return _turn(state, *actions, ok=False, url=url, reason=reason)


def test_one_step_tried_three_ways_stops_after_three_turns():
    # a real run pressed a link that opens a new tab nine times: a click, then the open_link skill, then a click ...
    click = Action("click_element", {"id": 2})
    skill = Action("composite", {"name": "open_link", "params": {"id": 2}})
    state = _fail(_start(batch=False), click)
    assert guard.tries(state) == 1 and state.last_failure["reason"] == "no_screen_change"
    state = _fail(state, skill)
    assert state.last_failure["reason"].startswith("no_screen_change. You did this 2 times on this page")
    assert not guard.repeated(state)
    state = _fail(state, click)
    assert guard.tries(state) == 3 and guard.repeated(state)


def test_two_failures_in_one_turn_count_once_and_a_success_starts_again():
    click, other = Action("click_element", {"id": 2}), Action("click_element", {"id": 5})
    state = _fail(_start(batch=False), click, Action("composite", {"name": "open_link", "params": {"id": 2}}))
    assert guard.tries(state) == 1
    state = _turn(_fail(state, click), other)
    assert guard.tries(state) == 0
    assert guard.tries(_fail(state, click)) == 1
    state = _turn(_fail(_start(batch=False), click), Action("scroll", {"direction": "down"}), url="http://site/a")
    assert guard.tries(_fail(state, click)) == 2  # scrolling is no way out
    assert guard.tries(_fail(_fail(_start(batch=False), click), click, url="http://site/b")) == 1  # another page
    refused = _fail(_fail(_start(batch=False), click, reason="not_approved"), click, reason="not_approved")
    assert refused.last_failure["reason"] == "not_approved"


def test_six_failed_turns_in_a_row_on_one_page_stop_whatever_was_tried():
    state = _start(batch=False)
    for number in range(5):
        state = _fail(state, Action("click_element", {"id": number}))
    assert not guard.repeated(state)
    assert guard.repeated(_fail(state, Action("click_element", {"id": 9})))


def test_every_field_typed_together_is_refused_a_second_time():
    fill = lambda field, text, number: Action("type", {"id": field, "text": text, "batch": number})  # noqa: E731
    url = "http://shop/products/new"
    state = _turn(_start(batch=False), Action("type", {"id": 2, "text": "older"}), url=url)
    state = _turn(state, fill(7, "Masala Chai", 1), Action("select", {"id": 8, "option": "Tea", "batch": 2}),
                  fill(9, "3.80", 3), url=url)
    state = reduce(state, Event("intent", {"actions": [], "observation": {"url": url}}))
    for field, typed in ((7, "'Masala Chai'"), (9, "'3.80'")):
        assert typed in guard.refusal(Action("type", {"id": field, "text": "again"}), state)
    assert guard.refusal(Action("type", {"id": 2, "text": "x"}), state) == ""  # typed a turn earlier
    state = _turn(state, fill(4, "a", 1), fill(5, "b", 2), url=url)  # the next batch hides the one before
    state = reduce(state, Event("intent", {"actions": [], "observation": {"url": url}}))
    assert guard.refusal(Action("type", {"id": 4, "text": "x"}), state).startswith("already_typed")
    assert guard.refusal(Action("type", {"id": 9, "text": "x"}), state) == ""


def _priced(*actions, items=("Darjeeling Tea", "Green Tea"), url="http://shop/products/1"):
    state = _turn(_start(), validate({"type": "worklist", "params": {"items": list(items)}}))
    for action in actions:
        state = _turn(state, action, url=url)
    return state


def test_a_saved_number_is_not_raised_a_second_time():
    """The model opened the product again, read its own 9.35 as the old price and saved 10.285."""
    price, save = Action("type", {"id": 7, "text": "9.35"}), Action("click_element", {"id": 9})
    again, url = Action("type", {"id": 7, "text": "10.285"}), "http://shop/products/1"
    state = _priced(price, save, Action("click_element", {"id": 4}))
    state = _turn(state, Action("click_element", {"id": 16}), url="http://shop/products")
    back = replace(state, visited=[*state.visited, url])
    reason = guard.refusal(again, back)
    assert reason.startswith("already_saved") and "9.35" in reason and "Darjeeling Tea" in reason
    assert "finish with done now" in worklist.saved_already(price, back)  # the same value again: nothing is left to do
    assert not worklist.saved_already(Action("type", {"id": 8, "text": "30"}), back)  # another field
    refused = _turn(back, again, ok=False, url=url, reason=reason)
    assert not worklist.saved_already(again, refused)  # once: the page may have turned the first value down


def test_a_number_not_yet_saved_or_of_the_next_item_is_free():
    price, again = Action("type", {"id": 7, "text": "9.35"}), Action("type", {"id": 7, "text": "9.40"})
    assert not worklist.saved_already(again, _priced(price))
    saved = _priced(price, Action("click_element", {"id": 9}), Action("done", {"answer": "ok"}))
    assert not worklist.saved_already(again, saved)
    assert not worklist.saved_already(Action("type", {"id": 7, "text": "new text"}), _priced(price, Action("click_element", {"id": 9})))
