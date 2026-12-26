"""The server listens on this computer only unless asked; on the network the token must be long, and plain HTTP warns."""
from types import SimpleNamespace

import pytest

from server.__main__ import MIN_LAN_TOKEN, network


def args(host="127.0.0.1", lan=False, tls=None):
    return SimpleNamespace(host=host, lan=lan, tls=tls)


def test_by_default_only_this_computer_can_connect():
    host, token, warnings = network(args(), {})
    assert host == "127.0.0.1" and len(token) >= MIN_LAN_TOKEN and warnings == []
    assert network(args(), {"HARNESS_SERVER_TOKEN": "short"})[1] == "short"  # a short token is fine on this computer only


def test_lan_opens_it_and_warns():
    host, _, warnings = network(args(lan=True), {})
    assert host == "0.0.0.0" and any("anyone on this Wi-Fi" in w for w in warnings) and any("plain text" in w for w in warnings)
    _, _, with_tls = network(args(lan=True, tls=["c.pem", "k.pem"]), {})
    assert not any("plain text" in w for w in with_tls)
    assert network(args(host="0.0.0.0"), {})[0] == "0.0.0.0"  # an explicit network address counts as --lan


def test_lan_refuses_a_short_token():
    with pytest.raises(SystemExit):
        network(args(lan=True), {"HARNESS_SERVER_TOKEN": "tok"})
    assert network(args(lan=True), {"HARNESS_SERVER_TOKEN": "x" * MIN_LAN_TOKEN})[1] == "x" * MIN_LAN_TOKEN
