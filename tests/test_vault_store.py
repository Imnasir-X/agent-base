"""Secrets in the OS store (Windows Credential Manager): saved with their hosts, read by the vault before the
plain-text file, moved out of secrets.json, and never listed with their values."""
import json

import keyring
import pytest
from keyring.backend import KeyringBackend

import vault
import vault_store


class Memory(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.items = {}

    def get_password(self, service, username):
        return self.items.get((service, username))

    def set_password(self, service, username, password):
        self.items[(service, username)] = password

    def delete_password(self, service, username):
        self.items.pop((service, username))


@pytest.fixture
def store(monkeypatch, tmp_path):
    before = keyring.get_keyring()
    ring = Memory()
    keyring.set_keyring(ring)
    monkeypatch.setattr(vault.config, "ROOT", tmp_path)
    monkeypatch.setattr(vault_store.config, "ROOT", tmp_path)
    yield ring
    keyring.set_keyring(before)


def test_a_saved_secret_is_typed_only_on_its_hosts(store):
    vault_store.put("SHOP_PASSWORD", "hunter2", ["shop.example.com", " Admin.Example.com "])
    assert vault.lookup("SHOP_PASSWORD", "admin.example.com") == "hunter2"
    with pytest.raises(KeyError):
        vault.lookup("SHOP_PASSWORD", "evil.example.net")
    assert vault.has_login("shop.example.com") and not vault.has_login("other.example.com")
    assert vault_store.names() == ["SHOP_PASSWORD"]
    assert "hunter2" not in store.items[("agent-base", "__names__")]  # the index holds names only


def test_the_store_comes_before_the_plain_file(store, tmp_path):
    (tmp_path / "secrets.json").write_text(json.dumps({"MAIL": {"value": "old", "domains": ["mail.example.com"]}}))
    vault_store.put("MAIL", "new", ["mail.example.com"])
    assert vault.lookup("MAIL", "mail.example.com") == "new"


def test_import_moves_the_file_in_and_deletes_it(store, tmp_path, capsys):
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps({"A": {"value": "1", "domains": ["a.example.com"]}, "B": {"value": "2", "domains": ["b.example.com"]}}))
    assert vault_store.main(["import"]) == 0
    assert not path.exists() and vault_store.names() == ["A", "B"]
    assert vault.lookup("B", "b.example.com") == "2"
    assert vault_store.main(["list"]) == 0
    shown = capsys.readouterr().out
    assert "A: a.example.com" in shown and "1" not in shown.replace("A: a.example.com", "")


def test_add_asks_for_the_value_and_remove_forgets_it(store, monkeypatch):
    monkeypatch.setattr(vault_store.getpass, "getpass", lambda prompt: "s3cret")
    assert vault_store.main(["add", "OTP_APP", "--hosts", "login.example.com"]) == 0
    assert vault_store.get("OTP_APP") == ("s3cret", ["login.example.com"])
    assert vault_store.remove("OTP_APP") and vault_store.names() == [] and vault_store.get("OTP_APP") is None
    with pytest.raises(ValueError):
        vault_store.put("NO_HOSTS", "x", [])


def test_without_a_store_the_vault_still_works_from_the_file(monkeypatch, tmp_path):
    from keyring.backends import fail
    before = keyring.get_keyring()
    keyring.set_keyring(fail.Keyring())
    try:
        monkeypatch.setattr(vault.config, "ROOT", tmp_path)
        (tmp_path / "secrets.json").write_text(json.dumps({"K": {"value": "v", "domains": ["k.example.com"]}}))
        assert not vault_store.available() and vault.lookup("K", "k.example.com") == "v"
        assert vault_store.main(["list"]) == 1
    finally:
        keyring.set_keyring(before)
