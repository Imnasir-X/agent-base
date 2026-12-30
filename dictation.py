"""What the person dictated: parse(task) -> [{kind, content, target, count, used}] for mandate.py, or [] when nothing is.

Fail closed: what is left out here is only asked about at its own step. So nothing is read from a sentence that forbids,
asks or sets a condition ("Don't post 'X'", "Should I reply 'yes'?", "If Rina asks, reply 'no'"), from a noun ("read the
comment 'X'"), from a file name ("send 'cv.pdf'"), or from a clause about money or deleting.
"""
import re

KINDS = {  # the word as an order: "posts", "shared" and "Postpone" are none
    "post": r"post|publish|পোস্ট|প্রকাশ", "reply": r"reply|respond|answer|উত্তর", "comment": r"comment|মন্তব্য",
    "send": r"send|পাঠা",  # not "email" or "message": "the email 'X'" names an email, it is no content
    "share": r"share|শেয়ার", "schedule": r"schedule"}
NEVER = ("pay", "buy", "order", "delete", "refund", "remove", "transfer", "withdraw", "purchase", "checkout",
         "পেমেন্ট", "মুছ", "কিনুন", "অর্ডার")
_VERB = re.compile("|".join(f"(?P<{kind}>(?<![a-z])(?:{words})(?![a-z]))" for kind, words in KINDS.items()), re.I)
_NOUN = re.compile(r"\b(?:the|a|an|this|that|his|her|their|its|my|our|your|last|latest|first|new|each|every|\w+'s)\s+$", re.I)
_LEAVE = re.compile(r"\b(?:leave|add|write|post|make|put|send)\s+(?:a|an|the|this)\s+(?:\w+\s+)?(?P<kind>comment|reply|post)\b", re.I)
_QUOTE = re.compile(r"(?<!\w)'((?:[^']|(?<=\w)'(?=\w))+)'(?!\w)|\"([^\"]+)\"|“([^”]+)”|‘([^’]+)’|«([^»]+)»")
_WITH = re.compile(r"\b(?:with|saying|that says|(?:post|publish|tweet|reply|comment)(?:\s+(?:this|(?:to|on|in)\s+[^:'\"“‘]{1,40}))?)\s*:\s*"
                   r"(.+?)(?=\s+and\s+(?:then\s+)?(?:post|reply|send|share|comment|schedule)\b|$)", re.I | re.S)
_WORD = r"[\w\u0980-\u09ff][\w\u0980-\u09ff'.@+-]*"
_TARGET = re.compile(rf"\b(?:to|on|in)\s+((?:the\s+)?{_WORD}(?:\s+{_WORD}){{0,3}})", re.I)
_NAMES = re.compile(rf"\bto\s+((?-i:[A-Z])[\w-]*|{_WORD}@{_WORD})\s+and\s+((?-i:[A-Z])[\w-]*|{_WORD}@{_WORD})(?=\s*(?:$|[.,;]))", re.I)
# a quote right after these names something ("the email 'Invoice'", "titled 'Q4'"); "forward" never dictates text
_REFERENCE = re.compile(r"\b(?:the|a|an|this|that|your|my|our|his|her|their|its)\s+(?:\w+\s+)?(?:email|e-mail|message|mail|"
                        r"post|comment|thread|file|document|page|section|item|order)\s*$|\b(?:titled|called|named|about|"
                        r"subject|from)\s*$|\bforward|ফরওয়ার্ড", re.I)
_FILE = re.compile(r"[^\n]{1,80}\.(?:pdf|docx?|xlsx?|pptx?|csv|txt|md|tex|json|png|jpe?g|gif|webp|zip|mp4)", re.I)
_NOT_AN_ORDER = re.compile(r"\b(?:don't|do not|never|not|without|avoid|stop|instead of|if|unless|until|when|whenever|once|in case|should i|"
                           r"shall i|do i|may i|would it|is it|why|whether|draft|drafts|suggest|maybe)\b|না(?!\w)|যদি", re.I)
