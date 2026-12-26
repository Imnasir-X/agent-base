"""Secrets in the operating system's own store: Windows Credential Manager, macOS Keychain, or the Linux Secret Service.

Each secret is one entry under the service "agent-base": its value and the hosts it may be typed on. The store cannot
list its entries, so a small index entry keeps the names (names only, never values).

    python -m vault_store add NAME --hosts accounts.example.com,example.com   (asks for the value, never shows it)
    python -m vault_store list                                              (names and hosts, never values)
    python -m vault_store remove NAME
    python -m vault_store import                                            (moves secrets.json in, then deletes it)

The value is asked with a hidden prompt, never taken as an argument: a command line is kept in shell history.
Without the keyring package or a working store, available() is False and the vault falls back as before.
"""
import argparse
import getpass
import json
import sys

import config

SERVICE = "agent-base"
_INDEX = "__names__"


def _keyring():
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        return None
    return None if isinstance(keyring.get_keyring(), fail.Keyring) else keyring


def available() -> bool:
    return _keyring() is not None


def names() -> list[str]:
    ring = _keyring()
    raw = ring.get_password(SERVICE, _INDEX) if ring else None
    return sorted(json.loads(raw)) if raw else []


def get(name: str):
    """(value, hosts) or None."""
    ring = _keyring()
    raw = ring.get_password(SERVICE, name) if ring and name != _INDEX else None
    if not raw:
        return None
    data = json.loads(raw)
    return str(data.get("value") or ""), [str(h).lower() for h in data.get("hosts") or []]


def put(name: str, value: str, hosts) -> None:
    ring = _keyring()
    if not ring:
        raise RuntimeError("No secure store here: install keyring (pip install keyring).")
    if not name or name == _INDEX or not value:
        raise ValueError("A secret needs a name and a value.")
    hosts = [h.strip().lower() for h in hosts if h.strip()]
    if not hosts:
        raise ValueError("A secret needs at least one host it may be typed on.")
    ring.set_password(SERVICE, name, json.dumps({"value": value, "hosts": hosts}))
    ring.set_password(SERVICE, _INDEX, json.dumps(sorted(set(names()) | {name})))


def remove(name: str) -> bool:
    ring = _keyring()
    if not ring or name not in names():
        return False
    try:
        ring.delete_password(SERVICE, name)
    except Exception:  # noqa: BLE001  (already gone: the index is still corrected)
        pass
    ring.set_password(SERVICE, _INDEX, json.dumps([n for n in names() if n != name]))
    record = used()
    if record.pop(name, None) is not None:
        _used_path().write_text(json.dumps(record, indent=1), encoding="utf-8")
    return True


def _used_path():
    return config.RUN_DIR / "vault_used.json"  # names and times only, never a value


def used() -> dict:
    """{name: "YYYY-MM-DD HH:MM"}: when each secret was last typed into a page."""
    try:
        return json.loads(_used_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def mark_used(name: str) -> None:
    import time
    record = {**used(), name: time.strftime("%Y-%m-%d %H:%M")}
    try:
        _used_path().parent.mkdir(parents=True, exist_ok=True)
        _used_path().write_text(json.dumps(record, indent=1), encoding="utf-8")
    except OSError:
        pass  # a missing "last used" line must never stop a login


def import_file(path=None) -> list[str]:
    """Move every secret of secrets.json into the store, check each reads back, then delete the file."""
    path = path or config.ROOT / "secrets.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    moved = []
    for name, raw in data.items():
        if isinstance(raw, dict) and raw.get("value"):
            put(name, str(raw["value"]), list(raw.get("domains") or raw.get("hosts") or []))
            moved.append(name)
    if all(get(n) and get(n)[0] == str(data[n]["value"]) for n in moved):
        path.unlink()
    return moved


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vault_store", description="Secrets in the OS store.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("--hosts", required=True, help="comma-separated hosts the secret may be typed on")
    sub.add_parser("list")
    sub.add_parser("remove").add_argument("name")
    sub.add_parser("import")
    args = parser.parse_args(argv)
    if not available():
        print("No secure store found. Install it with: pip install keyring", file=sys.stderr)
        return 1
    if args.cmd == "add":
        value = getpass.getpass(f"Value for {args.name} (not shown): ")
        put(args.name, value, args.hosts.split(","))
        print(f"Saved {args.name} for {args.hosts}.")
    elif args.cmd == "list":
        for n in names():
            print(f"{n}: {', '.join(get(n)[1]) if get(n) else '(missing)'}")
    elif args.cmd == "remove":
        print("Removed." if remove(args.name) else "No such secret.")
    else:
        path = config.ROOT / "secrets.json"
        if not path.exists():
            print("No secrets.json to import.")
            return 0
        moved = import_file(path)
        print(f"Moved {len(moved)} secret(s) into the secure store" + ("; secrets.json deleted." if not path.exists() else
              "; secrets.json kept because a value did not read back."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
