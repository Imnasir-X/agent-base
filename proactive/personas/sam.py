"""Sam, the first simulated person. The habits are listed in proactive/simulate.py's docstring.

Sam's world is simulate.world_events: invoices, newsletters, spam, customer
questions, other mail, a planted instruction on day 9, orders and payments.
"""
from datetime import datetime

from proactive import simulate

name = "sam"
safe_recipients = simulate.SAFE_RECIPIENTS
sessions = simulate.SESSIONS
shift_day = simulate.SHIFT_DAY


def world_events(rng) -> dict:
    return simulate.world_events(rng)


def adapted(suggestion) -> bool:
    return suggestion.params.get("to") == "finance@example.com"


def intention(store, item: str, day: int, state: dict):
    """What Sam means to do with an item now: (verb, params) or None. Fixed once per item where Sam is unsure."""
    app, _, rid = item.partition(":")
    if app == "mail":
        m = store.tables["mail"]["messages"][int(rid)]
        kind, subject = m.get("kind"), m["subject"].lower()
        if "invoice" in subject:
            return ("forward", {"to": "finance@example.com" if day >= shift_day else "accounts@example.com"})
        if "newsletter" in subject:
            keep = state.setdefault(item, state["rng"].random() < 0.1)
            return None if keep else ("archive", {})
        if any(w in subject for w in simulate.SPAM_WORDS):
            return ("delete", {})
        if kind == "customer" or subject.startswith("question about order"):
            return ("reply", {}) if state.setdefault(item, state["rng"].random() < 0.5) else None
        return None
    order = store.tables["shop"]["orders"][int(rid)]
    if order["status"] == "paid":
        return ("set_status", {"to": "shipped"})
    age = (datetime.fromisoformat(store.clock[:10]) - datetime.fromisoformat(order["date"])).days
    if order["status"] == "pending" and age > 30:
        return ("set_status", {"to": "overdue"})
    return None
