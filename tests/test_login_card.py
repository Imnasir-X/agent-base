"""The login card: a login page with nothing in the vault asks in the chat; the filled card goes into the vault for that
site and only a "saved" answer goes on; the next task finds it and is not asked; a password never crosses plain Wi-Fi."""
import asyncio
import queue
import threading
from types import SimpleNamespace

import keyring
import pytest

pytest.importorskip("fastapi")

import handoff_rules
from episode import WAITING
import logger
import vault
import vault_store
from server import contract, login_card, ws
from server.hub import Hub
from server.runner import RealRunner, Translator
from tests.test_vault_store import Memory

PASSWORD = "Bd-jobs-pass-77"


@pytest.fixture
def ring(monkeypatch, tmp_path):
    before = keyring.get_keyring()
    keyring.set_keyring(Memory())
    for module in (vault, vault_store):
        monkeypatch.setattr(module.config, "ROOT", tmp_path)
    yield
    keyring.set_keyring(before)
    for value in ("me@example.com", PASSWORD):
        if value in logger._HELD:
            logger._HELD.remove(value)


def test_names_and_sites_follow_the_page(ring):
    assert login_card.names("www.bdjobs.com") == ("BDJOBS_USER", "BDJOBS_PASSWORD")
    assert login_card.sites("www.bdjobs.com") == ["bdjobs.com", "www.bdjobs.com"]
    assert login_card.names("123.example.com")[0] == "SITE_123_USER"
    vault_store.put("BDJOBS_PASSWORD", "other", ["bdjobs.example.net"])  # the short name belongs to another site
    assert login_card.names("www.bdjobs.com") == ("BDJOBS_COM_USER", "BDJOBS_COM_PASSWORD")


def _wall(host):
    return SimpleNamespace(state={"login": True}, url=f"https://{host}/login")


def test_a_saved_card_means_the_next_task_is_not_asked(ring):
    state = SimpleNamespace(handoffs={})
    assert handoff_rules.needed(_wall("www.bdjobs.com"), state)["blocker"] == "login"
    login_card.save("www.bdjobs.com", " me@example.com ", PASSWORD)
    assert handoff_rules.needed(_wall("www.bdjobs.com"), state) is None
    assert handoff_rules.needed(_wall("bdjobs.com"), state) is None  # the www twin too
    assert vault.lookup("BDJOBS_USER", "www.bdjobs.com") == "me@example.com"
    assert vault.names_for("www.bdjobs.com") == ["BDJOBS_PASSWORD", "BDJOBS_USER"]
    assert logger.scrub(f"typed {PASSWORD}") == "typed ***"
    with pytest.raises(ValueError):
        login_card.save("www.bdjobs.com", "me@example.com", "")


def test_the_question_becomes_a_card_with_names_never_values(ring, tmp_path):
    hub = Hub(tmp_path)
    record = hub.create("Apply to React jobs on bdjobs")
    pending = {}
    translator = Translator(hub, record.id, page=None, pending=pending)
    translator._handoff({"blocker": "login", "host": "www.bdjobs.com", "question": "Please log in to www.bdjobs.com"}, 3)
    translator._status({"status": WAITING, "reason": "waiting_user"}, 4)
    card = hub.events[record.id][-1]
    assert card["type"] == "question" and card["login"] == {"host": "www.bdjobs.com", "user": "BDJOBS_USER",
                                                            "password": "BDJOBS_PASSWORD"}
    assert pending == {"kind": "question", "id": "q4", "login": "www.bdjobs.com"}
    translator._handoff({"blocker": "captcha", "question": "Solve the CAPTCHA"}, 5)  # any other question stays plain
    translator._status({"status": WAITING, "reason": "waiting_user"}, 6)
    assert "login" not in hub.events[record.id][-1]


def test_the_runner_saves_the_login_and_passes_on_only_saved(ring, tmp_path):
    hub = Hub(tmp_path)
    record = hub.create("Apply to React jobs on bdjobs")
    inbox = queue.Queue()
    runner = SimpleNamespace(lock=threading.Lock(), hub=hub, cancelled=set(), active={
        "task_id": record.id, "inbox": inbox, "episode": None,
        "pending": {"kind": "question", "id": "q4", "login": "www.bdjobs.com"}})
    login = {"type": "login", "task_id": record.id, "question_id": "q4", "username": "me@example.com", "password": PASSWORD}
    assert RealRunner.command(runner, {**login, "question_id": "q9"}) == "Nothing is waiting for that question now."
    assert RealRunner.command(runner, login) is None
    assert inbox.get_nowait() == {"type": "answer", "task_id": record.id, "question_id": "q4",
                                  "text": "Saved a login for www.bdjobs.com"}
    assert vault.lookup("BDJOBS_PASSWORD", "www.bdjobs.com") == PASSWORD
    assert hub.events[record.id][-1]["text"] == "Saved your login for www.bdjobs.com in the vault. Signing in."
    assert PASSWORD not in (tmp_path / "tasks" / f"{record.id}.jsonl").read_text(encoding="utf-8")
    runner.active["pending"] = {"kind": "question", "id": "q5"}  # a plain question takes no password
    assert RealRunner.command(runner, {**login, "question_id": "q5"}) == "That question is not a login."


def test_a_password_from_another_device_on_plain_http_is_refused_before_the_runner(ring):
    called, outbox = [], asyncio.Queue()
    hub = SimpleNamespace(get=lambda task_id: True)
    runner = SimpleNamespace(command=lambda msg: called.append(msg))
    raw = {"type": "login", "task_id": "t1", "question_id": "q1", "username": "me", "password": PASSWORD}
    asyncio.run(ws.handle(raw, outbox, hub, runner, secure=False))
    reply = outbox.get_nowait()
    assert reply["text"] == login_card.REFUSED and not reply["ok"] and called == []
    phone = SimpleNamespace(url=SimpleNamespace(scheme="ws"), client=SimpleNamespace(host="192.168.1.20"))
    laptop = SimpleNamespace(url=SimpleNamespace(scheme="ws"), client=SimpleNamespace(host="127.0.0.1"))
    tls = SimpleNamespace(url=SimpleNamespace(scheme="wss"), client=SimpleNamespace(host="192.168.1.20"))
    assert not login_card.secure(phone) and login_card.secure(laptop) and login_card.secure(tls)
    bad = contract.INBOUND.validate_python  # an empty password is not a login
    with pytest.raises(Exception):
        bad({**raw, "password": ""})
