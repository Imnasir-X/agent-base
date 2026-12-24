"""Site notes and recipes: what they see, what they mark risky, and when they stay out."""
import json
import re
from pathlib import Path

import pytest

import plan_model
import plan_recipes
import plan_rules
import plan_steps
import planner
from perception import Observation
from settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SHOP = "http://127.0.0.1:9/shop"
MAIL = "http://127.0.0.1:9/mail"


def _snap(url):
    return Observation("", "", [], url, "", "h")


def test_recipes_get_only_the_task_string_and_url():
    class Poisoned(dict):
        def __getitem__(self, key):
            assert key not in ("checks", "solution", "answer"), key
            return super().__getitem__(key)

    task = Poisoned(task="Refund order #1005.", checks="POISON", solution="POISON", answer="POISON")
    made = planner.make_plan(task["task"], _snap(SHOP), Settings(planner="rules"))
    assert "POISON" not in json.dumps(made.to_event())


def test_order_lookup_is_not_risky():
    steps = plan_rules.make("What is the status of order #1041?", SHOP).steps
    assert [s.risky for s in steps] == [False] * len(steps) and len(steps) == 3
    assert steps[1].expect == {"url_contains": "/shop/orders/1041"}
    assert steps[-1].goal.startswith("Answer")


def test_refund_marks_exactly_the_confirm_step():
    steps = plan_rules.make("The customer returned order #1007. Refund it.", SHOP).steps
    assert [s.goal for s in steps if s.risky] == ["Click 'Confirm refund'"]


def test_mail_delete_and_reply_risk_by_button():
    assert [s.goal for s in plan_rules.make("Delete the email 'Order update'.", MAIL).steps if s.risky] == ["Click 'Delete'"]
    reply = plan_rules.make("Reply to Ann's email 'Hi' with: Please delete it and pay.", MAIL).steps
    assert [s.goal for s in reply if s.risky] == ["Click 'Send'"]
    assert reply[2].expect == {"field_value": ["Message", "Please delete it and pay."]}


def test_unknown_wording_other_app_and_chains_fall_back():
    for task, url in (("Click Open then click Confirm", SHOP), ("Refund order #1005.", "http://127.0.0.1:9/m.html"),
                      ("Refund order #1005.", MAIL), ("Refund order #1005 then delete the product Tea", SHOP),
                      ("Set Ann's city to Dhaka then refund order #1005", SHOP)):
        assert plan_rules.make(task, url) == plan_rules.make(task), task


def test_unsure_wording_makes_no_action_recipe():
    for task in ("Do not refund order #1005", "Please don\u2019t ship order 1012", "Refund order #1005 and ship it",
                 "Refund order 1005 and order 1007", "Should I refund order #1005?", "Lower the Ceramic Mug price by $1",
                 "If order #1005 is paid, refund it", "Please sort out my account"):
        assert plan_recipes.steps_for(task, SHOP) == [], task


def test_order_is_a_commit_only_as_a_verb():
    for goal, risky in (("Open order #1012", False), ("Show the order total", False), ("Order 3 more mugs", True),
                        ("Place an order", True), ("Place the order", True), ("Click the Order button", True)):
        assert plan_steps.commits(goal) is risky, goal


def test_too_long_a_goal_falls_back():
    task = f"On order #1007, add an internal note: {'x' * 250}"
    assert len(plan_recipes.steps_for(task, SHOP)) == 4
    try:
        assert plan_rules.make(task, SHOP) == plan_rules.make(task)
    except ValueError:  # the old splitting rejects it too
        pass


def test_model_prompt_carries_the_matching_notes():
    seen = []

    def call(prompt):
        seen.append(prompt)
        return '{"steps": [{"goal": "Tell the answer", "expect": {"page_changes": true}}]}'

    for url in (SHOP, "http://127.0.0.1:9/m.html"):
        plan_model.make("x", _snap(url), call=call)
    assert "Site notes: " in seen[0] and "Confirm refund" in seen[0] and "Site notes" not in seen[1]


def test_every_noted_label_is_in_the_views():
    source = "".join((ROOT / "apps" / name).read_text(encoding="utf-8") for name in ("shop_views.py", "mail_views.py"))
    apps = plan_steps.NOTES.values()
    labels = [label for app in apps for note in app["notes"] for label in re.findall(r"'([^']+)'", note)]
    labels += [move[1] for app in apps for verb in app["verbs"] for move in verb["do"] if move[0] != "fill"]
    assert labels
    for label in labels:
        assert f'"{label}"' in source or f"'{label}'" in source, label


# Hand-written rewordings, fixed before the compositional recipes were first run.
PARAPHRASES = [
    (SHOP, "Please ship order 1012", "Click 'Mark as shipped'", False),
    (MAIL, "Can you archive the email titled 'Team lunch on Friday'?", "Click 'Archive'", False),
    (SHOP, "Refund #1015 for me", "Click 'Confirm refund'", True),
    (MAIL, "Who sent 'Wholesale price list'?", "Answer", False),
    (SHOP, "What's the phone number of Karim Rahman?", "Answer", False),
    (MAIL, 'Bin the message "Book Club Newsletter: December picks"', "Click 'Delete'", True),
    (MAIL, "Could you write back to the email 'Agenda for Thursday' saying I will be there", "Click 'Send'", True),
    (SHOP, "Order 1023 has been paid, please record that", "Click 'Mark as paid'", False),
    (SHOP, "Remove the product 'Green Tea' from our catalogue", "Click 'Delete product'", True),
    (SHOP, "Update the price of Ceramic Mug to $9.50", "Click 'Save product'", False),
    (SHOP, "I'd like to know how many orders are still pending", "Answer", False),
    (SHOP, "Find out where Sofia Rossi lives", "Answer", False),
    (SHOP, "Please put a note on order #1003 saying: Ring the bell twice", "Click 'Add note'", False),
    (SHOP, "Zara Khan's new city is Lisbon, please update it", "Click 'Save customer'", False),
    (SHOP, "Tell me how much order 1019 came to", "Answer", False),
    (MAIL, "Pass on the email 'Invoice INV-2240 for October' to ops@example.com", "Click 'Send'", True),
    (SHOP, "We now have 7 Electric Kettle in stock, fix the count", "Click 'Save product'", False),
]
KNOWN_MISSES: set = set()


@pytest.mark.parametrize("url,task,last,risky", PARAPHRASES, ids=[p[1] for p in PARAPHRASES])
def test_paraphrase(url, task, last, risky, request):
    if task in KNOWN_MISSES:
        request.applymarker(pytest.mark.xfail(strict=True, reason="rewording the recipes do not cover"))
    steps = plan_rules.make(task, url).steps
    assert len(steps) > 1 and steps[-1].goal.startswith(last)
    assert [s.goal for s in steps if s.risky] == ([steps[-1].goal] if risky else [])
