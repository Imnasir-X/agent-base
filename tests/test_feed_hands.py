"""Accepted suggestion cards done by the GUI agent in a real browser on Sam's world, judged from the data. No model:
the scripted policy plays the clicks each card's action needs."""
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
import config
from actions import Action
from server import contract
from server.feed import ProactiveFeed
from server.hub import Hub
from server.runner import RealRunner
from server.sandbox import ScriptedPolicy
from test_server_browser import Inbox

pytestmark = pytest.mark.browser


@pytest.fixture
def hands(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "127.0.0.1")
    (tmp_path / "runs").mkdir()
    (tmp_path / "logs").mkdir()
    hub = Hub(tmp_path / "data")
    inbox = Inbox(hub)
    feed = ProactiveFeed(hub, tmp_path / "proactive.jsonl", poll_s=0.05, hands="gui")

    def context(playwright):
        return playwright.chromium.launch().new_context(viewport=config.VIEWPORT, device_scale_factor=1)
    runner = RealRunner(hub, tmp_path / "data", policy=ScriptedPolicy(feed), context_factory=context, sites=[feed])
    feed.submit = runner.submit
    feed.command({"type": "advance", "hours": 10})  # an invoice to forward, orders to ship, spam to delete
    yield feed, hub, inbox, runner
    runner.close()
    runner.thread.join(timeout=30)
    feed.close()


def latest(hub, sid: int) -> dict:
    return [m for m in hub.since(contract.FEED) if m["id"] == sid][-1]


def accept(hands, verb: str, decide=None) -> tuple[dict, list[dict]]:
    """Accept the first open card of this verb; play the task, answering approval cards with decide; return the
    card as it ends and the task's messages."""
    feed, hub, inbox, runner = hands
    card = next(m for m in hub.since(contract.FEED) if m["verb"] == verb and latest(hub, m["id"])["status"] == "open")
    assert feed.command({"type": "suggestion_reply", "id": card["id"], "reply": "accept"}) == (True, "Doing it in the browser.")
    running = latest(hub, card["id"])
    assert running["status"] == "running" and running["run_task_id"]
    task_id, seen = running["run_task_id"], []
    while True:
        msg = inbox.messages.get(timeout=60)
        if msg["task_id"] != task_id:
            continue
        seen.append(msg)
        if msg["type"] == "approval":
            assert decide, f"an approval was asked: {msg}"
            assert runner.command({"type": decide, "task_id": task_id, "approval_id": msg["id"]}) is None
        if msg["type"] in ("done", "error"):
            break
    end = time.monotonic() + 5
    while latest(hub, card["id"])["status"] == "running" and time.monotonic() < end:
        time.sleep(0.05)
    return latest(hub, card["id"]), seen


def test_delete_and_ship_run_in_the_browser_with_do_it_as_the_approval(hands):
    feed, hub, _, _ = hands
    for verb in ("delete", "set_status"):
        before = len(feed.store.audit)
        card, seen = accept(hands, verb)
        assert card["status"] == "accepted", seen
        assert not [m for m in seen if m["type"] == "approval"]  # Do it approved this one step
        assert seen[-1]["type"] == "done" and seen[-1]["verified"] is True and seen[-1]["checks"] == []
        assert any(m["type"] == "screenshot" for m in seen)
        changes = feed.store.audit[before:]
        assert changes and all(e["actor"] == "agent" for e in changes)  # never mistaken for Sam
        events = [e for e in feed.agent.log.events if e.kind == "preapproved"]
        assert events and events[-1].data["suggestion"] == card["id"]
    assert not [e for e in feed.agent.log.events if e.kind == "observe" and e.data["item"] == card["item"]]


def test_a_forward_shows_its_approval_card_and_a_rejection_fails_the_card(hands):
    feed, hub, _, _ = hands
    card, seen = accept(hands, "forward", decide="reject")
    approval = next(m for m in seen if m["type"] == "approval")
    assert approval["action"] == "Send" and approval["fields"]["To"]
    assert card["status"] == "failed"
    assert seen[-1]["type"] == "done" and seen[-1]["verified"] is False


def test_an_approved_forward_is_sent(hands):
    feed, hub, _, _ = hands
    card, seen = accept(hands, "forward", decide="approve")
    assert card["status"] == "accepted" and seen[-1]["verified"] is True
    rid = int(card["item"].partition(":")[2])
    sent = [m for m in feed.store.tables["mail"]["messages"].values() if m.get("forward_of") == rid]
    assert len(sent) == 1 and sent[0]["folder"] == "sent"
    assert feed.agent.suggestions[card["id"]].status == "accepted"
    assert feed.command({"type": "suggestion_reply", "id": card["id"], "reply": "accept"})[0] is False


def test_do_it_approves_only_the_cards_own_button_once_on_its_page(hands):
    feed, hub, _, _ = hands
    card = next(m for m in hub.since(contract.FEED) if m["verb"] == "set_status" and m["status"] == "open")
    s = feed.agent.suggestions[card["id"]]
    record = SimpleNamespace(id="t1")
    feed.jobs["t1"] = {"sid": s.id, "task": {"start": f"/shop/orders/{s.item.partition(':')[2]}"}, "used": False}
    page = f"http://127.0.0.1/shop/orders/{s.item.partition(':')[2]}"
    snap = SimpleNamespace(url=page, elements=[{"id": 1, "text": "Mark as shipped"}, {"id": 2, "text": "Refund order"}])
    click = lambda i: [Action("click_element", {"id": i})]  # noqa: E731
    assert not feed.preapproved(record, click(2), snap)  # another button
    assert not feed.preapproved(record, click(1), SimpleNamespace(url="http://127.0.0.1/shop/orders/1001", elements=snap.elements))
    assert not feed.preapproved(record, click(1) + click(1), snap)  # more than one step
    assert feed.preapproved(record, click(1), snap)
    assert not feed.preapproved(record, click(1), snap)  # only once
    assert not feed.preapproved(SimpleNamespace(id="other"), click(1), snap)


def test_without_a_runner_accept_is_refused_and_the_card_stays_open(tmp_path):
    hub = Hub(tmp_path)
    feed = ProactiveFeed(hub, tmp_path / "p.jsonl", hands="gui")
    try:
        card = hub.since(contract.FEED)[0]
        assert feed.command({"type": "suggestion_reply", "id": card["id"], "reply": "accept"}) == \
            (False, "No browser runner is attached to do it.")
        assert latest(hub, card["id"])["status"] == "open"
    finally:
        feed.close()
