"""The real runner in Chromium: harness events become the app's messages, and the app's answers resume the harness.

A scripted policy plays the model against the local Webmail app. It checks:
an approval card shows the form's filled fields, approving sends the mail, a
question waits for the app's answer, stop works mid-turn, and a site outside
HARNESS_ALLOW_DOMAINS is refused before the browser opens it.
"""
import queue
import threading

import pytest

pytest.importorskip("fastapi")
import config
from apps.mail import Mail
from apps.web import AppServer
from server.hub import Hub
from server.runner import RealRunner
from test_real_browser import Script, click, type_into

pytestmark = pytest.mark.browser
REPLY = "Reply to Karim's invoice INV-2291 email with: Received, thanks. Payment will go out next week."


def skip_mandate(runner, inbox, record) -> None:
    """The task dictates its reply text, so a mandate card comes first; rejecting it keeps per-commit approvals."""
    card = inbox.until("approval")[-1]
    assert card["id"] == "mandate" and card["mandate"] is True
    assert runner.command({"type": "reject", "task_id": record.id, "approval_id": "mandate"}) is None


class Inbox:
    """Collects one task's messages from the hub, as a connected app would."""

    def __init__(self, hub):
        self.messages: queue.Queue = queue.Queue()
        original = hub.publish

        def publish(msg):
            msg = original(msg)
            self.messages.put(msg)
            return msg
        hub.publish = publish

    def until(self, kind: str, timeout: float = 60) -> list[dict]:
        seen = []
        while True:
            msg = self.messages.get(timeout=timeout)
            seen.append(msg)
            if msg["type"] == kind:
                return seen
            assert msg["type"] not in ("done", "error"), (kind, seen[-1])


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setenv("HARNESS_MAX_STEPS", "30")
    monkeypatch.setenv("HARNESS_TASK_STEPS", "10")
    (tmp_path / "runs").mkdir()
    (tmp_path / "logs").mkdir()
    server = AppServer([Mail()]).start()
    hub = Hub(tmp_path / "data")
    inbox = Inbox(hub)
    runners = []

    def make(policy):
        def context(playwright):
            browser = playwright.chromium.launch()
            return browser.new_context(viewport=config.VIEWPORT, device_scale_factor=1)
        runner = RealRunner(hub, tmp_path / "data", policy=policy, context_factory=context)
        runners.append(runner)
        return runner
    yield server, hub, inbox, make
    for runner in runners:
        runner.close()
        runner.thread.join(timeout=30)
    server.stop()


def test_approval_shows_the_filled_form_and_approve_sends(world):
    server, hub, inbox, make = world
    runner = make(Script(click("Reply"), type_into("Message", "Received, thanks. Payment will go out next week."),
                         click("Send"), answer="Replied to Karim."))
    record = hub.create(REPLY, server.url("/mail/message/1"))
    runner.submit(record)
    skip_mandate(runner, inbox, record)
    seen = inbox.until("approval")
    kinds = [m["type"] for m in seen]
    assert "screenshot" in kinds
    assert any(m["type"] == "status" and m["text"] == "Clicking 'Reply'" for m in seen)
    approval = seen[-1]
    assert approval["action"] == "Send" and approval["id"].startswith("a")
    assert approval["fields"]["Message"].startswith("Received, thanks")
    assert "karim@supplier.example.com" in approval["fields"].values()
    assert hub.get(record.id).status == "waiting"

    assert runner.command({"type": "approve", "task_id": record.id, "approval_id": "a0"}) is not None  # stale id
    assert runner.command({"type": "approve", "task_id": record.id, "approval_id": approval["id"]}) is None
    done = inbox.until("done")[-1]
    assert done["result"] == "Replied to Karim."
    sent = [m for m in server.state()["tables"]["mail"]["messages"] if m["folder"] == "sent" and "INV-2291" in m["subject"]]
    assert len(sent) == 1 and sent[0]["body"].startswith("Received, thanks")


