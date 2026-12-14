"""Append-only event log: the source of truth for an episode.

Every stage appends an Event; nothing edits or deletes one. The in-memory list
keeps the raw values, so the reducer sees what really happened (an ask_user
answer, a typed code). The JSONL file gets a scrubbed copy (logger.scrub), so
secrets never reach disk. Subscribers (a live UI, a test) are called with each
event as it is appended. read() loads a file back as events for replay.
"""
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import config
from logger import scrub


@dataclass(frozen=True)
class Event:
    kind: str
    data: dict
    seq: int = 0


class EventLog:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or config.LOG_PATH)
        self.events: list[Event] = []
        self._subscribers: list[Callable[[Event], None]] = []

    def subscribe(self, fn: Callable[[Event], None]) -> None:
        self._subscribers.append(fn)

    def append(self, kind: str, **data) -> Event:
        event = Event(kind, json.loads(json.dumps(data, default=str)), len(self.events))
        self.events.append(event)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(scrub({"kind": kind, "seq": event.seq, **event.data}), ensure_ascii=False) + "\n")
        for fn in self._subscribers:
            fn(event)
        return event

    def last(self, kind: str) -> Event | None:
        return next((event for event in reversed(self.events) if event.kind == kind), None)


def read(path: Path) -> list[Event]:
    """Load a JSONL log as events (scrubbed values, as written)."""
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        kind = row.pop("kind")
        seq = row.pop("seq", len(out))
        out.append(Event(kind, row, seq))
    return out
