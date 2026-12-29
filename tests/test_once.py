"""An approved step that went through is remembered, shown to the policy, and not pressed again by accident."""
from types import SimpleNamespace

import once
import policy_prompt
from actions import Action, ActionResult
from episode import rebuild
from events import Event
from human import resolve_approval
from reducer import reduce
from state import TaskState
from test_form_batch import browser, fill, ids, page, play  # noqa: F401  (fixtures)

SNAP = SimpleNamespace(url="http://mail/compose", elements=[{"id": 9, "text": "Send"}, {"id": 4, "text": "Inbox"}])
SEND = Action("click_element", {"id": 9})


def _after(state, action=SEND, snap=SNAP):
    return reduce(state, Event("committed", {"items": once.committed([action], [ActionResult(True)], snap, state)}))


def test_the_same_button_on_the_same_page_is_refused_once():
    state = _after(TaskState.new("Reply to Karim"))
    assert state.commits == [{"press": "Send", "page": "http://mail/compose", "item": "", "after": 0}]
    reason = once.again(SEND, state, SNAP)
    assert reason.startswith("already_done: 'Send'") and "return done" in reason
    assert not once.again(Action("click_element", {"id": 4}), state, SNAP)
    assert not once.again(SEND, state, SimpleNamespace(url="http://mail/compose?reply=2", elements=SNAP.elements))
    state.failures.append({"reason": reason, "at": SNAP.url})
    assert not once.again(SEND, state, SNAP)  # the policy insists: safety decides, as for any other send


def test_the_next_item_of_a_worklist_is_another_step():
    items = [{"item": "Ada", "status": "todo"}, {"item": "Mei", "status": "todo"}]
    state = _after(TaskState("t", "t", 0, [], [], None, "", None, worklist=items))
    assert once.again(SEND, state, SNAP) and "for Ada" in once.told(state)
    state.worklist = [{"item": "Ada", "status": "done"}, items[1]]
    assert not once.again(SEND, state, SNAP)


def test_a_failed_press_is_not_remembered():
    assert once.committed([SEND], [ActionResult(False, "timeout")], SNAP, TaskState.new("t")) == []


def _turns():
    press = lambda at: [Action("click_element", {"id": at["Send"]})]  # noqa: E731
    return [lambda at: [fill(at["Message"], "Received")], press, press]


def test_a_second_send_never_reaches_the_approver(page):  # noqa: F811
    asked = []
    episode = play(page, _turns(), approver=lambda actions, snap: asked.append(actions[0].type) or True)
    assert asked.count("click_element") == 1
    assert [f["reason"].split(":")[0] for f in episode.state.failures] == ["already_done"]
    assert rebuild(TaskState.new("Send a message to new@x.test", "t"), episode.log.events).commits == episode.state.commits
    told = policy_prompt.turn(SimpleNamespace(url=page.url, elements=[], text=""), episode.state)
    assert "Already approved and done in this task" in told and "Send on http://form.test/" in told


def test_a_form_sent_by_javascript_does_not_read_as_unsent(page):  # noqa: F811
    """It keeps its text, and "you did not press Send, press it now" would have sent it twice."""
    assert play(page, _turns()[:2], approver=lambda actions, snap: True).state.failures == []
    changed = [*_turns()[:2], lambda at: [fill(at["Message"], "one more")]]
    page.goto("http://form.test/")
    assert "done_check:unsaved" in play(page, changed, approver=lambda actions, snap: True).state.failures[0]["reason"]


def test_a_send_the_person_approved_later_is_remembered_too(page):  # noqa: F811
    episode = play(page, _turns()[:2], approver=lambda actions, snap: None if actions[0].type == "click_element" else True)
    assert episode.state.status == "waiting_for_human" and not episode.state.commits
    resolve_approval(episode, page, True)
    assert [item["press"] for item in episode.state.commits] == ["Send"]