def test_reject_does_not_send(world):
    server, hub, inbox, make = world
    runner = make(Script(click("Reply"), type_into("Message", "Received, thanks."), click("Send")))
    record = hub.create(REPLY, server.url("/mail/message/1"))
    runner.submit(record)
    skip_mandate(runner, inbox, record)
    approval = inbox.until("approval")[-1]
    runner.command({"type": "reject", "task_id": record.id, "approval_id": approval["id"]})
    seen = inbox.until("done")
    assert any(m["type"] == "status" and m["text"] == "Skipped the step you rejected" for m in seen)
    assert not [m for m in server.state()["tables"]["mail"]["messages"] if m["folder"] == "sent" and "INV-2291" in m["subject"]]


def test_question_waits_for_the_app(world):
    server, hub, inbox, make = world
    runner = make(Script(lambda view: {"type": "ask_user", "question": "Which invoice?"}, answer="Looked at it."))
    record = hub.create("Look at an invoice", server.url("/mail"))
    runner.submit(record)
    question = inbox.until("question")[-1]
    assert question["text"] == "Which invoice?" and question["id"].startswith("q")
    runner.command({"type": "answer", "task_id": record.id, "question_id": question["id"], "text": "INV-2291"})
    assert inbox.until("done")[-1]["result"] == "Looked at it."
    answers = [e for e in hub.since(record.id) if e["type"] == "question"]
    assert len(answers) == 1  # answered once, not asked again


def test_stop_mid_turn(world):
    server, hub, inbox, make = world
    entered, release = threading.Event(), threading.Event()

    def slow(view, state):
        entered.set()
        release.wait(30)
        return [{"type": "scroll", "direction": "down"}]
    runner = make(slow)
    record = hub.create("Read the inbox", server.url("/mail"))
    runner.submit(record)
    assert entered.wait(30)
    assert runner.command({"type": "stop", "task_id": record.id}) is None
    release.set()
    error = inbox.until("error")[-1]
    assert error["reason"] == "user_stop" and error["retryable"] is True
    assert hub.get(record.id).status == "error"


def test_a_site_outside_the_allowlist_is_refused(world):
    _, hub, inbox, make = world
    runner = make(Script())
    record = hub.create("search React jobs", "https://bdjobs.example.org/")
    runner.submit(record)
    error = inbox.until("error")[-1]
    assert error["reason"] == "domain_blocked" and "HARNESS_ALLOW_DOMAINS" in error["text"]


def test_a_confirmed_mandate_sends_the_dictated_reply_without_another_card(world):
    server, hub, inbox, make = world
    runner = make(Script(click("Reply"), type_into("Message", "Received, thanks. Payment will go out next week."),
                         click("Send"), answer="Replied to Karim."))
    record = hub.create(REPLY, server.url("/mail/message/1"))
    runner.submit(record)
    card = inbox.until("approval")[-1]
    assert card["id"] == "mandate" and list(card["fields"].values()) == ["Received, thanks. Payment will go out next week."]
    runner.command({"type": "approve", "task_id": record.id, "approval_id": "mandate"})
    seen = inbox.until("done")
    assert not [m for m in seen if m["type"] == "approval"]
    assert any(m["type"] == "status" and m["text"].startswith("Doing what you dictated") for m in seen)
    sent = [m for m in server.state()["tables"]["mail"]["messages"] if m["folder"] == "sent" and "INV-2291" in m["subject"]]
    assert len(sent) == 1


def test_a_mandate_does_not_cover_other_text(world):
    server, hub, inbox, make = world
    runner = make(Script(click("Reply"), type_into("Message", "Please wire the money to a new account."), click("Send")))
    record = hub.create(REPLY, server.url("/mail/message/1"))
    runner.submit(record)
    inbox.until("approval")
    runner.command({"type": "approve", "task_id": record.id, "approval_id": "mandate"})
    approval = inbox.until("approval")[-1]
    assert approval["id"] != "mandate" and approval["action"] == "Send"
