"""Approver rules for what real sites need: a search box may run its search; custom widgets inside a posting form ask."""
from types import SimpleNamespace

from actions import Action
from approver import is_risky


def snap(*elements):
    return SimpleNamespace(url="http://127.0.0.1/", elements=[{"id": i + 1, **el} for i, el in enumerate(elements)])


def typed(submit=True):
    return [Action("type", {"id": 1, "text": "react developer", "submit": submit})]


def test_enter_in_a_search_box_is_free():
    assert not is_risky(typed(), snap({"tag": "input", "text": "Search jobs", "search": True, "in_form": True}))
    assert not is_risky(typed(), snap({"tag": "input", "text": "Search", "role": "searchbox", "in_form": False}))


def test_enter_elsewhere_still_asks():
    assert is_risky(typed(), snap({"tag": "input", "text": "Comment", "in_form": True}))  # a posting form
    assert is_risky(typed(), snap({"tag": "input", "text": "Search", "role": "searchbox", "in_form": True}))  # a searchbox in a POST form
    assert is_risky(typed(), snap({"tag": "input", "text": "Search", "search": True, "requires_approval": True}))
    assert is_risky(typed(), snap({"tag": "input", "text": "Find", "search": True, "form_action": "/orders/delete"}))
    assert is_risky(typed(), snap({"tag": "input", "text": "Password", "search": True, "masked": True}))
    assert is_risky(typed(), snap())  # target unknown
    assert is_risky([Action("key", {"key": "Enter"})], snap({"tag": "input", "search": True}))  # focus unknown
    assert not is_risky(typed(submit=False), snap({"tag": "input", "text": "Comment", "in_form": True}))


def test_custom_widgets_in_a_posting_form_ask():
    click = [Action("click_element", {"id": 1})]
    assert is_risky(click, snap({"tag": "div", "role": "button", "text": "Confirm", "in_form": True}))
    assert is_risky(click, snap({"tag": "span", "text": "Move to trash", "in_form": True}))
    assert not is_risky(click, snap({"tag": "div", "role": "button", "text": "Filter: Remote", "in_form": True, "search": True}))
    assert not is_risky(click, snap({"tag": "div", "role": "tab", "text": "Details", "in_form": False}))
    assert not is_risky(click, snap({"tag": "a", "text": "Next page", "in_form": True}))
