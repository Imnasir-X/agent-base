"""Editing what the agent believes: stable ids, forget, wrong, and belief_reply over the feeds."""
import pytest

from proactive.features import mail_features
from proactive.user_model import UserModel

NOW = "2026-12-01 09:00"
TO = {"to": "accounts@example.com"}


def _feats(subject="Invoice 1"):
    return mail_features({"from_addr": "karim@supplier.example.com", "subject": subject})


def _habit(model, start=0, count=4):
    for i in range(start, start + count):
        model.see(f"mail:{i}", _feats(), NOW)
        model.settle(f"mail:{i}", "forward", TO, NOW)


def test_beliefs_have_stable_ids_and_keep_their_fields(tmp_path):
    model = UserModel()
    _habit(model)
    [belief] = model.beliefs(NOW, ids=True)
    assert model.beliefs(NOW) == [(belief["confidence"], belief["text"])]
    model.save(tmp_path / "m.json")
    assert UserModel.load(tmp_path / "m.json").beliefs(NOW, ids=True) == [belief]


def test_forget_drops_the_evidence_and_it_can_be_learned_again():
    model = UserModel()
    _habit(model)
    ident = model.beliefs(NOW, ids=True)[0]["id"]
    key = model.forget(ident)
    assert key and model.props[key].support == 0 and model.props[key].seen == 0
    assert ident not in [b["id"] for b in model.beliefs(NOW, ids=True)]
    assert model.confidence(model.props[key], NOW) == 0.0
    assert model.forget("nope") is None
    _habit(model, start=10, count=12)
    assert model.confidence(model.props[key], NOW) > 0.5


def test_wrong_switches_a_belief_off_for_good():
    model = UserModel()
    _habit(model)
    ident = model.beliefs(NOW, ids=True)[0]["id"]
    key = model.wrong(ident)
    assert model.props[key].disabled and model.wrong("nope") is None
    _habit(model, start=10)
    assert ident not in [b["id"] for b in model.beliefs(NOW, ids=True)]


def test_belief_reply_over_the_websocket_and_in_the_live_feed(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from server import contract
    from server.app import create_app
    from server.fake import FakeRunner
    from server.feed import ProactiveFeed
    from server.hub import Hub

    hub = Hub(tmp_path)
    runner = FakeRunner(hub, delay=0)
    feed = ProactiveFeed(hub, tmp_path / "proactive.jsonl", poll_s=0.05)
    client = TestClient(create_app(hub, runner, "t", "sandbox", feed=feed))
    try:
        beliefs = client.get("/proactive", headers={"Authorization": "Bearer t"}).json()["beliefs"]
        assert beliefs and all({"id", "confidence", "text"} <= set(b) for b in beliefs)
        open_card = next(m for m in hub.since(contract.FEED) if m["status"] == "open")
        key = feed.agent.suggestions[open_card["id"]].prop
        from proactive.user_model import belief_id
        with client.websocket_connect("/ws?token=t") as ws:
            for reply, text in (("wrong", "Switched off."), ("forget", "Forgotten.")):
                ident = belief_id(key) if reply == "wrong" else beliefs[-1]["id"]
                ws.send_json({"type": "belief_reply", "id": ident, "reply": reply})
                msg = ws.receive_json()
                while msg["type"] != "notice":
                    msg = ws.receive_json()
                assert msg["ok"] and msg["text"] == text and ident not in [b["id"] for b in msg["beliefs"]]
            ws.send_json({"type": "belief_reply", "id": "nope", "reply": "forget"})
            assert ws.receive_json()["text"] == "No such belief."
        assert feed.agent.model.props[key].disabled
        assert [m for m in hub.since(contract.FEED) if m["id"] == open_card["id"]][-1]["status"] == "expired"
        feed.command({"type": "advance", "hours": 6})  # the agent carries on with the edited model
    finally:
        feed.close()
        runner.close()
