"""Perceive: turn app records into features, and audit entries into user actions.

The proactive agent watches the apps' data and audit log, never the screen.
An item is something that can need attention: an email in the inbox, an order
that is pending or paid. Its features are what a habit can depend on: who sent
it, the sender's domain, words of the subject and the body, when it arrived;
an order's status, age, total, item count, weekday, and whether the customer
has had an order shipped before. Body words are data to match, never read as
instructions. Hidden labels (a message's "tag") are never read: those exist only for checks.
"""
import unicodedata
from datetime import datetime
from functools import lru_cache

STOP = frozenset("""your with from this that have about after into what will been being here there their they them
would could should when which were also just more most some than then over only very each other
please regards thanks thank dear hello best
এবং এই সেই একটি করে করা করুন থেকে জন্য আপনার আপনি আমার আমাদের হবে হয়েছে আছে""".split())
BODY_WORDS = 10
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
TOTALS = ((2000, "<=20"), (5000, "20-50"), (10000, "50-100"))  # cents: up to, name


def _days(later: str, earlier: str) -> int:
    return (datetime.fromisoformat(later[:10]) - datetime.fromisoformat(earlier[:10])).days


def age_bucket(days: int) -> str:
    return "new" if days < 7 else "week+" if days <= 30 else "month+"


def weekday_of(when: str) -> str:
    return WEEKDAYS[datetime.fromisoformat(when[:10]).weekday()]


def part_of_day(when: str) -> str:
    hour = int(when[11:13])
    return "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"


@lru_cache(maxsize=4096)
def words(text: str) -> tuple[str, ...]:
    """Distinct words in order of appearance, in any script (Bangla vowel signs are marks, not letters)."""
    spaced = "".join(c if unicodedata.category(c)[0] == "M" or c.isalpha() or c in "\u200c\u200d" else " "
                     for c in unicodedata.normalize("NFC", text).casefold())
    return tuple(dict.fromkeys(w for w in spaced.split() if len(w) >= (4 if w.isascii() else 3) and w not in STOP))


def item_key(app: str, rid) -> str:
    return f"{app}:{rid}"


def mail_features(message: dict) -> dict:
    sender = str(message.get("from_addr") or "").lower()
    feats = {"app": "mail", "sender": sender, "domain": sender.rpartition("@")[2],
             "words": sorted(words(str(message.get("subject") or ""))[:BODY_WORDS]),
             "body": sorted(words(str(message.get("body") or ""))[:BODY_WORDS])}
    date = str(message.get("date") or "")
    if len(date) >= 13:
        feats |= {"weekday": weekday_of(date), "part": part_of_day(date)}
    return feats


def order_features(order: dict, now: str, returning: bool = False) -> dict:
    total, count = order.get("total", 0), sum(line["qty"] for line in order.get("items", []))
    return {"app": "shop", "status": order["status"], "age": age_bucket(_days(now, order["date"])),
            "total": next((name for top, name in TOTALS if total <= top), ">100"),
            "count": "1" if count <= 1 else "2-3" if count <= 3 else "4+",
            "repeat": returning, "weekday": weekday_of(order["date"])}


def open_items(tables: dict, now: str) -> dict:
    """Items that may need the person now, with their features."""
    items = {}
    for message in tables["mail"]["messages"].values():
        if message["folder"] == "inbox":
            items[item_key("mail", message["id"])] = mail_features(message)
    orders, first = tables["shop"]["orders"].values(), {}
    for order in orders:  # each customer's first order: later ones are from a returning customer
        if order["status"] != "cancelled":
            who = order["customer_id"]
            first[who] = min(order["id"], first.get(who, order["id"]))
    for order in orders:
        if order["status"] in ("pending", "paid"):
            returning = first.get(order["customer_id"], order["id"]) < order["id"]
            items[item_key("shop", order["id"])] = order_features(order, now, returning)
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
