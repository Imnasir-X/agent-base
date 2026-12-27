"""The vault page's API: names, sites and last use, never a value; adding only from this computer or over https;
and the status line never shows what you told the agent (a one-time code it types)."""
from types import SimpleNamespace

import keyring
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

import logger
import model_gemini
import vault
import vault_store
from server.app import create_app
from server.fake import FakeRunner
from server.hub import Hub
from server.runner import Translator
from tests.test_vault_store import Memory

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
VALUE = "Hunter2-very-secret"


@pytest.fixture
def server(monkeypatch, tmp_path):
    before = keyring.get_keyring()
    keyring.set_keyring(Memory())
    for module in (vault, vault_store):
        monkeypatch.setattr(module.config, "ROOT", tmp_path)
    monkeypatch.setattr(vault_store.config, "RUN_DIR", tmp_path / "runs")
    hub = Hub(tmp_path / "data")
    runner = FakeRunner(hub, delay=0)
    app = create_app(hub, runner, TOKEN, "real")
    yield (lambda host="127.0.0.1", https=False: TestClient(app, client=(host, 5000),
                                                             base_url="https://testserver" if https else "http://testserver"))
    runner.close()
    keyring.set_keyring(before)


def test_a_login_added_on_the_laptop_is_listed_without_its_value_and_can_be_removed(server):
    client = server()
    saved = client.post("/vault", headers=AUTH, json={"name": "shop_password", "hosts": "Shop.example.com, admin.example.com",
                                                      "value": VALUE})
    assert saved.status_code == 200 and VALUE not in saved.text
    assert saved.json()["name"] == "SHOP_PASSWORD"
    assert vault.lookup("SHOP_PASSWORD", "shop.example.com") == VALUE

    vault_store.mark_used("SHOP_PASSWORD")
    listed = client.get("/vault", headers=AUTH)
    assert VALUE not in listed.text
    body = listed.json()
    assert body["can_add"] and body["available"] and not body["plain_file"]
    row = body["secrets"][0]
    assert row["hosts"] == ["shop.example.com", "admin.example.com"] and row["removable"] and row["last_used"]

    assert client.delete("/vault/SHOP_PASSWORD", headers=AUTH).json() == {"removed": "SHOP_PASSWORD"}
    assert client.get("/vault", headers=AUTH).json()["secrets"] == [] and vault_store.used() == {}


def test_a_password_never_crosses_the_wifi_in_plain_text(server):
    phone = server(host="192.168.1.20")
    refused = phone.post("/vault", headers=AUTH, json={"name": "SHOP_PASSWORD", "hosts": ["shop.example.com"], "value": VALUE})
    assert refused.status_code == 403 and "--tls" in refused.json()["detail"]
    assert vault_store.names() == []
    listed = phone.get("/vault", headers=AUTH).json()
    assert not listed["can_add"] and "--tls" in listed["why_not"]  # the page says why, and lists what is saved
    over_tls = server(host="192.168.1.20", https=True)
    assert over_tls.post("/vault", headers=AUTH, json={"name": "SHOP_PASSWORD", "hosts": ["shop.example.com"],
                                                       "value": VALUE}).status_code == 200


def test_bad_input_is_refused_without_echoing_the_value(server):
    client = server()
    for body in ({"name": "1bad", "hosts": ["shop.example.com"], "value": VALUE},
                 {"name": "SHOP", "hosts": ["https://shop.example.com/login"], "value": VALUE},
                 {"name": "SHOP", "hosts": [], "value": VALUE},
                 {"name": "SHOP", "hosts": ["shop.example.com"], "value": ""}):
        answer = client.post("/vault", headers=AUTH, json=body)
        assert answer.status_code == 400 and VALUE not in answer.text
    assert client.post("/vault", json={"name": "SHOP", "hosts": ["a.com"], "value": VALUE}).status_code == 401
    assert client.get("/vault").status_code == 401


