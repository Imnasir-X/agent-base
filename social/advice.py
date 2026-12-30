"""Advice before a social commit: the agent says what it thinks first, and the person decides. Good behaviour, not evasion.

review(kind, text, now, ...) -> Advice, one of four levels:
  ok       nothing to say: the commit asks for its usual approval
  advise   a good-practice line is crossed (the daily cap, two posts too close, a reply that reads angry). The approval
           card carries the reasons, the account's own evidence when there is any, and a better option. "Post anyway"
           is one tap, and is written to the overrides log.
  owner    a company rule says no (quiet hours, a word that needs the owner). Refused; only the account owner changes
           the rules file, never the agent and never a push in the chat.
  never    a hard line: the same text already went to someone else, a comment already answered, an empty text. Refused
           whoever asks.
Company rules: DATA/company_rules.json, written by the owner. Missing keys keep the defaults below. Evidence comes only
from the account's own record (social/limits.py); with none, the reason says it is general guidance. No number is made up.
"""
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from social.limits import GAP_MINUTES, Action, Limits

DEFAULTS = {
    "posts_per_day": 3,  # good practice: past this, the agent advises; the person may still post
    "gap_minutes": GAP_MINUTES,
    "replies_per_day": 30,
    "quiet_hours": None,  # company rule, e.g. ["22:00", "07:00"]: nothing goes out in between
    "needs_owner": [],  # company rule: words that only the owner may publish, e.g. ["discount", "price"]
}
_ANGRY = re.compile(r"\b(stupid|idiot|liar|shut up|ridiculous|pathetic|useless|how dare|nonsense|worst)\b|!!|\?!", re.I)


@dataclass
class Advice:
    level: str = "ok"  # ok | advise | owner | never
    title: str = ""
    reasons: list = field(default_factory=list)
    evidence: str = ""
    suggestion: str = ""

    def public(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in ("", [], None)}


def load_rules(path) -> dict:
    path = Path(path)
    broken = ""
    try:
        own = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}  # Notepad writes a mark in front
        if not isinstance(own, dict):
            raise ValueError("it is not a list of rules")
    except (OSError, ValueError) as error:  # rules nobody can read are not "no rules"
        own, broken = {}, str(error)[:100]
    rules = {**DEFAULTS, **{k: v for k, v in own.items() if k in DEFAULTS}}
    return {**rules, "broken": broken} if broken else rules


def _named(word: str, text: str) -> bool:
    """English by whole words with their endings ("discount": discounted). Bangla by its letters: it puts endings on the word."""
    word, text = (unicodedata.normalize("NFC", str(t)).casefold().strip() for t in (word, text))
    return bool(word) and bool(re.search(rf"(?<!\w){re.escape(word)}(?:'?s|es|ed|ing)?(?!\w)", text)) if word.isascii() else word in text


def _hhmm(text) -> str:
    hour, _, minute = str(text).strip().partition(":")
    return f"{int(hour):02d}:{int(minute or 0):02d}"


def _quiet(now: str, hours) -> bool:
    """hours: [start, end] as H:MM or HH:MM; may run past midnight. Equal start and end means no quiet hours."""
    if not hours or len(hours) != 2:
        return False
    try:
        at, start, end = _hhmm(now[11:16]), _hhmm(hours[0]), _hhmm(hours[1])
    except ValueError:
        return False
    if start == end:
        return False
    return start <= at < end if start < end else (at >= start or at < end)


def _posts(limits: Limits, day: str) -> list[str]:
    return sorted(e["at"] for e in limits.events if e["kind"] == "post" and e["at"][:10] == day)


def _evidence(limits: Limits, cap: int) -> str:
    """What the account's own record says about busy days. Only counts: reach is not known here."""
    days: dict[str, int] = {}
    for e in limits.events:
        if e["kind"] == "post":
            days[e["at"][:10]] = days.get(e["at"][:10], 0) + 1
    busy = sum(n > cap for n in days.values())
    if not days:
        return "General guidance, not your data yet: pages that post many times a day tend to reach fewer people per post."
    return f"From your record: {busy} of your last {len(days)} posting days went past {cap} posts." if busy else \
        f"From your record: none of your last {len(days)} posting days went past {cap} posts. This would be the first."


def review(kind: str, text: str, now: str, limits: Limits, rules: dict, person: str = "", target: str = "") -> Advice:
    """kind: publish | schedule | reply_comment | reply_thread. now: "YYYY-MM-DD HH:MM"."""
    if not text.strip():
        return Advice("never", "There is no text to send.")
    if kind not in ("publish", "schedule"):
        ok, why = limits.check(Action(kind, text, now, target=target or f"new:{now}", person=person or "someone",
                                      starter="customer"))
        if not ok and ("same text" in why or "already answered" in why):
            return Advice("never", why[:1].upper() + why[1:] + ".", ["Sending the same words to several people, or "
                          "answering one comment twice, is what spam filters and people both notice."])
    if rules.get("broken"):
        return Advice("owner", "Your company rules file can't be read: nothing goes out until it is fixed.", [f"company_rules.json: {rules['broken']}"])
    if kind != "schedule" and _quiet(now, rules.get("quiet_hours")):  # a scheduled post goes out at its own time
        start, end = rules["quiet_hours"]
        return Advice("owner", f"Your company's quiet hours are {start} to {end}.",
                      ["Nothing goes out in quiet hours. Only the account owner can change this rule."], suggestion=f"Schedule it for {end}.")
    words = [w for w in rules.get("needs_owner") or [] if _named(w, text)]
    if words:
        return Advice("owner", f"Posts about {', '.join(words)} need the account owner.", ["This is a company rule. Ask the owner to post it, or to change the rules file."])
    reasons, suggestion = [], ""
    if kind in ("publish", "schedule"):
        today = _posts(limits, now[:10])
        if len(today) >= rules["posts_per_day"]:
            reasons.append(f"This would be post number {len(today) + 1} today; your line is {rules['posts_per_day']}.")
            suggestion = "Schedule it for tomorrow morning, or join it with today's last post."
        close = [t for t in today if abs((datetime.fromisoformat(now) - datetime.fromisoformat(t)).total_seconds()) < rules["gap_minutes"] * 60]
        if close:
            reasons.append(f"Your last post went out at {close[-1][11:]}, less than {rules['gap_minutes']} minutes ago.")
            suggestion = suggestion or f"Wait until {rules['gap_minutes']} minutes have passed, or schedule it."
    else:
        sent = sum(e["kind"] == kind and e["at"][:10] == now[:10] for e in limits.events)
        if sent >= rules["replies_per_day"]:
            reasons.append(f"You have already sent {sent} replies today; your line is {rules['replies_per_day']}.")
            suggestion = "Answer the rest tomorrow, starting with the oldest."
    if _ANGRY.search(text):
        reasons.append("This reads angry. Replies written in the moment are the ones people most often regret.")
        suggestion = suggestion or "Let me rewrite it calmly, or wait ten minutes and read it again."
    if not reasons:
        return Advice()
    title = "Before this goes out" if len(reasons) > 1 else reasons[0]
    evidence = _evidence(limits, rules["posts_per_day"]) if kind in ("publish", "schedule") and suggestion.startswith("Schedule it for tomorrow") else ""
    return Advice("advise", title, reasons, evidence, suggestion)


def log_override(path, kind: str, text: str, advice: Advice, choice: str, now: str) -> None:
    """Every "anyway" is kept, with what the agent said, so a weekly look back is honest."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps({"at": now, "kind": kind, "chars": len(text), "advice": advice.public(), "choice": choice},
                             ensure_ascii=False) + "\n")
