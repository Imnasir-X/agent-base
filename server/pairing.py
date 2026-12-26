"""python -m server --phone: one step to use the app from a phone on the same Wi-Fi, encrypted.

The first run makes this laptop's own certificate and a long token in DATA/tls/ and keeps them, so a phone pairs
once: key.pem (an ECDSA key, never sent anywhere), cert.pem (for the laptop's Wi-Fi addresses, its name and
localhost; 397 days) and token. Each start prints a QR code (also saved as DATA/tls/pair.png). Scanned with the
phone's camera it opens the app over https/wss, already signed in:

    https://<wifi address>:<port>/app#token=<token>&pin=<sha256 of the laptop's public key, base64url>

The phone's browser warns once that it does not know the certificate: it is the laptop's own, not one from a public
authority. Check that the fingerprint it shows matches the one printed at start, then continue. The Flutter app
skips the warning by pinning: it accepts this server's certificate only if the SHA-256 of its public key
(SubjectPublicKeyInfo) equals `pin`. On a new network, or near its expiry, the certificate is made again with the
same key, so the pin never changes and a paired phone keeps working; only the browser warns once more.
Delete DATA/tls/ to start over (a new key: phones must pair again).
"""
import base64
import datetime
import hashlib
import ipaddress
import os
import secrets
import socket
from dataclasses import dataclass
from pathlib import Path

DAYS, RENEW_DAYS = 397, 30


@dataclass
class Pair:
    cert: Path
    key: Path
    pin: str  # base64url SHA-256 of the public key: stable for as long as key.pem is kept
    fingerprint: str  # SHA-256 of this certificate, as a browser's certificate viewer shows it
    renewed: bool  # a new certificate was made this start


def addresses(primary: str) -> list[str]:
    """This laptop's IPv4 addresses a phone may use: the outgoing interface first, loopback left out."""
    found = [primary]
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return list(dict.fromkeys(ip for ip in found if ip and not ip.startswith("127.")))


def _private(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    try:
        os.chmod(path, 0o600)  # on Windows the folder's own permissions apply
    except OSError:
        pass


def token(folder: Path, env) -> str:
    """HARNESS_SERVER_TOKEN if set, else the kept one (made once), so a paired phone stays signed in."""
    if env.get("HARNESS_SERVER_TOKEN"):
        return env["HARNESS_SERVER_TOKEN"]
    path = folder / "token"
    if path.exists() and len(path.read_text(encoding="utf-8").strip()) >= 32:
        return path.read_text(encoding="utf-8").strip()
    folder.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(32)
    _private(path, value.encode())
    return value


def ensure(folder: Path, ips: list[str], now: datetime.datetime | None = None) -> Pair:
    """The kept key and a certificate that covers these addresses, made or renewed as needed."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = now or datetime.datetime.now(datetime.timezone.utc)
    folder.mkdir(parents=True, exist_ok=True)
    key_path, cert_path = folder / "key.pem", folder / "cert.pem"
    if key_path.exists():
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    else:
        key = ec.generate_private_key(ec.SECP256R1())
        _private(key_path, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
    wanted = {ipaddress.ip_address(ip) for ip in [*ips, "127.0.0.1"]}
    cert, renewed = None, False
    if cert_path.exists():
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        covered = set(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress))
        fresh = cert.not_valid_after_utc - now > datetime.timedelta(days=RENEW_DAYS)
        same_key = cert.public_key().public_numbers() == key.public_key().public_numbers()
        if not (fresh and same_key and wanted <= covered):
            wanted |= covered if same_key else set()
            cert = None
    if cert is None:
        name = socket.gethostname() or "laptop"
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"agent-base on {name}"[:64])])
        names = [x509.DNSName("localhost"), *[x509.IPAddress(ip) for ip in sorted(wanted, key=str)]]
        if name.replace("-", "").isalnum():
            names += [x509.DNSName(name), x509.DNSName(name + ".local")]
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
                .not_valid_after(now + datetime.timedelta(days=DAYS))
                .add_extension(x509.SubjectAlternativeName(names), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .sign(key, hashes.SHA256()))
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        renewed = True
    spki = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    digest = cert.fingerprint(hashes.SHA256()).hex().upper()
    return Pair(cert_path, key_path, base64.urlsafe_b64encode(hashlib.sha256(spki).digest()).decode(),
                ":".join(digest[i:i + 2] for i in range(0, len(digest), 2)), renewed)


def link(address: str, port: int, token_: str, pin: str) -> str:
    return f"https://{address}:{port}/app#token={token_}&pin={pin}"


def show(url: str, folder: Path, out=print) -> None:
    """The QR code in the terminal, and as DATA/tls/pair.png (it holds the token: it stays on this laptop)."""
    try:
        import io

        import qrcode
    except ImportError:
        out("  (pip install qrcode for a QR code to scan; or type the link above into the phone)")
        return
    code = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_L)
    code.add_data(url)
    code.make(fit=True)
    try:
        code.make_image().save(folder / "pair.png")
    except Exception:
        pass
    text = io.StringIO()
    code.print_ascii(out=text, invert=True)
    out(text.getvalue().rstrip("\n"))
    out(f"  (or open {folder / 'pair.png'} and scan it)")