def test_logins_kept_elsewhere_are_listed_but_changed_where_they_live(server, monkeypatch, tmp_path):
    import json
    monkeypatch.setenv("VAULT_MAIL_PASSWORD", VALUE)
    monkeypatch.setenv("VAULT_MAIL_PASSWORD_DOMAINS", "mail.example.com")
    (tmp_path / "secrets.json").write_text(json.dumps({"OLD": {"value": VALUE, "domains": ["old.example.com"]}}))
    client = server()
    listed = client.get("/vault", headers=AUTH)
    assert VALUE not in listed.text and listed.json()["plain_file"]
    assert listed.json()["secrets"] == [
        {"name": "MAIL_PASSWORD", "hosts": ["mail.example.com"], "source": "environment", "last_used": "", "removable": False},
        {"name": "OLD", "hosts": ["old.example.com"], "source": "file", "last_used": "", "removable": False}]
    assert client.delete("/vault/MAIL_PASSWORD", headers=AUTH).status_code == 403
    assert client.delete("/vault/NOPE", headers=AUTH).status_code == 404


def test_the_fake_server_shows_sample_logins_for_app_building(tmp_path):
    hub = Hub(tmp_path)
    runner = FakeRunner(hub, delay=0)
    client = TestClient(create_app(hub, runner, TOKEN, "fake"), client=("127.0.0.1", 5000))
    names = [row["name"] for row in client.get("/vault", headers=AUTH).json()["secrets"]]
    assert "SHOP_PASSWORD" in names
    client.post("/vault", headers=AUTH, json={"name": "NEW_ONE", "hosts": ["x.example.com"], "value": "v"})
    assert "NEW_ONE" in [row["name"] for row in client.get("/vault", headers=AUTH).json()["secrets"]]
    runner.close()


def test_the_model_is_told_which_saved_logins_fit_this_site(server):
    vault_store.put("SHOP_PASSWORD", VALUE, ["shop.example.com"])
    vault_store.put("MAIL_PASSWORD", VALUE, ["mail.example.com"])
    observation = SimpleNamespace(url="https://shop.example.com/login", elements=[], text="", state={}, hints={})
    prompt = model_gemini._prompt(observation, SimpleNamespace(task="t", subgoal="", completed=[], last_failure=None, hints={}))
    assert '"saved_logins": ["SHOP_PASSWORD"]' in prompt and "MAIL_PASSWORD" not in prompt and VALUE not in prompt
    assert "fill_secret" in prompt


def test_the_model_may_ask_and_sees_every_answer():  # a real run: without ask_user it put its question in done
    observation = SimpleNamespace(url="http://127.0.0.1/mail", elements=[], text="", state={}, hints={})
    asked = [{"type": "ask_user", "params": {"question": "What should the reply say?", "answer": "Payment goes out Monday."}}]
    filler = [{"type": "click_element", "params": {"id": i}} for i in range(5)]  # pushed out of last_3_actions
    state = SimpleNamespace(task="Reply to Karim", subgoal="", completed=asked + filler, last_failure=None, hints={})
    prompt = model_gemini._prompt(observation, state)
    assert "ask_user" in prompt and "never put a question in done" in prompt
    assert '"answers": [{"question": "What should the reply say?", "answer": "Payment goes out Monday."}]' in prompt


def test_the_status_line_hides_a_code_you_gave_the_agent(tmp_path):
    hub = Hub(tmp_path)
    record = hub.create("Log in to the shop")
    translator = Translator(hub, record.id, page=None, pending={})
    logger.remember("482913")
    try:
        translator._intent({"actions": [{"type": "type", "params": {"text": "482913"}}]}, 1)
        translator._intent({"actions": [{"type": "type", "params": {"text": "laptop stand"}}]}, 2)
    finally:
        logger._HELD.remove("482913")
    lines = [m["text"] for m in hub.events[record.id] if m["type"] == "status"]
    assert lines == ["Typing your answer", "Typing 'laptop stand'"]
    assert "482913" not in (tmp_path / "tasks" / f"{record.id}.jsonl").read_text(encoding="utf-8")
