"""Follow-ups: the person forwarded an email and nothing came back.

An answer is any mail that arrives from the forward's recipient, or about the
same subject. Without one after WAIT_DAYS the agent offers to remind them. Only
forwards the person made themselves are waited for.
"""
import re
from datetime import datetime

WAIT_DAYS = 3
PREFIX = re.compile(r"^\s*((re|fwd?|reminder)\s*:\s*)+", re.I)


def topic(subject: str) -> str:
    return PREFIX.sub("", subject).strip().casefold()


def recipients(to: str) -> set[str]:
    return {part.strip() for part in to.lower().replace(";", ",").split(",") if part.strip()}


def answers(entry: dict, to: str, subject: str) -> bool:
    """This audit entry is mail arriving that answers a forward of `subject` to `to`."""
    row = entry["changes"]
    if (entry["app"], entry["table"], entry["action"]) != ("mail", "messages", "insert") or row.get("folder") != "inbox":
        return False
    return str(row.get("from_addr", "")).lower() in recipients(to) or topic(str(row.get("subject", ""))) == topic(subject)


class FollowUps:
    def __init__(self):
        self.waiting: dict[tuple[str, str], dict] = {}  # (item, to) -> {"subject", "at"}
        self.muted: set[str] = set()  # recipients the person never wants reminded

    def see(self, entry: dict, messages: dict) -> None:
        """Start waiting on the person's forwards; stop when answered, or when they write about it again."""
        row = entry["changes"]
        if (entry["app"], entry["table"], entry["action"]) != ("mail", "messages", "insert"):
            return
        for (item, to), wait in list(self.waiting.items()):
            chased = (entry["actor"] == "user" and row.get("folder") == "sent"
                      and recipients(str(row.get("to", ""))) == recipients(to) and topic(str(row.get("subject", ""))) == topic(wait["subject"]))
            if chased or answers(entry, to, wait["subject"]):
                del self.waiting[(item, to)]
        if entry["actor"] == "user" and row.get("forward_of"):
            source, to = messages.get(int(row["forward_of"])), str(row.get("to", "")).lower()
            if source and to and to not in self.muted:
                self.waiting[(f"mail:{source['id']}", to)] = {"subject": source["subject"], "at": entry["at"]}

    def due(self, now: str) -> list[tuple[str, str, str]]:
        """(item, to, subject) of the forwards that have waited long enough."""
        at = datetime.fromisoformat(now)
        return [(item, to, wait["subject"]) for (item, to), wait in self.waiting.items()
                if (at - datetime.fromisoformat(wait["at"])).days >= WAIT_DAYS]
