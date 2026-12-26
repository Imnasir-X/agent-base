"""--phone: this laptop's own certificate and a kept token, made once; the key pin a paired phone checks never
changes, even when a new network or the expiry makes a new certificate."""
import base64
import datetime
import hashlib
import ssl
from types import SimpleNamespace

import pytest

pytest.importorskip("cryptography")
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from server import pairing
from server.__main__ import network


def _ips(pair):
    cert = x509.load_pem_x509_certificate(pair.cert.read_bytes())
    return {str(ip) for ip in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            .get_values_for_type(x509.IPAddress)}


def test_the_certificate_is_made_once_and_kept(tmp_path):
    first = pairing.ensure(tmp_path, ["192.168.1.5"])
    assert first.renewed and _ips(first) == {"192.168.1.5", "127.0.0.1"}
    again = pairing.ensure(tmp_path, ["192.168.1.5"])
    assert not again.renewed and (again.pin, again.fingerprint) == (first.pin, first.fingerprint)
    ssl.create_default_context().load_cert_chain(first.cert, first.key)  # uvicorn can serve it
    spki = x509.load_pem_x509_certificate(first.cert.read_bytes()).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    assert first.pin == base64.urlsafe_b64encode(hashlib.sha256(spki).digest()).decode()


def test_a_new_network_or_the_expiry_renews_the_certificate_but_never_the_pin(tmp_path):
    first = pairing.ensure(tmp_path, ["192.168.1.5"])
    moved = pairing.ensure(tmp_path, ["10.0.0.7"])  # another Wi-Fi
    assert moved.renewed and moved.pin == first.pin and moved.fingerprint != first.fingerprint
    assert _ips(moved) == {"192.168.1.5", "10.0.0.7", "127.0.0.1"}  # the old address still works
    later = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=pairing.DAYS - 10)
    renewed = pairing.ensure(tmp_path, ["10.0.0.7"], now=later)
    assert renewed.renewed and renewed.pin == first.pin
    (tmp_path / "key.pem").unlink()  # starting over: a new key, phones pair again
    assert pairing.ensure(tmp_path, ["10.0.0.7"]).pin != first.pin


def test_the_token_is_kept_unless_one_is_set(tmp_path):
    made = pairing.token(tmp_path, {})
    assert len(made) >= 32 and pairing.token(tmp_path, {}) == made
    assert pairing.token(tmp_path, {"HARNESS_SERVER_TOKEN": "x" * 40}) == "x" * 40


def test_the_link_and_qr_code(tmp_path):
    url = pairing.link("192.168.1.5", 8765, "tok", "pin=")
    assert url == "https://192.168.1.5:8765/app#token=tok&pin=pin="
    printed = []
    pairing.show(url, tmp_path, out=printed.append)
    assert (tmp_path / "pair.png").exists() and len(printed[0].splitlines()) > 10


def test_phone_mode_is_lan_with_tls_so_no_plain_text_warning(tmp_path):
    args = SimpleNamespace(lan=True, host="127.0.0.1", tls=("cert.pem", "key.pem"))
    host, token, warnings = network(args, {"HARNESS_SERVER_TOKEN": pairing.token(tmp_path, {})})
    assert host == "0.0.0.0" and not any("plain text" in w for w in warnings)


def test_addresses_leave_out_loopback():
    assert "127.0.0.1" not in pairing.addresses("127.0.0.1")
    assert pairing.addresses("192.168.1.5")[0] == "192.168.1.5"
