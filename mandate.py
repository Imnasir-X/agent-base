"""Mandates: commits the person dictated, approved once and bound to exactly what they said.

"Post 'We open at 9' on the shop page and reply 'Thanks!' to Karim" gives two items. After one
confirmation, a commit runs without a new approval card only when an item covers it:
  - the commit button's words fit the item's kind (post, reply, comment, send, share, schedule)
  - the text it would publish equals the item's text (spaces, case and end punctuation aside),
    read from the form's field in the Snapshot, else from the last text this episode typed
  - a named target (person, page, thread) shows on the page, and the item has a use left
Pay, buy, order, delete, refund, remove, transfer and withdraw are never mandated: they always ask.
Anything that differs (other text, a second post, another page) asks as before. Fail closed.
"""
import re

KINDS = {
    "post": ("post", "publish", "পোস্ট", "প্রকাশ"),
    "reply": ("reply", "respond", "answer", "উত্তর"),
    "comment": ("comment", "মন্তব্য"),
    "send": ("send", "পাঠা"),  # not "email" or "message": "the email 'X'" names an email, it is no content
    "share": ("share", "শেয়ার"),
    "schedule": ("schedule",)}
BUTTONS = {  # commit-button words each kind may press
    "post": ("post", "publish", "share", "পোস্ট", "প্রকাশ"),
    "reply": ("reply", "send", "comment", "post", "উত্তর", "পাঠা"),
    "comment": ("comment", "post", "reply", "মন্তব্য"),
    "send": ("send", "reply", "পাঠা"),
    "share": ("share", "post", "শেয়ার"),
    "schedule": ("schedule",),
}
NEVER = ("pay", "buy", "order", "delete", "refund", "remove", "transfer", "withdraw", "purchase", "checkout",
         "পেমেন্ট", "মুছ", "কিনুন", "অর্ডার")
_QUOTE = re.compile(r"(?<![\w])'([^']+)'(?![\w])|\"([^\"]+)\"|“([^”]+)”|‘([^’]+)’|«([^»]+)»")
_WITH = re.compile(r"\b(?:with|saying|that says)\s*:\s*(.+?)(?=\s+and\s+(?:then\s+)?(?:post|reply|send|share|comment|schedule)\b|$)",
                   re.I)
_TARGET = re.compile(r"\b(?:to|on|in)\s+((?:the\s+)?[\w\u0980-\u09ff][\w\u0980-\u09ff'.-]*(?:\s+[\w\u0980-\u09ff][\w\u0980-\u09ff'.-]*){0,3})",
                     re.I)
# a quote right after these names something ("the email 'Invoice'", "titled 'Q4'"); "forward" never dictates text
_REFERENCE = re.compile(r"\b(?:the|a|an|this|that|your|my|our|his|her|their|its)\s+(?:\w+\s+)?(?:email|e-mail|message|mail|"
                        r"post|comment|thread|file|document|page|section|item|order)\s*$|\b(?:titled|called|named|about|"
                        r"subject|from)\s*$|\bforward|ফরওয়ার্ড", re.I)
_STOP = {"him", "her", "them", "it", "me", "us", "with", "saying", "and", "then", "the", "a", "my", "our", "page", "thread", "post", "that", "says"}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().strip(".!?।,;: ").casefold()


def _kind(words: str) -> str | None:
    """The clause's first commit verb ("Reply to the post ..." is a reply, not a post)."""
    low, best, at = words.lower(), None, len(words) + 1
    for kind, verbs in KINDS.items():
        for verb in verbs:
            m = re.search(("(?<![a-z])" if verb.isascii() else "") + re.escape(verb), low)
            if m and m.start() < at:
                best, at = kind, m.start()
    return best


def _target(text: str) -> str:
    match = _TARGET.search(text)
    if not match:
        return ""
    words = [w for w in match.group(1).split() if w.lower() not in _STOP]
    return " ".join(words[:3])


