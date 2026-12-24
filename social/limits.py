"""Per-account caps and rules, checked before either hand does anything. Good behaviour, not evasion.

A day: 3 posts (counted on the day a post goes out), 30 comment replies, 40 message replies; posts at least 20
minutes apart. Only replies: in a thread the customer started, never the same text to two people, never twice to
one comment. Follows, likes, invitations and new messages are not actions this agent has. Persisted as JSON.
"""
import hashlib
import json
import os
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

CAPS = {"post": 3, "reply_comment": 30, "reply_thread": 40}
POSTS = ("publish", "schedule")
REPLIES = ("reply_comment", "reply_thread")
GAP_MINUTES = 20
KEEP_DAYS = 90


@dataclass
class Action:
    kind: str  # publish | schedule | reply_comment | reply_thread
    text: str
    now: str  # "YYYY-MM-DD HH:MM"
    when: str = ""  # schedule: when it goes out
    target: str = ""  # the comment's or the thread's id
    post_id: str = ""  # reply_comment: the post it is on
    person: str = ""  # who is being answered
    starter: str = ""  # reply_thread: "customer" when the thread's first message is theirs


def _minutes(a: str, b: str) -> float:
    return abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).total_seconds()) / 60


def _digest(text: str) -> str:
    return hashlib.sha256(" ".join(text.casefold().split()).encode("utf-8")).hexdigest()


class Limits:
    def __init__(self, path: Path):
        self.path, self.lock = Path(path), threading.RLock()
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.events: list[dict] = data.get("events", [])
        self.ticket = data.get("ticket", 0)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".tmp")
        part.write_text(json.dumps({"ticket": self.ticket, "events": self.events}), encoding="utf-8")
        os.replace(part, self.path)

    def check(self, action: Action, others=()) -> tuple[bool, str]:
        """others: times of posts already on the page (made by hand, say), so that they count too."""
        kind = action.kind
        if kind not in POSTS + REPLIES:
            return False, f"{kind} is never done: no follows, likes, invitations or new messages"
        if not action.text.strip():
            return False, "there is no text"
        with self.lock:
            if kind in POSTS:
                when = action.when if kind == "schedule" else action.now
                if kind == "schedule" and not when > action.now:
                    return False, "the time to publish has passed"
                times = {e["at"] for e in self.events if e["kind"] == "post"} | {t for t in others if t}
                if sum(t[:10] == when[:10] for t in times) >= CAPS["post"]:
                    return False, f"the daily cap of {CAPS['post']} posts is reached"
                if any(_minutes(when, t) < GAP_MINUTES for t in times):
                    return False, f"another post is within {GAP_MINUTES} minutes of that time"
                return True, ""
            if not action.person or not action.target:
                return False, "a reply needs the comment or thread it answers"
            if kind == "reply_thread" and action.starter != "customer":
                return False, "only threads the customer started are answered"
            if sum(e["kind"] == kind and e["at"][:10] == action.now[:10] for e in self.events) >= CAPS[kind]:
                return False, f"the daily cap for {kind} is reached"
            if kind == "reply_comment" and any(e["kind"] == kind and e["target"] == str(action.target) for e in self.events):
                return False, "that comment was already answered"
            digest = _digest(action.text)
            if any(e.get("text") == digest and e.get("person") != action.person for e in self.events if e["kind"] in REPLIES):
                return False, "the same text already went to someone else"
            return True, ""

    def record(self, action: Action) -> int:
        """Count an attempt (it counts even if it then fails, until release). Returns its ticket."""
        with self.lock:
            self.ticket += 1
            post = action.kind in POSTS
            at = action.when if action.kind == "schedule" else action.now
            self.events = [e for e in self.events if _minutes(e["at"], action.now) < KEEP_DAYS * 1440]
            self.events.append({"ticket": self.ticket, "kind": "post" if post else action.kind, "at": at,
                                "target": str(action.target), "person": action.person, "text": _digest(action.text)})
            self._save()
            return self.ticket

    def release(self, ticket: int) -> None:
        """The attempt is known to have changed nothing."""
        with self.lock:
            self.events = [e for e in self.events if e["ticket"] != ticket]
            self._save()