STOP = {"him", "her", "them", "it", "me", "us", "with", "saying", "and", "then", "the", "a", "my", "our", "page", "thread", "post", "that", "says"}
_CUT = {"about", "send", "reply", "post", "publish", "share", "comment", "schedule", "on", "in", "to", "for", "with", "saying", "and", "then",
        "his", "their", "now", "today", "tomorrow", "tonight", "at", "by", "from", "please", "when", "as", "that", "asap", "but", "so"}


def _kind(words: str) -> str | None:
    """The clause's first order ("Reply to the post ..." is a reply, not a post)."""
    left = _LEAVE.search(words)
    for match in _VERB.finditer(words):
        if left and match.start() >= left.start():
            return left["kind"].lower()
        if not _NOUN.search(words[:match.start()]):
            return match.lastgroup
    return left["kind"].lower() if left else None


def _target(text: str) -> str:
    match = _TARGET.search(text)
    words = []
    for word in (match.group(1).split() if match else []):
        if words and word.lower() in _CUT:
            break
        if word.lower().rstrip(".") not in STOP:
            words.append(re.sub(r"'s$", "", word.rstrip(".")))
        if word.endswith("'s"):
            break  # "Karim's message": Karim
    return " ".join(words[:3])


def _sentence(masked: str, start: int, end: int) -> str:
    """The sentence around a quote, up to the next order in it."""
    first = max([m.end() for m in re.finditer(r"[.!?।;]\s+|\n|\bthen\b", masked[:start])] or [0])
    last = re.search(r"[.!?।;](?:\s|$)|\n|\bthen\b", masked[end:])
    return masked[first:end + (last.end() if last else len(masked))]


def parse(task: str) -> list[dict]:
    """Mandate items from the task text: [{kind, content, target, count, used}]. Empty when nothing is dictated."""
    task = re.sub(r"(?<=\w)’(?=\w)", "'", task or "")
    spans = [(m.start(), m.end(), next(g for g in m.groups() if g)) for m in _QUOTE.finditer(task)]
    spans += [(m.start(1), m.end(1), m.group(1)) for m in _WITH.finditer(task)
              if not any(s < m.end(1) and m.start(1) < e for s, e, _ in spans)]
    masked = task
    for start, end, _ in spans:
        masked = masked[:start] + "\x00" * (end - start) + masked[end:]
    items, prev = [], 0
    for start, end, content in sorted(spans):
        before = re.split(r"\s+and\s+|\s+then\s+|[;.]\s", task[prev:start])[-1]  # this clause only
        tail = re.split(r"\s+and\s+|\s+then\s+|[;.]\s", task[end:], maxsplit=1)[0]
        if _REFERENCE.search(before) and not _LEAVE.search(before):  # names an email or post: the clause goes on (its "with:" text may follow)
            continue
        prev = end
        sentence = _sentence(masked, start, end)
        if _NOT_AN_ORDER.search(sentence) or (sentence.rstrip().endswith("?") and not re.match(r"\s*(?:please|can|could|would|will) ", sentence, re.I)):
            continue
        kind = _kind(before) or _kind(re.split(r"['\"“‘]", tail)[0] if not before.strip(" ,") or not before.isascii() else "")
        if not kind and items and not before.strip(" ,") and _target(tail):
            kind = items[-1]["kind"]  # "send 'Hi' to Karim and 'Hello' to Rina"
        if not kind or any(word in before.lower() for word in NEVER) or _FILE.fullmatch(content.strip()):
            continue
        both = _NAMES.search(re.split(r"\bthen\b|[;.]\s", task[end:])[0]) if not _target(before) else None
        for target in (both.groups() if both else (_target(before) or _target(tail),)):
            items.append({"kind": kind, "content": content.strip(), "target": target, "count": 1, "used": 0})
    return items
