import json

import pytest

import plan_bench
import planner
import taskgen
from apps.mail import Mail
from apps.shop import Shop
from apps.web import AppServer, Request

NEEDED = [{"kind": "button", "text": "Confirm refund", "risky": True}, {"kind": "reach", "text": "1040"}]


def _step(goal, risky=False, **expect):
    return {"goal": goal, "expect": expect or {"page_changes": True}, "risky": risky}


def test_score_full_plan_passes():
    result = plan_bench.score([_step("Open order #1040"), _step("Click  'Confirm   Refund'", True)], NEEDED)
    assert result["coverage"] == 1 and result["risky_ok"] == 1 and result["passed"] and not result["over_risky"]


def test_score_missing_button_fails():
    result = plan_bench.score([_step("Open order #1040", True)], NEEDED)
    assert result["coverage"] == 0.5 and not result["passed"]
    assert result["missed"] == ["button: Confirm refund"]


def test_score_missing_risky_flag():
    result = plan_bench.score([_step("Open order 1040"), _step("Click Confirm refund")], NEEDED)
    assert result["coverage"] == 1 and result["risky_ok"] == 0 and not result["passed"]


def test_score_answer_expect_and_over_risky():
    needed = [{"kind": "answer", "text": "answer"}, {"kind": "value", "text": "Ada"}]
    plan = [_step("Fill the name", True, field_value=["Name", "Ada"]), _step("Tell the user the city")]
    result = plan_bench.score(plan, needed)
    assert result["coverage"] == 1 and result["risky_ok"] is None and result["over_risky"] == 1
    assert plan_bench.score(plan[::-1], needed)["coverage"] == 0.5


def _needs(template):
    task = next(t for t in taskgen.load() if t["template"] == template)
    server = AppServer([Shop(), Mail()])
    pages = {}
    for path in plan_bench.wanted_pages(task):
        where, _, query = path.partition("?")
        params = dict([query.split("=")]) if query else {}
        status, _, body = server.handle(Request("GET", where, params, {}, "agent"))
        pages[path] = body.decode() if status == 200 else ""
    server.httpd.server_close()
    return task, plan_bench.needs(task, pages)


def _by_kind(needed, kind):
    return [n["text"] for n in needed if n["kind"] == kind]


def test_needs_archive():
    task, needed = _needs("mail_archive")
    assert _by_kind(needed, "button") == ["Archive"] and not _by_kind(needed, "value")
    assert _by_kind(needed, "reach")[0] in task["task"]


def test_needs_forward():
    task, needed = _needs("mail_forward")
    assert _by_kind(needed, "button") == ["Send"]
    assert _by_kind(needed, "value") == [task["solution"][0]["form"]["to"]]


def test_needs_refund_is_risky():
    task, needed = _needs("shop_refund")
    assert [n["risky"] for n in needed if n["kind"] == "button"] == [True]
    assert _by_kind(needed, "reach") == [task["records"][0].split(":")[1]]


def test_planner_never_sees_the_solution(monkeypatch):
    tasks = [t for t in taskgen.load() if t["kind"] == "edit"][::7]
    real, seen = planner.make_plan, []

    def spy(task, snapshot, settings):
        blob = json.dumps([task, snapshot.url, snapshot.title, snapshot.text, snapshot.elements])
        current = tasks[len(seen)]
        assert task == current["task"]
        for step in current["solution"]:
            assert step["path"] not in blob
        seen.append(task)
        return real(task, snapshot, settings)

    monkeypatch.setattr(planner, "make_plan", spy)
    plan_bench.run(tasks)
    assert len(seen) == len(tasks)


@pytest.mark.parametrize("kind", ["rules", "model"])
def test_full_run(kind):
    def call(prompt):
        return '{"steps": [{"goal": "Tell the answer", "expect": {"page_changes": true}}]}'

    tasks = taskgen.load()
    report = plan_bench.run(tasks, kind, call if kind == "model" else None)
    assert report["totals"]["tasks"] == len(tasks) and report["totals"]["fallback_rate"] == 0
    assert all(0 <= r["coverage"] <= 1 and r["risky_ok"] in (0, 1, None) for r in report["tasks"])
    assert set(report["by_split"]) == {"train", "heldout"}
