"""What a habit can depend on, when it is acted on, and how to say both.

A condition is one feature of an item, or two features of the same item. They
are grouped from narrow to broad: a base (the sender, the domain, the order's
status) with its refinements (the base and one more feature), and at last the
words alone. Conjunctions always include a base, so their number grows with the
item's features, not with their pairs.

A habit may also have a time: "newsletters are archived on Fridays" is not a
feature of the newsletter, it is when the person acts. A window is a weekday or
a part of the day, learned only from waiting: the person was there at another
time, left the item, and acted on it in the window.
"""
import json

from proactive.features import WEEKDAYS, part_of_day, weekday_of

WAITED = 2  # this many actions must have waited for the window
RECENT = 8  # actions looked at
DAY_NAMES = dict(zip(WEEKDAYS, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")))


def cond_key(cond: dict) -> str:
    return json.dumps(cond, sort_keys=True, ensure_ascii=False)


def meets(cond: dict, feats: dict) -> bool:
    """Whether an item with these features meets a condition (a word is one of the item's words)."""
    return all(v in feats.get("words" if k == "word" else k, []) if k in ("word", "body") else feats.get(k) == v
               for k, v in cond.items())


def only_label(feature: dict, base: dict) -> str:
    """One feature as an answer to "What decides it?"."""
    (key, value), = feature.items()
    if key == "repeat":
        return "only for returning customers" if value else "only for first-time customers"
    if key in ("total", "count", "age"):
        text = _order({"status": "", key: value}).replace("an order", "orders").replace(" is ", " ")
        return "only for " + " ".join(text.replace("orders and ", "orders ").split()).removesuffix(" is")
    if key == "weekday":
        return f"only for {'orders placed' if 'status' in base else 'emails that arrive'} on a {DAY_NAMES[value]}"
    if key == "part":
        return f"only for emails that arrive in the {value}"
    return f"only when the {'subject' if key == 'word' else 'email'} says '{value}'"


def groups(feats: dict) -> list[tuple[dict | None, list[dict]]]:
    """(base, refinements) from narrow to broad. The last group of a mail has no base: words alone."""
    if feats["app"] == "shop":
        base = {"status": feats["status"]}
        return [(base, [{**base, k: feats[k]} for k in ("age", "total", "count", "repeat", "weekday") if k in feats])]
    said = [("word", w) for w in feats.get("words", [])] + [("body", w) for w in feats.get("body", [])]
    out = []
    for field in ("sender", "domain"):
        base = {field: feats[field]}
        more = [{**base, k: w} for k, w in said]
        if field == "sender":
            more += [{**base, k: feats[k]} for k in ("weekday", "part") if k in feats]
        out.append((base, more))
    return out + [(None, [{k: w} for k, w in said])]


def conditions(feats: dict) -> list[dict]:
    return [c for base, more in groups(feats) for c in ([base] if base else []) + more]


def habit_window(times: list) -> str | None:
    """times: per action [date, weekday, part, [[weekday, part] it was passed over at]]. The window, or None."""
    recent = times[-RECENT:]
    if len({t[0] for t in recent}) < 2:
        return None
    for i in (0, 1):  # a weekday is the narrower claim, so it is tried first
        values = {t[1 + i] for t in recent}
        if len(values) == 1:
            window = values.pop()
            waited = sum(any(seen[i] != window for seen in t[3]) for t in recent)
            if waited >= WAITED:
                return window
    return None


def in_window(now: str, window: str | None) -> bool:
    return window is None or window in (weekday_of(now), part_of_day(now))


def _about(c: dict) -> str:
    sender = c.get("sender") or (c.get("domain") and "@" + c["domain"])
    text = "an email" + (f" from {sender}" if sender else "") + (f" about '{c['word']}'" if c.get("word") else "")
    text += f" that says '{c['body']}'" if c.get("body") else ""
    text += " arrives"
    text += f" on a {DAY_NAMES[c['weekday']]}" if c.get("weekday") else ""
    return text + (f" in the {c['part']}" if c.get("part") else "")


def _order(c: dict) -> str:
    age = c.get("age", "")
    ages = {"new": "under a week old", "week+": "over a week old", "month+": "over a month old"}
    text = "an order is " + " and ".join(x for x in (c.get("status"), ages.get(age, age)) if x)
    totals = {"<=20": "of at most $20", "20-50": "of $20 to $50", "50-100": "of $50 to $100", ">100": "over $100"}
    if "total" in c:
        text = text.replace("an order", f"an order {totals[c['total']]}")
    if "count" in c:
        text += " with " + {"1": "one item", "2-3": "two or three items", "4+": "four or more items"}[c["count"]]
    if "repeat" in c:
        text += " and from a returning customer" if c["repeat"] else " and from a first-time customer"
    return text + (f" and was placed on a {DAY_NAMES[c['weekday']]}" if "weekday" in c else "")


def sentence(cond: dict, act: str, window: str | None = None) -> str:
    when = "when " + (_order(cond) if "status" in cond or "age" in cond else _about(cond))
    if window:
        lead = f"On {DAY_NAMES[window]}s" if window in DAY_NAMES else f"In the {window}"
        return f"{lead}, {when}, you {act}."
    return f"W{when[1:]}, you {act}."
