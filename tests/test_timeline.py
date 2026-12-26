"""The task timeline's data: the planner's steps reach the app as a plan message (the app's "step 2 of 4"),
only what the app shows, sent again as each step ends; the fake runner plays a plan for building the app."""
import time

import pytest

pytest.importorskip("fastapi")

import plan_rules
from server import contract
from server.fake import FakeRunner
from server.hub import Hub
from server.runner import Translator


def plans(hub, task_id):
    return [m["steps"] for m in hub.events[task_id] if m["type"] == "plan"]


def statuses(hub, task_id):
    return [[step["status"] for step in steps] for steps in plans(hub, task_id)]


def test_the_plan_reaches_the_app_with_the_first_unfinished_step_active(tmp_path):
    hub = Hub(tmp_path)
    record = hub.create("Open the inbox, then reply to Karim and archive the email")
    translator = Translator(hub, record.id, page=None, pending={})
    made = plan_rules.make(record.task)  # the real planner's event, as episode.emit("plan", **plan.to_event()) sends it
    translator._plan(made.to_event(), 1)
    assert plans(hub, record.id)[-1] == [{"goal": "Open the inbox", "status": "active"},
                                         {"goal": "Reply to Karim and archive the email", "status": "todo"}]
    translator._step_done({"index": 0, "evidence": "url"}, 2)
    assert statuses(hub, record.id)[-1] == ["done", "active"]
    translator._step_failed({"index": 1, "reason": "out of turns"}, 3)
    assert statuses(hub, record.id)[-1] == ["done", "failed"]
    translator._plan({"steps": [{"goal": "Open the inbox", "status": "done"}, {"goal": "Reply to Karim", "status": "active"},
                                {"goal": "Archive the email", "status": "todo"}]}, 4)  # the replan
    assert statuses(hub, record.id)[-1] == ["done", "active", "todo"]
    translator._step_done({"index": 9}, 5)  # an index past the plan changes nothing and sends nothing
    assert len(plans(hub, record.id)) == 4


def test_a_one_step_plan_is_the_task_itself_and_is_not_sent(tmp_path):
    hub = Hub(tmp_path)
    record = hub.create("Reply to Karim")
    translator = Translator(hub, record.id, page=None, pending={})
    translator._plan(plan_rules.make(record.task).to_event(), 1)
    translator._step_done({"index": 0}, 2)
    assert plans(hub, record.id) == []


def test_plan_is_a_contract_message():
    assert "plan" in contract.OUT_TYPES
    assert contract.message("plan", "t1", steps=[])["type"] == "plan"


def _play(tmp_path, task):
    hub = Hub(tmp_path)
    runner = FakeRunner(hub, delay=0)
    record = hub.create(task)
    runner.submit(record)
    return hub, runner, record


def _wait(hub, task_id, kind, after=0):
    for _ in range(400):
        found = [m for m in hub.events[task_id] if m["type"] == kind and m["seq"] > after]
        if found:
            return found[0]
        time.sleep(0.01)
    raise AssertionError(f"no {kind}")


def test_the_fake_runner_walks_its_plan_to_the_end(tmp_path):
    hub, runner, record = _play(tmp_path, "Search React jobs on jobs.example.com")
    try:
        question = _wait(hub, record.id, "question")
        assert statuses(hub, record.id)[-1] == ["done", "active", "todo", "todo"]
        assert runner.command({"type": "answer", "task_id": record.id, "question_id": question["id"], "text": "Dhaka"}) is None
        approval = _wait(hub, record.id, "approval")
        assert statuses(hub, record.id)[-1] == ["done", "done", "active", "todo"]
        assert runner.command({"type": "approve", "task_id": record.id, "approval_id": approval["id"]}) is None
        _wait(hub, record.id, "done")
        assert statuses(hub, record.id)[-1] == ["done"] * 4
        assert [step["goal"] for step in plans(hub, record.id)[0]] == ["Open the job search", "Fill in the search", "Run the search",
                                                                       "Read the results"]
    finally:
        runner.close()


def test_the_fake_quick_task_has_no_plan(tmp_path):
    hub, runner, record = _play(tmp_path, "quick search for Python jobs")
    try:
        _wait(hub, record.id, "done")
        assert plans(hub, record.id) == []
    finally:
        runner.close()
