"""Perceive: turn app records into features, and audit entries into user actions.

The proactive agent watches the apps' data and audit log, never the screen.
An item is something that can need attention: an email in the inbox, an order
that is pending or paid. Its features are what a habit can depend on: who sent
it, the sender's domain, the words in the subject, an order's status and age.
Hidden labels (a message's "tag") are never read: those exist only for checks.
"""
import re
from datetime import datetime

STOP = {"your", "with", "from", "this", "that", "have", "for", "the", "and", "about", "after", "into", "what", "will"}
_WORD = re.compile(r"[a-z]{4,}")


def _days(later: str, earlier: str) -> int:
    return (datetime.fromisoformat(later[:10]) - datetime.fromisoformat(earlier[:10])).days


def age_bucket(days: int) -> str:
    return "new" if days < 7 else "week+" if days <= 30 else "month+"


def subject_words(subject: str) -> list[str]:
    return sorted({w for w in _WORD.findall(str(subject or "").lower()) if w not in STOP})


def item_key(app: str, rid) -> str:
    return f"{app}:{rid}"


def mail_features(message: dict) -> dict:
    sender = str(message.get("from_addr") or "").lower()
    return {"app": "mail", "sender": sender, "domain": sender.rpartition("@")[2], "words": subject_words(message.get("subject"))}


def order_features(order: dict, now: str) -> dict:
    return {"app": "shop", "status": order["status"], "age": age_bucket(_days(now, order["date"]))}


def open_items(tables: dict, now: str) -> dict:
    """Items that may need the person now, with their features."""
    items = {}
    for message in tables["mail"]["messages"].values():
        if message["folder"] == "inbox":
            items[item_key("mail", message["id"])] = mail_features(message)
    for order in tables["shop"]["orders"].values():
        if order["status"] in ("pending", "paid"):
            items[item_key("shop", order["id"])] = order_features(order, now)
    return items


def describe(tables: dict, key: str) -> str:
    app, _, rid = key.partition(":")
    if app == "mail":
        m = tables["mail"]["messages"].get(int(rid)) or {}
        return f"the email \"{m.get('subject', '?')}\" from {m.get('from_name', '?')}"
    return f"order #{rid}"


def user_action(entry: dict) -> tuple[str, str, dict] | None:
    """(item key, verb, params) for one audit entry, or None when it is not a habit-shaped action."""
    app, table, changes = entry["app"], entry["table"], entry["changes"]
    if (app, table) == ("mail", "messages"):
        if entry["action"] == "update" and "folder" in changes:
            to = changes["folder"][1]
            verb = {"archive": "archive", "trash": "delete"}.get(to)
            return (item_key("mail", entry["id"]), verb, {}) if verb else None
        if entry["action"] == "insert" and changes.get("forward_of"):
            return item_key("mail", changes["forward_of"]), "forward", {"to": str(changes.get("to", "")).lower()}
        if entry["action"] == "insert" and changes.get("reply_to"):
            return item_key("mail", changes["reply_to"]), "reply", {}
    if (app, table) == ("shop", "orders") and entry["action"] == "update" and "status" in changes:
        return item_key("shop", entry["id"]), "set_status", {"to": changes["status"][1]}
    return None
