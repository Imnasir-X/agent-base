"""Watches: pages the person asked to keep an eye on, and what is new on them since the last look.

A watch is a read-only task run every few hours. Its answer is a list; record()
parses it and returns the entries no earlier run had. Everything seen is kept, so
an entry that drops off the page and comes back is not reported twice. The first
run is the baseline: it reports nothing unless the watch has report_first.
The list is persisted as plain JSON. Running the task is the server's job
(server/watches.py).
"""
import json
import os
import re
import threading
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

_AGO = re.compile(r"\b(?:an?|\d+)\s*\+?\s*(?:s|m|h|d|w|mo|sec|min|hr|second|minute|hour|day|week|month|year)s?\.?\s+ago\b|\bjust now\b|\byesterday\b|"
                  r"[\d\u09e6-\u09ef]+ (?:\u09ae\u09bf\u09a8\u09bf\u099f|\u0998\u09a3\u09cd\u099f\u09be|\u09a6\u09bf\u09a8) \u0986\u0997\u09c7", re.I)
_NONE = re.compile(r"^(?:sorry,? )?(?:there (?:are|is|were|was) )?(?:currently )?(?:no|none|nothing|0)\b[^:|]{0,60}?\b(?:found|new|results?|matches|matching|available|yet|right now|at the moment|today|on this page|listed|jobs?|items?)\b[^:|]{0,40}$|^\u0995\u09cb\u09a8\u09cb .*(?:\u09a8\u09c7\u0987|\u09aa\u09be\u0993\u09af\u09bc\u09be \u09af\u09be\u09af\u09bc\u09a8\u09bf)", re.I)
_MARKER = re.compile(r"^(?:[-*•]|\d{1,3}[.)])\s+")  # "- ", "1. ": a reordered numbered list must not look new


@dataclass
class Watch:
    id: str
    task: str
    start_url: str
    every_hours: int
    items: list[str] = field(default_factory=list)  # everything seen so far
    last_run: float | None = None
    created: float = 0.0
    status: str = "active"  # active | stopped
    report_first: bool = False
    baselined: bool = False  # a first answer has been recorded


def parse_items(answer: str) -> list[str]:
    """A JSON list if the answer is one, else its non-empty lines, else (a single line) split on "; "."""
    text = re.sub(r"^```\w*\s*|\s*```$", "", str(answer or "").strip())
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, list):
        raw = [x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, sort_keys=True) for x in data]
    else:
        lines = [line for line in text.splitlines() if line.strip()]
        raw = lines if len(lines) > 1 else text.split("; ")
        raw = [_MARKER.sub("", line.strip()) for line in raw]
        if len(raw) > 1:
            raw = [line for line in raw if not line.endswith(":")]  # "Here are the 3 results:"
        if len(raw) == 1 and _NONE.search(raw[0]):
            return []  # "No new jobs found."
    return list(dict.fromkeys(item for item in (" ".join(x.split()) for x in raw) if item))


def same_as(item: str) -> str:
    """What makes two entries the same one: not its age ("2 days ago"), capitals, dashes or a full stop."""
    text = _AGO.sub(" ", unicodedata.normalize("NFC", item)).casefold()
    return " ".join(re.sub(r"[-\u2013\u2014,;:.|\u2022\u00b7()\"'*]+(?=\s|$)|(?<=\s)[-(\"'*]+", " ", text).split()) or item


class Watches:
    def __init__(self, path: Path):
        self.path, self.lock = Path(path), threading.RLock()
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.all: dict[str, Watch] = {row["id"]: Watch(**row) for row in data.get("watches", [])}
        self.cards = data.get("cards", 0)  # how many cards were ever made, so their ids are never reused

    def save(self) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part = self.path.with_suffix(".tmp")
            data = {"cards": self.cards, "watches": [asdict(w) for w in self.all.values()]}
            part.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(part, self.path)

    def add(self, task: str, start_url: str, every_hours: int, now: float, report_first: bool = False) -> Watch:
        with self.lock:
            watch = Watch(uuid.uuid4().hex[:8], task, start_url, every_hours, created=now, report_first=report_first)
            self.all[watch.id] = watch
            self.save()
            return watch

    def stop(self, watch_id: str) -> bool:
        with self.lock:
            watch = self.all.get(watch_id)
            if not watch or watch.status != "active":
                return False
            watch.status = "stopped"
            self.save()
            return True

    def due(self, now: float) -> list[Watch]:
        with self.lock:
            return [w for w in self.all.values()
                    if w.status == "active" and (w.last_run is None or now - w.last_run >= w.every_hours * 3600)]

    def started(self, watch_id: str, now: float) -> None:
        with self.lock:
            self.all[watch_id].last_run = now
            self.save()

    def record(self, watch_id: str, answer: str) -> list[str]:
        """Remember a run's answer and return what is new in it."""
        with self.lock:
            watch, found = self.all[watch_id], parse_items(answer)
            seen, new = {same_as(item) for item in watch.items}, []
            for item in found:
                if same_as(item) not in seen:
                    seen.add(same_as(item))
                    new.append(item)
            watch.items += new
            report = watch.baselined or watch.report_first
            watch.baselined = True
            self.save()
            return new if report else []

    def next_card(self) -> int:
        with self.lock:
            self.cards += 1
            self.save()
            return self.cards
