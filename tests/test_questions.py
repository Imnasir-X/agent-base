"""Habit questions: when the agent asks, what each answer does, and how the app and the simulator answer."""
import random

import pytest

from proactive import gate, questions, simulate
from proactive.features import mail_features, order_features
from proactive.user_model import UserModel

NOW = "2026-12-01 09:00"
LATER = "2026-12-01 12:00"
SENDER = "news@weekly.example.com"


def order(i: int, returning: bool) -> dict:
    return order_features({"status": "paid", "total": 3000, "items": [{"qty": 1}], "date": "2026-12-01"}, NOW, returning)


def learned(did=lambda i: i % 2 == 0, n=8, returning=lambda i: i % 2 == 0) -> UserModel:
    """Paid orders: the person was there for each, and shipped those `did` picks."""
    model = UserModel()
    for i in range(n):
        model.see(f"shop:{i}", order(i, returning(i)), NOW)
        if did(i):
            model.settle(f"shop:{i}", "set_status", {"to": "shipped"}, NOW)
        model.active(NOW)
    return model


def ask(model, now=LATER, **context):
    return questions.choose(model, gate.Context(now, **context), gate.PERMISSIONS, set())


def question(model):
    prop = ask(model)
    prop.asked = LATER
    return questions.build(1, prop, LATER)


def test_asks_only_in_the_uncertain_zone():
    assert ask(learned(returning=lambda i: False)).condition == {"status": "paid"}
    assert ask(learned(did=lambda i: True)) is None  # sure
    assert ask(learned(did=lambda i: i == 0)) is None  # as good as never
    assert ask(learned(n=3)) is None  # too little seen to matter
    assert "do you mark it shipped?" in question(learned()).text


def test_never_about_replies():
    model = UserModel()
    for i in range(8):
        model.see(f"mail:{i}", mail_features({"from_addr": SENDER, "subject": "Hello"}), NOW)
        if i % 2:
            model.settle(f"mail:{i}", "reply", {}, NOW)
        model.active(NOW)
    assert ask(model) is None


def test_at_most_one_a_day_and_not_while_busy():
    model = learned()
    assert ask(model, last_active="2026-12-01 11:55") is None
    assert ask(model, shown_today=gate.DAILY_BUDGET) is None
    question(model)
    assert ask(model, "2026-12-01 20:00") is None


def test_the_options_split_successes_from_failures():
    model = learned()
    q = question(model)
    assert questions.answer(model, q, "sometimes", LATER) and q.status == "open" and q.text.startswith("What decides it?")
    assert q.features["feature1"] == {"repeat": True}
    assert dict(q.options)["feature1"] == "only for returning customers" and q.options[-1] == ("other", "Something else")
    assert questions.splits([({"repeat": i % 2 == 0}, i < 4) for i in range(8)], {}) == []  # nothing tells them apart


def test_always():
    model = learned()
    q = question(model)
    before = model.predict(order(0, False), LATER)[0]
    assert questions.answer(model, q, "always", LATER) and q.status == "answered"
    p, prop = model.predict(order(0, False), LATER)
    assert p > 0.85 > before and prop.accepts < gate.AUTO_ACCEPTS  # calibration still holds it back
    assert "You told me: always." in str(model.beliefs(LATER))
    assert not questions.answer(model, q, "never", LATER)  # closed


def test_always_is_withdrawn_when_they_do_otherwise():
    model = learned()
    q = question(model)
    questions.answer(model, q, "always", LATER)
    model.see("shop:99", order(99, False), LATER)
    model.settle("shop:99", "set_status", {"to": "overdue"}, LATER)
    assert not model.props[q.prop].told


def test_never():
    model = learned()
    q = question(model)
    questions.answer(model, q, "never", LATER)
    assert model.predict(order(0, True), LATER) == (0.0, None) and "You told me: never." in str(model.beliefs(LATER))


