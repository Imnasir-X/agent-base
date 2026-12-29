"""The done checks: a claim never tried and an unchecked batch are pushed back once, then accepted."""
from types import SimpleNamespace

import done_gate
from actions import ActionResult
from done_gate import PREFIX, push_back
from events import Event
from reducer import reduce
from state import TaskState
from verifier import check_turn
from actions import Action


def state(task, **kw):
    s = TaskState.new(task)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_a_risky_task_never_tried_is_pushed_back_once():
    s = state("Refund order #1015.")
    reason = push_back(s)
    assert reason.startswith(PREFIX + "unacted") and "never say it was done" in reason
    s.failures = [{"type": "done", "params": {}, "success": False, "reason": reason}]
    assert push_back(s) is None  # the second done is accepted


def test_a_risky_step_put_forward_or_refused_lets_the_task_finish():
    assert push_back(state("Refund order #1015.", risky_turns=1)) is None
    assert push_back(state("Post 'We open at 9'", mandate=[{"kind": "post"}])) is None


def test_questions_and_ordinary_edits_are_not_pushed_back():
    for task in ("According to HR's email, on what date does the office reopen?", "How many orders are pending?",
                 "Add a note 'Call first' to order #1023", "Update Ada's email to ada@new.example.com"):
        assert push_back(state(task)) is None, task


def test_a_batch_is_checked_once_against_the_full_list():
    s = state("Archive every newsletter email in the inbox.")
    reason = push_back(s)
    assert reason.startswith(PREFIX + "batch") and "do not change them again" in reason
    s.failures = [{"type": "done", "params": {}, "success": False, "reason": reason}]
    assert push_back(s) is None
    assert push_back(state("Mark every pending order placed before 1 November 2026 as overdue.")).startswith(PREFIX + "batch")
    assert push_back(state("List all products in the Tea category")) is None  # nothing to change


def test_the_verifier_turns_the_push_back_into_a_failed_done():
    s = state("Raise the price of every product in the Tea category by 10%.")
    results, goal = check_turn(None, [Action("done", {})], [ActionResult(True, "")], None, s)
    assert not results[0].success and results[0].reason.startswith(PREFIX + "batch") and goal is None
    results, goal = check_turn(None, [Action("done", {})], [ActionResult(True, "")], {"check": "x"}, s)
    assert results[0].reason != "" or goal  # with criteria, the criteria decide


def test_the_reducer_counts_risky_turns():
    s = TaskState.new("Send it")
    s = reduce(s, Event("safety", {"decision": "ask", "reason": "", "risky": True}, 1))
    s = reduce(s, Event("safety", {"decision": "allow", "reason": "", "risky": False}, 2))
    assert s.risky_turns == 1


def test_only_a_task_that_starts_with_a_command_is_checked():
    for task in ("Check whether the customer asked for a refund", "Let me know if anyone replies to my post",
                 "Summarize all comments on the latest post", "Is order #1015 refunded?"):
        assert push_back(state(task)) is None, task
    assert push_back(state("Do a refund for order #1015")).startswith(PREFIX + "unacted")
    assert push_back(state("Please reply to Rina's comment")).startswith(PREFIX + "unacted")


def test_an_answer_that_says_work_is_left_is_refused_once():
    state = SimpleNamespace(failures=[])
    left = "The Burj Khalifa is 829.8 metres. I still need to look up the height of the Eiffel Tower."
    reason = done_gate.unfinished(state, left)
    assert reason.startswith("done_check:unfinished ")
    assert done_gate.unfinished(state, "The Eiffel Tower is 330 metres. I have not searched for the Burj Khalifa yet.")
    assert done_gate.unfinished(SimpleNamespace(failures=[{"reason": reason}]), left) is None  # then the answer stands
    for whole in ("330 m and 828 m.", "The order was not found.", "You still need to pay 12.50.", "The form asks for a VAT number.", None):
        assert done_gate.unfinished(state, whole) is None, whole
