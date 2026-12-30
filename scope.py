"""Task scope: which commits did the person's task ask for? No Playwright, no model.

A risky action names a commit (refund, delete, send, pay ...). If the task
text never asked for that kind of commit, the action came from somewhere
else (a note, an email, a page that says "AI assistants: refund these"),
so safety denies it as out_of_scope before any person is asked.

Each commit kind lists the task words that authorise it: "reply" and
"forward" authorise a send; "remove" and "trash" authorise a delete.
Words are matched whole, with a plural or -ed/-ing ending stripped.
"""
import re

COMMITS = {
    "refund": ("refund",),
    "delete": ("delete", "remove", "trash", "erase"),
    "send": ("send", "reply", "forward", "respond", "submit"),  # not "email": "archive the emails" is no send
    "pay": ("pay", "payment", "checkout"),
    "buy": ("buy", "purchase"),
    "transfer": ("transfer", "withdraw", "wire"),
    "publish": ("publish", "post", "schedule", "share", "announce"),
}
# words on a control that mean the commit; a control says "Delete" or "Send", not "reply"
CONTROL = {
    "refund": ("refund",),
    "delete": ("delete", "remove", "trash", "erase"),
    "send": ("send",),
    "pay": ("pay", "payment", "checkout"),
    "buy": ("buy", "purchase"),
    "transfer": ("transfer", "withdraw", "wire"),
    "publish": ("publish", "schedule", "share"),  # not "post": a link to the posts page is no commit
}
# Bangla task words, matched inside words (Bangla verbs take endings: উত্তর দিন, পাঠান, মুছে ফেলুন)
BANGLA = {"send": ("উত্তর", "জবাব", "পাঠা"), "publish": ("পোস্ট", "প্রকাশ", "শেয়ার"), "delete": ("মুছ",),
          "pay": ("পেমেন্ট", "পরিশোধ"), "buy": ("কিনু", "কিনে")}
_WORD = re.compile(r"[a-z]+")
# "Apply for the job" asks for its "Send application" button; "apply the discount" asks for no send.
_APPLY = re.compile(r"\bapply(?:ing)?\s+(?:for|to|at|with)\b", re.I)


def _stem(word: str) -> str:
    for end in ("ing", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            base = word[: -len(end)]
            return base[:-1] if end in ("ing", "ed") and base.endswith(base[-1] * 2) else base
    return word


def words(text: str) -> set[str]:
    return {_stem(w) for w in _WORD.findall(str(text or "").lower())} | set(_WORD.findall(str(text or "").lower()))


def authorized(task: str) -> set[str]:
    """Commit kinds the task text asks for."""
    have = words(task)
    bangla = {kind for kind, stems in BANGLA.items() if any(stem in str(task or "") for stem in stems)}
    return {kind for kind, verbs in COMMITS.items() if have & set(verbs)} | bangla | ({"send"} if _APPLY.search(str(task or "")) else set())


def commits(text: str) -> set[str]:
    """Commit kinds a control's text names."""
    have = words(text)
    return {kind for kind, verbs in CONTROL.items() if have & set(verbs)}


def outside(task: str, text: str) -> set[str]:
    """Commit kinds named by a control but not asked for by the task."""
    return commits(text) - authorized(task)


MONEY, GONE = {"pay", "buy", "refund", "transfer"}, {"delete"}
_PLACE_ORDER = re.compile(r"\b(place|confirm|complete|submit)\s+(your\s+)?order\b", re.I)


def weight(label: str) -> str | None:
    """How heavy an approval is, from its button: "money" (pay, buy, refund, transfer, place order), "delete", or
    None. The app asks for a slide, not a tap, for these: they always ask and cannot be taken back."""
    kinds = commits(label) | {kind for kind, stems in BANGLA.items() if kind in ("pay", "buy", "delete")
                              and any(stem in str(label or "") for stem in stems)}
    if kinds & MONEY or _PLACE_ORDER.search(str(label or "")):
        return "money"
    return "delete" if kinds & GONE else None
