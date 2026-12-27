"""Areas: the owner's rules (read by the model) and trust dial (enforced), with a floor for money and deletes."""
from types import SimpleNamespace

import pytest

import areas
import episode as episodes
from actions import Action
from model_local_vlm import instruction
from state import TaskState

SHOP = {"name": "Shop", "sites": ["127.0.0.1/shop"], "words": ["order"], "dial": "edits", "rules": "Never refund."}
MAIL = {"name": "Mail", "sites": ["127.0.0.1/mail"], "words": [], "dial": "alone", "rules": ""}


def page(*elements, url="http://127.0.0.1:8765/shop/orders/1007"):
    return SimpleNamespace(url=url, elements=[dict({"tag": "button", "context": "", "form_action": ""}, **e) for e in elements])


def click(eid=1):
    return [Action("click_element", {"id": eid})]


def test_a_saved_file_round_trips_and_bad_areas_say_why(tmp_path):
    path = tmp_path / "areas.json"
    saved = areas.save(path, [dict(SHOP, sites=["https://127.0.0.1/shop/"], words=["Order", "order"])])
    assert saved[0]["sites"] == ["127.0.0.1/shop"] and saved[0]["words"] == ["order"]
    assert areas.load(path) == saved
    for bad, why in (([{"name": ""}], "name"), ([dict(SHOP, dial="always")], "dial"), ([SHOP, dict(SHOP)], "same name"),
                     ([dict(SHOP, sites=["not a site!"])], "not one"), ([dict(SHOP, rules="x" * 2000)], "1500")):
        with pytest.raises(ValueError, match=why):
            areas.check(bad)
    path.write_text("{broken")
    assert areas.load(path) == [] and areas.load(tmp_path / "missing.json") == []  # nothing readable: every commit asks


def test_the_page_picks_the_area_and_two_on_one_site_take_the_careful_dial():
    owner = [SHOP, MAIL, dict(SHOP, name="Refunds", words=["refund"], dial="ask")]
    assert areas.dial(owner, "http://127.0.0.1:9999/mail/message/1") == ("alone", "Mail")  # any port
    assert areas.dial(owner, "http://127.0.0.1:9999/shopping") == ("ask", "")  # a path prefix, not a string prefix
    assert areas.dial(owner, "http://example.com/shop") == ("ask", "")  # no area: ask
    assert areas.dial(owner, "http://127.0.0.1/shop/orders/1007", "Mark order 1007 as shipped") == ("edits", "Shop")
    assert areas.dial(owner, "http://127.0.0.1/shop/orders/1007", "Look at it") == ("ask", "Refunds")  # no word decides
    sub = {"name": "Social", "sites": ["facebook.com"], "words": [], "dial": "alone", "rules": ""}
    assert areas.dial([sub], "https://m.facebook.com/page") == ("alone", "Social")
    assert areas.dial([sub], "https://notfacebook.com/page") == ("ask", "")


def test_what_a_turn_would_do():
    assert areas.kind(click(), page({"id": 1, "text": "Mark as shipped", "submit": True})) == "edit"
    assert areas.kind(click(), page({"id": 1, "text": "Send", "submit": True})) == "send"
    assert areas.kind(click(), page({"id": 1, "text": "Reply", "submit": True})) == "send"
    assert areas.kind(click(), page({"id": 1, "text": "Refund", "submit": True})) == "money"
    assert areas.kind(click(), page({"id": 1, "text": "Place order", "submit": True})) == "money"
    assert areas.kind(click(), page({"id": 1, "text": "Confirm", "submit": True, "context": "Delete product?"})) == "delete"
    assert areas.kind(click(), page({"id": 1, "text": "Yes", "submit": True, "form_action": "/shop/orders/1/refund"})) == "money"
    assert areas.kind(click(), page({"id": 1, "text": "Save", "submit": True, "requires_approval": True})) == "unclear"
    assert areas.kind(click(2), page({"id": 1, "text": "Save"})) == "unclear"  # a target the snapshot lacks
    assert areas.kind([Action("click_xy", {"x": 1, "y": 2})], page()) == "unclear"
    assert areas.kind([Action("type", {"id": 1, "text": "hi", "submit": True})], page({"id": 1, "tag": "input"})) == "send"
    both = [Action("click_element", {"id": 1}), Action("click_element", {"id": 2})]
    assert areas.kind(both, page({"id": 1, "text": "Save", "submit": True}, {"id": 2, "text": "Pay now", "submit": True})) == "money"


@pytest.mark.parametrize("level,edit,send,money", [
    ("draft", False, False, False), ("ask", None, None, None), ("edits", True, None, None), ("alone", True, True, None)])
def test_the_dial_and_its_floor(level, edit, send, money):
    assert (areas.decide(level, "edit"), areas.decide(level, "send"), areas.decide(level, "money")) == (edit, send, money)
    if level != "draft":
        assert areas.decide(level, "delete") is None and areas.decide(level, "unclear") is None  # whatever the dial says


def test_the_model_reads_the_rules_of_the_task_s_areas():
    owner = [SHOP, MAIL, {"name": "Finance", "sites": [], "words": ["invoice"], "dial": "ask", "rules": "Never pay."}]
    picked = areas.named(owner, "Pay invoice INV-2291 from the shop", "http://127.0.0.1/shop/")
    assert [a["name"] for a in picked] == ["Shop", "Finance"]
    told = areas.brief(picked)
    assert told[1] == {"area": "Finance", "dial": areas.TOLD["ask"], "rules": "Never pay."}
    run = episodes.start(TaskState.new("Pay invoice INV-2291", "t"), rules=told)
    assert run.state.rules == told  # a "rules" event, so a replay rebuilds it
    text = instruction("Pay invoice INV-2291", None, told)
    assert text.splitlines()[-1] == "Owner's rules for Finance: " + areas.TOLD["ask"] + " Never pay."
    assert instruction("Pay invoice INV-2291") == "Pay invoice INV-2291"  # no areas: the text the model was trained on


def test_gemini_reads_the_owner_s_rules():
    import model_gemini
    observation = SimpleNamespace(url="http://127.0.0.1/shop", elements=[], text="", state={}, hints={})
    told = areas.brief([SHOP])
    state = SimpleNamespace(task="Ship order 1007", subgoal="", completed=[], last_failure=None, hints={}, rules=told)
    prompt = model_gemini._prompt(observation, state)
    assert '"owner_rules": [{"area": "Shop", "dial": "Changes inside the site run on their own' in prompt
    assert "Never refund." in prompt and "owner_rules are the owner's standing rules" in prompt