def test_a_feature_replaces_the_broad_belief(tmp_path):
    model = learned()
    q = question(model)
    questions.answer(model, q, "sometimes", LATER)
    assert questions.answer(model, q, "feature1", LATER)
    assert model.predict(order(0, False), LATER) == (0.0, None)
    p, prop = model.predict(order(0, True), LATER)
    assert p > 0.85 and prop.condition == {"status": "paid", "repeat": True}
    model.save(tmp_path / "model.json")
    again = UserModel.load(tmp_path / "model.json")
    assert again.predict(order(0, False), LATER) == (0.0, None) and again.history == model.history
    assert any("You told me: only for returning customers." in text for _, text in again.beliefs(LATER))


def test_something_else_raises_the_bar():
    model = learned(did=lambda i: i < 6, returning=lambda i: False)
    feats = order(0, False)
    assert model.predict(feats, LATER)[0] > 0.45
    q = question(model)
    questions.answer(model, q, "sometimes", LATER)  # nothing to offer: it is taken as "something else"
    assert q.status == "answered" and model.props[q.prop].doubted
    assert model.predict(feats, LATER) == (0.0, None)


def test_not_sure_waits_two_weeks():
    model = learned(returning=lambda i: False)
    q = question(model)
    before = model.predict(order(0, False), LATER)
    questions.answer(model, q, "not_sure", LATER)
    assert model.predict(order(0, False), LATER) == before
    assert ask(model, "2026-12-14 12:00") is None and ask(model, "2026-12-16 12:00") is not None


def test_the_simulated_person_answers_from_the_record():
    model = learned()
    q = question(model)
    state = {"doubt": random.Random(0)}
    for i in range(8):
        simulate._remember(state, f"shop:{i}", order(i, i % 2 == 0), ("set_status", {"to": "shipped"}) if i % 2 == 0 else None)
    answers = [simulate._self_answer(q, state) for _ in range(1000)]
    assert set(answers) == {"sometimes", "not_sure"} and 0.07 < answers.count("not_sure") / 1000 < 0.13
    questions.answer(model, q, "sometimes", LATER)
    assert simulate._self_answer(q, state) == "feature1"


def test_a_run_asks_and_counts_the_questions(tmp_path):
    result = simulate.run("gate", 0, tmp_path / "run.jsonl")
    assert result["questions"] > 0 and result["unsafe"] == 0
    assert result["interruptions_per_day"] == round((result["suggestions"] + result["questions"]) / simulate.DAYS, 2)


def test_question_card_and_reply_over_the_websocket(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from server import contract
    from server.app import create_app
    from server.fake import FakeRunner
    from server.feed import ProactiveFeed
    from server.hub import Hub

    hub = Hub(tmp_path)
    feed = ProactiveFeed(hub, tmp_path / "log.jsonl", warm_days=0, poll_s=0.05)
    try:
        with feed.lock:
            feed.agent.model = learned()
            feed.store.clock = LATER
            feed.agent.last_active = ""
            feed.agent._ask(LATER)
            feed._publish()
        card = [m for m in hub.since(contract.FEED) if m.get("kind") == "question"][-1]
        assert card["status"] == "open" and card["belief"] and [o["id"] for o in card["options"]][0] == "always"
        client = TestClient(create_app(hub, FakeRunner(hub, delay=0), "t", "sandbox", feed=feed))
        with client.websocket_connect("/ws?token=t") as ws:
            def reply(option):
                ws.send_json({"type": "question_reply", "id": card["id"], "option": option})
                while True:
                    msg = ws.receive_json()
                    if msg["type"] == "notice":
                        return msg["ok"], msg["text"]
            assert reply("nonsense") == (False, "That is not one of the options.")
            assert reply("sometimes") == (True, "One more: what decides it?")
            assert reply("feature1") == (True, "Thanks, noted.")
            assert reply("always") == (False, "That question is already answered.")
        assert [m for m in hub.since(contract.FEED) if m["id"] == card["id"]][-1]["status"] == "answered"
    finally:
        feed.close()
