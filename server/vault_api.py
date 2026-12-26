"""The vault over HTTP, for the app's "Accounts and vault" page: names, sites and last use, never a value.

GET    /vault         {"available", "store", "can_add", "why_not", "plain_file", "secrets": [{"name", "hosts",
                      "last_used", "source": "store" | "environment" | "file", "removable"}]}
POST   /vault         {"name", "hosts": [...], "value"} -> the saved entry, without its value. Only from this computer
                      or over --tls (https): a password must not cross the Wi-Fi in plain text. 403 otherwise.
DELETE /vault/{name}  removes one secret of the OS store. Environment and secrets.json entries are changed where
                      they live (403).
No value is ever logged, returned or echoed in an error: the body is read by hand, not by a model whose validation
errors would repeat what was sent. In --fake mode an in-memory FakeStore with sample entries stands in.
"""
import json
import os
import re

from fastapi import Header, HTTPException, Request

import config

NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,39}$")
HOST = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")
LOCAL = ("127.0.0.1", "::1", "localhost")
MAX_VALUE, MAX_HOSTS = 512, 10


class FakeStore:
    """--fake mode: sample entries, nothing touches the real store."""

    def __init__(self):
        self.items = {"SHOP_PASSWORD": ("x", ["shop.example.com"]), "MAIL_USER": ("x", ["mail.example.com"])}
        self.last = {"SHOP_PASSWORD": "2026-12-24 18:05"}

    def available(self):
        return True

    def names(self):
        return sorted(self.items)

    def get(self, name):
        return self.items.get(name)

    def put(self, name, value, hosts):
        self.items[name] = (value, list(hosts))

    def remove(self, name):
        return self.items.pop(name, None) is not None

    def used(self):
        return dict(self.last)


def _others() -> list[dict]:
    """Secrets that live outside the OS store: VAULT_<NAME> variables and the plain secrets.json."""
    out = [{"name": key[6:-8], "hosts": [h.strip().lower() for h in os.environ[key].split(",") if h.strip()],
            "source": "environment"} for key in sorted(os.environ)
           if key.startswith("VAULT_") and key.endswith("_DOMAINS") and os.environ.get(key[:-8])]
    path = config.ROOT / "secrets.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        data = {}
    out += [{"name": n, "hosts": list((v or {}).get("domains") or []), "source": "file"} for n, v in sorted(data.items())
            if isinstance(v, dict)]
    return out


def _can_add(request: Request) -> tuple[bool, str]:
    if request.url.scheme == "https" or (request.client and request.client.host in LOCAL):
        return True, ""
    return False, "Adding a password from another device needs the server started with --tls, so it does not cross the Wi-Fi in plain text."


def _store_label() -> str:
    import platform
    return {"Windows": "Windows Credential Manager", "Darwin": "macOS Keychain"}.get(platform.system(), "the system keyring")


def mount(app, check, store) -> None:
    @app.get("/vault")
    def vault_list(request: Request, authorization: str | None = Header(default=None)):
        check(authorization)
        can, why = _can_add(request)
        last = store.used() if store.available() else {}
        own = [{"name": n, "hosts": (store.get(n) or ("", []))[1], "source": "store"} for n in store.names()] \
            if store.available() else []
        rows = [{**row, "last_used": last.get(row["name"], ""), "removable": row["source"] == "store"} for row in own + _others()]
        return {"available": store.available(), "store": _store_label(), "can_add": can and store.available(),
                "why_not": why if store.available() else "No password store on this computer: pip install keyring.",
                "plain_file": (config.ROOT / "secrets.json").exists(), "secrets": rows}

    @app.post("/vault")
    async def vault_add(request: Request, authorization: str | None = Header(default=None)):
        check(authorization)
        can, why = _can_add(request)
        if not can:
            raise HTTPException(403, why)
        if not store.available():
            raise HTTPException(503, "No password store on this computer: pip install keyring.")
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "Send JSON: name, hosts and value.") from None
        body = body if isinstance(body, dict) else {}
        name, value = str(body.get("name") or "").strip().upper(), str(body.get("value") or "")
        hosts = body.get("hosts") if isinstance(body.get("hosts"), list) else str(body.get("hosts") or "").split(",")
        hosts = [str(h).strip().lower() for h in hosts if str(h).strip()]
        if not NAME.match(name):
            raise HTTPException(400, "The name is 2 to 40 capital letters, digits or _, starting with a letter, like SHOP_PASSWORD.")
        if not hosts or len(hosts) > MAX_HOSTS or not all(HOST.match(h) for h in hosts):
            raise HTTPException(400, f"Give 1 to {MAX_HOSTS} sites as plain host names, like shop.example.com.")
        if not 0 < len(value) <= MAX_VALUE:
            raise HTTPException(400, f"The value is 1 to {MAX_VALUE} characters.")
        store.put(name, value, hosts)
        return {"name": name, "hosts": hosts, "source": "store", "last_used": "", "removable": True}

    @app.delete("/vault/{name}")
    def vault_remove(name: str, authorization: str | None = Header(default=None)):
        check(authorization)
        if not store.available() or name not in store.names():
            if any(row["name"] == name for row in _others()):
                raise HTTPException(403, "This one lives in an environment variable or secrets.json: change it there.")
            raise HTTPException(404, "No such secret.")
        store.remove(name)
        return {"removed": name}
