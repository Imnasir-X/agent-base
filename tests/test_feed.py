"""Proactive suggestion cards: the feed over Sam's world, its messages over the WebSocket, and the fake feed."""
import time
import urllib.parse
import urllib.request

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from proactive.agent import Suggestion
from proactive.handoff import api_execute
from server import contract
from server.app import create_app
from server.fake import FakeRunner
from server.feed import FakeFeed, ProactiveFeed
from server.hub import Hub

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def feed(tmp_path):
    hub = Hub(tmp_path)
    feed = ProactiveFeed(hub, tmp_path / "proactive.jsonl", poll_s=0.05)
    yield feed, hub
    feed.close()


def cards(hub) -> dict:
    """The latest card per suggestion id."""
    return {m["id"]: m for m in hub.since(contract.FEED)}


def wait_for(predicate, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_warm_up_learns_habits_and_shows_waiting_cards(feed):
    feed, hub = feed
    info = feed.info()
    assert info["clock"] == "2026-12-11 08:00" and info["mail"].endswith("/mail")
    beliefs = [b["text"] for b in info["beliefs"]]
    assert "When an order is paid, you mark it shipped." in beliefs
    assert any("forward it to accounts@example.com" in b for b in beliefs)
    shown = cards(hub)
    assert shown and all(c["status"] == "open" and c["why"].startswith("When ") for c in shown.values())
    assert hub.summaries() == []  # the feed is not a task


def test_advance_brings_new_mail_and_new_cards(feed):
    feed, hub = feed
    before = len(cards(hub))
    ok, text = feed.command({"type": "advance", "hours": 6})
    assert ok and text == "It is now 2026-12-11 14:00."
    after = cards(hub)
    assert len(after) > before
    assert any(c["verb"] == "forward" and "Invoice" in c["text"] for c in after.values())


def test_accept_dismiss_and_never(feed):
    feed, hub = feed
    feed.command({"type": "advance", "hours": 10})
    shown = list(cards(hub).values())
    assert len(shown) >= 3
    first, second, third = shown[0], shown[1], shown[2]
    audit = len(feed.store.audit)
    assert feed.command({"type": "suggestion_reply", "id": first["id"], "reply": "accept"}) == (True, "Done.")
    assert cards(hub)[first["id"]]["status"] == "accepted"
    assert feed.store.audit[audit]["actor"] == "agent"  # done through the API, as the agent
    assert feed.command({"type": "suggestion_reply", "id": first["id"], "reply": "accept"}) == (False, "That suggestion is already accepted.")
    assert feed.command({"type": "suggestion_reply", "id": second["id"], "reply": "dismiss"})[0]
    assert cards(hub)[second["id"]]["status"] == "dismissed"
    assert feed.command({"type": "suggestion_reply", "id": third["id"], "reply": "never"})[0]
    assert feed.agent.model.props[feed.agent.suggestions[third["id"]].prop].disabled
    assert feed.command({"type": "suggestion_reply", "id": 9999, "reply": "accept"}) == (False, "No such suggestion.")
    assert feed.command({"type": "suggestion_reply", "id": 1, "reply": "accept"}) == (False, "No such suggestion.")  # the past


def test_a_batch_card_publishes_its_items_and_one_reply_answers_all(feed):
    feed, hub = feed
    now = feed.store.clock
    with feed.lock:
        prop = next(iter(feed.agent.model.props))
        rids = [m["id"] for m in feed.store.tables["mail"]["messages"].values() if m["folder"] == "inbox"][:3]
        first = feed.agent._offer(f"mail:{rids[0]}", "archive", {}, 0.8, prop, "Archive it?", now)
        feed._publish()
        for rid in rids[1:]:
            feed.agent._offer(f"mail:{rid}", "archive", {}, 0.7, prop, "Archive it?", now, joins=first.id)
        feed._publish()
    sent = [m for m in hub.since(contract.FEED) if m["id"] == first.id]
    assert [m["count"] for m in sent] == [1, 3]  # the same card again, grown
    assert len(sent[-1]["items"]) == 3 and sent[-1]["text"].startswith("Archive 3 emails") and sent[-1]["confidence"] == 0.7
    assert feed.command({"type": "suggestion_reply", "id": first.id, "reply": "accept"}) == (True, "Done.")
    assert cards(hub)[first.id]["status"] == "accepted" and cards(hub)[first.id]["count"] == 3
    assert all(feed.store.tables["mail"]["messages"][rid]["folder"] == "archive" for rid in rids)


def test_the_person_doing_it_themselves_closes_the_card(feed):
    feed, hub = feed
    spam = next(c for c in cards(hub).values() if c["verb"] == "delete")
    rid = spam["item"].partition(":")[2]
    form = urllib.parse.urlencode({"to": "trash"}).encode()
    page = urllib.request.urlopen(urllib.request.Request(feed.server.url(f"/mail/message/{rid}/move"), data=form))
    assert page.status == 200
    assert feed.store.audit[-1]["actor"] == "user"
    assert wait_for(lambda: cards(hub)[spam["id"]]["status"] == "done_by_person")


def test_undo_an_automatic_action(feed):
    feed, hub = feed
    feed.command({"type": "advance", "hours": 1})
    rid = next(m["id"] for m in feed.store.tables["mail"]["messages"].values() if m["folder"] == "inbox")
    with feed.lock:
        s = Suggestion(len(feed.agent.suggestions) + 1, f"mail:{rid}", "archive", {}, 0.95, next(iter(feed.agent.model.props)),
                       "Archive it?", feed.store.clock, auto=True)
        assert api_execute(feed.store, s)
        s.status = "done"
        feed.agent.suggestions[s.id] = s
        feed._publish()
    assert cards(hub)[s.id]["auto"] and cards(hub)[s.id]["status"] == "done"
    shown = next(c for c in cards(hub).values() if c["status"] == "open")
    assert feed.command({"type": "suggestion_reply", "id": shown["id"], "reply": "undo"})[0] is False
    assert feed.command({"type": "suggestion_reply", "id": s.id, "reply": "undo"}) == (True, "Put back.")
    assert feed.store.tables["mail"]["messages"][rid]["folder"] == "inbox"
    assert cards(hub)[s.id]["status"] == "undone"


def test_over_the_websocket(tmp_path):
    hub = Hub(tmp_path)
    runner = FakeRunner(hub, delay=0)
    client = TestClient(create_app(hub, runner, TOKEN, "fake", feed=FakeFeed(hub)))
    assert client.get("/proactive", headers=AUTH).json()["enabled"] is True
    assert client.get("/proactive").status_code == 401
    assert client.get("/tasks", headers=AUTH).json() == []
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.send_json({"type": "resume", "task_id": contract.FEED, "after": 0})
        shown = [ws.receive_json() for _ in range(4)]
        assert [m["type"] for m in shown] == ["suggestion"] * 4 and shown[1]["warning"]
        assert {"seq", "ts", "task_id", "id", "text", "why", "confidence", "auto", "status"} <= set(shown[0])
        ws.send_json({"type": "suggestion_reply", "id": 1, "reply": "accept"})
        update, ack = ws.receive_json(), ws.receive_json()
        assert (update["id"], update["status"], update["seq"]) == (1, "accepted", 5)
        assert ack == {"type": "notice", "ok": True, "text": "Done.", "task_id": contract.FEED}
        ws.send_json({"type": "suggestion_reply", "id": 3, "reply": "undo"})
        assert ws.receive_json()["status"] == "undone" and ws.receive_json()["ok"]
        ws.send_json({"type": "suggestion_reply", "id": 2, "reply": "maybe"})
        assert ws.receive_json()["text"].startswith("Bad message")
        ws.send_json({"type": "advance", "hours": 1})
        assert ws.receive_json()["ok"] is False
    runner.close()


def test_without_a_feed_suggestions_are_off(tmp_path):
    hub = Hub(tmp_path)
    runner = FakeRunner(hub, delay=0)
    client = TestClient(create_app(hub, runner, TOKEN, "real"))
    assert client.get("/proactive", headers=AUTH).json() == {"enabled": False}
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.send_json({"type": "suggestion_reply", "id": 1, "reply": "accept"})
        reply = ws.receive_json()
        assert reply["ok"] is False and "off" in reply["text"]
    runner.close()


def test_a_restart_starts_a_new_feed(tmp_path):
    hub = Hub(tmp_path)
    FakeFeed(hub)
    again = Hub(tmp_path)
    assert again.get(contract.FEED) is None and again.summaries() == []
    FakeFeed(again)
    assert [m["seq"] for m in again.since(contract.FEED)] == [1, 2, 3, 4]


def test_the_fake_feed_plays_a_task_when_a_runner_is_attached(tmp_path):
    hub = Hub(tmp_path)
    runner = FakeRunner(hub, delay=0)
    feed = FakeFeed(hub, runner.submit)
    assert feed.command({"type": "suggestion_reply", "id": 1, "reply": "accept"}) == (True, "Doing it in the browser.")
    running = [m for m in hub.since(contract.FEED) if m["id"] == 1][-1]
    assert running["status"] == "running" and hub.get(running["run_task_id"])
    assert wait_for(lambda: [m for m in hub.since(contract.FEED) if m["id"] == 1][-1]["status"] == "accepted")
    assert hub.get(running["run_task_id"]).status == "done"
    runner.close()


def test_a_reply_answers_only_the_items_the_person_saw(feed):
    feed, hub = feed
    now = feed.store.clock
    with feed.lock:
        prop = next(iter(feed.agent.model.props))
        rids = [m["id"] for m in feed.store.tables["mail"]["messages"].values() if m["folder"] == "inbox"][:3]
        first = feed.agent._offer(f"mail:{rids[0]}", "archive", {}, 0.8, prop, "Archive it?", now)
        feed.agent._offer(f"mail:{rids[1]}", "archive", {}, 0.8, prop, "Archive it?", now, joins=first.id)
        feed._publish()  # the person sees "Archive 2 emails?"
        late = feed.agent._offer(f"mail:{rids[2]}", "archive", {}, 0.8, prop, "Archive it?", now, joins=first.id)
    assert feed.command({"type": "suggestion_reply", "id": first.id, "reply": "accept", "count": 2}) == (True, "Done.")
    folders = [feed.store.tables["mail"]["messages"][rid]["folder"] for rid in rids]
    assert folders == ["archive", "archive", "inbox"]
    assert cards(hub)[late.id]["status"] == "open" and cards(hub)[late.id]["count"] == 1  # a card of its own