def parse(task: str) -> list[dict]:
    """Mandate items from the task text: [{kind, content, target, count, used}]. Empty when nothing is dictated."""
    spans = [(m.start(), m.end(), next(g for g in m.groups() if g)) for m in _QUOTE.finditer(task)]
    spans += [(m.start(1), m.end(1), m.group(1)) for m in _WITH.finditer(task)
              if not any(s <= m.start(1) < e for s, e, _ in spans)]
    items, prev = [], 0
    for start, end, content in sorted(spans):
        before = re.split(r"\s+and\s+|\s+then\s+|[;.]\s", task[prev:start])[-1]  # this clause only
        tail = re.split(r"\s+and\s+|[;.]\s", task[end:], maxsplit=1)[0]
        if _REFERENCE.search(before):  # names an email or post: the clause goes on (its "with:" text may follow)
            continue
        prev = end
        kind = _kind(before)
        if not kind or any(word in before.lower() for word in NEVER):
            continue
        items.append({"kind": kind, "content": content.strip(), "target": _target(before) or _target(tail),
                      "count": 1, "used": 0})
    return items


def _el(snapshot, eid) -> dict | None:
    return next((el for el in snapshot.elements or [] if el.get("id") == eid), None) if eid is not None else None


def _published(button: dict, snapshot, typed: list[str]) -> list[str]:
    """Texts this commit would publish: filled fields of the button's form, else what was typed last."""
    same = [el.get("value") for el in snapshot.elements or []
            if el.get("value") and not el.get("masked") and not el.get("search")
            and el.get("in_form") == button.get("in_form") and el.get("form_action") == button.get("form_action")]
    return same or typed[-1:]


def _control(el: dict) -> bool:
    """A button that commits: never a text field, whose name or label may say publish_at or schedule."""
    if el.get("value") is not None or el.get("tag") in ("textarea", "select"):
        return False
    return el.get("tag") == "button" or bool(el.get("submit")) or el.get("role") in ("button", "menuitem")


def _fits(item: dict, button: dict, published: list[str], page: str) -> bool:
    if item["used"] >= item["count"]:
        return False
    if not _control(button) or not any(w in str(button.get("text") or "").lower() for w in BUTTONS[item["kind"]]):
        return False
    if _norm(item["content"]) not in {_norm(text) for text in published}:
        return False
    tokens = [t for t in re.findall(r"[\w\u0980-\u09ff]{3,}", item.get("target") or "") if t.lower() not in _STOP]
    return not tokens or any(t.casefold() in page for t in tokens)


def covers(items: list[dict], actions, snapshot, typed: list[str]) -> list[int] | None:
    """Indexes of the items that cover every action, or None (then the person is asked)."""
    if not items or not actions:
        return None
    values = [el.get("value") or "" for el in snapshot.elements or []]  # a To field is not in innerText
    page = " ".join(str(x) for x in (getattr(snapshot, "url", ""), getattr(snapshot, "title", ""),
                                     getattr(snapshot, "text", ""), *values)).casefold()
    spent, out = [dict(item) for item in items], []
    for action in actions:
        params = action.params or {}
        button = _el(snapshot, params.get("id"))
        if button is None or action.type != "click_element":  # Enter in a field or a typed submit: ask
            return None
        blob = " ".join(str(button.get(k) or "") for k in ("text", "label", "context", "form_action")).lower()
        if any(word in blob for word in NEVER):
            return None
        published = _published(button, snapshot, typed)
        index = next((i for i, item in enumerate(spent) if _fits(item, button, published, page)), None)
        if index is None:
            return None
        spent[index]["used"] += 1
        out.append(index)
    return out


def typed_texts(completed: list[dict]) -> list[str]:
    """What this episode typed so far, oldest first (the fallback when the Snapshot hides a field's value)."""
    return [str(rec["params"]["text"]) for rec in completed
            if rec.get("type") == "type" and (rec.get("params") or {}).get("text")]


def summary(items: list[dict]) -> str:
    """One line for the confirmation card."""
    parts = [f"{item['kind']} '{item['content']}'" + (f" to {item['target']}" if item.get("target") else "") for item in items]
    return "I will " + "; ".join(parts) + ". Nothing else will be published without asking you."
