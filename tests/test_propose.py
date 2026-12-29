"""A reply the harness cannot use costs one more question, not the task."""
from types import SimpleNamespace

import pytest

import propose
import skills
from action_schema import InvalidAction, validate
from actions import Action
from state import TaskState

SNAP = SimpleNamespace(elements=[{"id": 1, "text": "Send"}])


def _episode():
    said = []
    return SimpleNamespace(state=TaskState.new("t", "t"), emit=lambda kind, **data: said.append((kind, data)), said=said)


def test_a_bad_reply_is_explained_and_asked_again():
    seen, episode = [], _episode()

    def policy(view, state):
        seen.append(state.last_failure)
        return [Action("press_the_button", {})] if len(seen) == 1 else [Action("click_element", {"id": 1})]
    actions = propose.next_actions(episode, policy, None, SNAP)
    assert [a.type for a in actions] == ["click_element"] and seen[0] is None
    assert "unknown action type 'press_the_button'" in seen[1]["reason"] and seen[1]["reason"].startswith("bad_reply: ")
    assert [kind for kind, _ in episode.said] == ["bad_reply"] and episode.state.last_failure is None


def test_only_one_second_chance_and_none_for_a_model_that_is_down():
    calls = []

    def broken(view, state):
        calls.append(1)
        raise ValueError("model json: {")

    def down(view, state):
        calls.append(1)
        raise RuntimeError("gemini 401: bad key")
    with pytest.raises(ValueError):
        propose.next_actions(_episode(), broken, None, SNAP)
    assert len(calls) == 2
    with pytest.raises(RuntimeError):
        propose.next_actions(_episode(), down, None, SNAP)
    assert len(calls) == 3


def test_a_skills_name_as_the_type_means_that_skill():
    skills.install()
    for raw in ({"type": "submit_with_approval", "params": {"id": 1}}, {"type": "submit_with_approval", "id": 1}):
        action = validate(raw)
        assert (action.type, action.params) == ("composite", {"name": "submit_with_approval", "params": {"id": 1}})
    with pytest.raises(InvalidAction):
        validate({"type": "launch_rocket", "params": {}})
