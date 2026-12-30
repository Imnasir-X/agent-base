"""Secret lookup. The model names a secret. This module supplies the value.

Each secret has an allowed host list. A page on any other host gets nothing,
and neither does an iframe from another host inside an allowed page.
Values come from VAULT_<NAME> environment variables, then the OS store (vault_store.py: Windows Credential
Manager), then secrets.json, which is plain text and warned about.
The value is remembered only so logs can be scrubbed. It is never returned
in an error string.
"""
import json
import os
import sys
from urllib.parse import urlparse

import config
import vault_store
from logger import remember_secret


def _host_ok(host: str, domains) -> bool:
    host = (host or "").lower()
    allowed = [str(item).lower() for item in domains or []]
    return bool(host) and host in allowed


def _parse(raw):
    if isinstance(raw, dict):
        return str(raw.get("value") or ""), list(raw.get("domains") or [])
    return "", []


def _load(name: str):
    env = os.environ.get(f"VAULT_{name}")
    if env:
        domains = os.environ.get(f"VAULT_{name}_DOMAINS", "")
        return env, [item.strip() for item in domains.split(",") if item.strip()]
    stored = vault_store.get(name)  # the OS store (Windows Credential Manager)
    if stored:
        return stored
    path = config.ROOT / "secrets.json"
    if path.exists():
        _plain_warning()
        data = json.loads(path.read_text(encoding="utf-8"))
        if name in data and data[name]:
            return _parse(data[name])
    raise KeyError(name)


_warned = False


def _plain_warning() -> None:
    global _warned
    if not _warned:
        _warned = True
        print("Warning: secrets.json is plain text. Move it into the secure store: python -m vault_store import",
              file=sys.stderr)


def names_for(host: str) -> list[str]:
    """The names (never the values) of the secrets that may be typed on this host, for the model's fill_secret."""
    names = {key[len("VAULT_"):-len("_DOMAINS")] for key in os.environ
             if key.startswith("VAULT_") and key.endswith("_DOMAINS")}
    names |= set(vault_store.names())
    path = config.ROOT / "secrets.json"
    if path.exists():
        names |= set(json.loads(path.read_text(encoding="utf-8")))
    allowed = []
    for name in sorted(names):
        try:
            lookup(name, host)
            allowed.append(name)
        except KeyError:
            continue
    return allowed


def has_login(host: str) -> bool:
    """True when some stored secret (environment, OS store or secrets.json) may be used on this host."""
    return bool(names_for(host))


def lookup(name: str, host: str) -> str:
    value, domains = _load(name)
    if not value or not _host_ok(host, domains):
        raise KeyError(name)
    return value


def _mark(page, eid) -> None:
    from actions import locate
    try:
        locate(page, eid).evaluate(
            "el => el.setAttribute('data-agent-secret','1')"
        )
    except Exception:
        return


NOT_SAVED = ("no_saved_secret: no saved login by that name may be used here (saved_logins lists the names). If the task or the "
             "page itself gives the value, use type with that text; if not, ask the person. The field is still empty.")


def fill_secret(page, params):
    from actions import Action, ActionResult, execute_turn, frame_of
    name = str(params.get("secret_name") or "")
    try:
        text = lookup(name, (urlparse(page.url).hostname or "").lower())
        frame = frame_of(page, params.get("id"))
        if frame != page.main_frame:  # an embedded page gets the secret only if its own host is allowed too
            lookup(name, (urlparse(frame.url).hostname or "").lower())
    except (KeyError, TypeError, ValueError):
        return ActionResult(False, NOT_SAVED)  # never the name: a model may put a password there
    remember_secret(text)
    typed = {"id": params.get("id"), "text": text, "submit": bool(params.get("submit"))}
    result = execute_turn(page, [Action("type", typed)])[0]
    _mark(page, params.get("id"))
    if result.success:
        vault_store.mark_used(name)
    return result


_wrapped = False


def install():
    global _wrapped
    from actions import register_action, _RUN
    register_action("fill_secret", fill_secret)
    if _wrapped:
        return
    raw = _RUN["type"]

    def typed(page, params):
        result = raw(page, params)
        text = str((params or {}).get("text") or "")
        if text and text in _known():
            _mark(page, (params or {}).get("id"))
        return result

    register_action("type", typed)
    _wrapped = True


def _known() -> set[str]:
    from logger import held
    return held()
