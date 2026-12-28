"""Specialist handoff in the real runner, in Chromium, with the scripted policy: the browser specialist reads HR's
email, hands the date over, and the office specialist writes it into a new version of plan.xlsx. No model."""
import openpyxl
import pytest

pytest.importorskip("fastapi")
import config
from server.handoff_demo import HR_PLAN, HandoffDemo
from server.hub import Hub
from server.runner import RealRunner
from server.sandbox import Sandbox, ScriptedPolicy
from test_server_browser import Inbox

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("handoff")
    patch = pytest.MonkeyPatch()
    patch.setattr(config, "RUN_DIR", tmp / "runs")
    patch.setattr(config, "LOG_DIR", tmp / "logs")
    patch.setenv("HARNESS_MAX_STEPS", "30")
    patch.delenv("HARNESS_TEXT_MODEL", raising=False)
    (tmp / "runs").mkdir()
    (tmp / "logs").mkdir()
    sandbox = Sandbox()
    hub = Hub(tmp / "data")
    inbox = Inbox(hub)
    demo = HandoffDemo(sandbox, tmp / "files")

    def context(playwright):
        return playwright.chromium.launch().new_context(viewport=config.VIEWPORT, device_scale_factor=1)
    runner = RealRunner(hub, tmp / "data", policy=ScriptedPolicy(sandbox), context_factory=context, sandbox=sandbox,
                        sites=[demo], files_dir=tmp / "files")
    yield sandbox, hub, inbox, runner, tmp / "files"
    runner.close()
    runner.thread.join(timeout=30)
    sandbox.close()
    patch.undo()


def play(world, task: str, start: str = "/mail", on=None):
    sandbox, hub, inbox, runner, _ = world
    record = hub.create(task, sandbox.server.url(start))
    runner.submit(record)
    seen = []
    while True:
        msg = inbox.messages.get(timeout=60)
        assert msg["task_id"] == record.id
        seen.append(msg)
        if on:
            on(msg, record, runner)
        if msg["type"] in ("done", "error"):
            return seen


def test_the_browser_specialist_hands_the_date_to_the_office_specialist(world):
    seen = play(world, HR_PLAN)
    handoffs = [m for m in seen if m["type"] == "handoff"]
    assert [(m["specialist"], m["leg"], m["legs"]) for m in handoffs] == [("browser", 1, 2), ("office", 2, 2)]
    assert "note" not in handoffs[0] and handoffs[1]["note"]["found"] == "Monday, 21 December 2026"
    assert handoffs[1]["note"]["where"].endswith("/mail/message/2")
    done = seen[-1]
    assert done["type"] == "done" and done["verified"] is True, done  # the demo's own check, on the file
    assert [m["type"] for m in seen].count("done") == 1  # the browser leg hands over; only the last leg finishes
    files = world[4]
    assert openpyxl.load_workbook(files / "plan.v2.xlsx")["Plan"]["B2"].value == "Monday, 21 December 2026"
    assert openpyxl.load_workbook(files / "plan.xlsx")["Plan"]["B2"].value is None
    office_shots = [m for m in seen[seen.index(handoffs[1]):] if m["type"] == "screenshot"]
    assert office_shots and office_shots[-1]["image"]
    made = [m for m in seen if m["type"] == "file"]  # the new version, to open from the app
    assert [(m["name"], m["kind"], m["made"]) for m in made] == [("plan.v2.xlsx", "sheet", True)]
    assert seen.index(made[0]) < len(seen) - 1  # before the done card


def test_the_demo_starts_from_a_fresh_file_each_run(world):
    seen = play(world, HR_PLAN)
    assert seen[-1]["verified"] is True and seen[-1]["result"].endswith("in plan.v2.xlsx. The original plan.xlsx is unchanged.")


def test_stop_between_legs_stops_the_task(world, monkeypatch):
    import threading

    import server.runner as runner_module
    stopped, real = threading.Event(), runner_module.handoff
    def held(task_id, leg, n, total, note):  # the office leg waits until the Stop below has been delivered
        if n == 2:
            assert stopped.wait(30)
        return real(task_id, leg, n, total, note)
    monkeypatch.setattr(runner_module, "handoff", held)

    def stop_when_found(msg, record, runner):
        if msg["type"] == "status" and msg["text"].startswith("Found:"):
            assert runner.command({"type": "stop", "task_id": record.id}) is None
            stopped.set()
    seen = play(world, HR_PLAN, on=stop_when_found)
    assert seen[-1]["type"] == "error" and seen[-1]["reason"] == "user_stop"
    assert "done" not in [m["type"] for m in seen] and not (world[4] / "plan.v2.xlsx").exists()


def test_a_missing_file_ends_the_task_before_anything_runs(world):
    seen = play(world, "According to HR's email, on what date does the office reopen? Then put it in B2 of nothere.xlsx")
    assert [m["type"] for m in seen] == ["status", "error"]
    assert seen[-1]["reason"] == "file_missing" and "nothere.xlsx" in seen[-1]["text"]
