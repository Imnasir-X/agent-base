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
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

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
    text = str(answer or "").strip()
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
    return list(dict.fromkeys(item for item in (" ".join(x.split()) for x in raw) if item))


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
            seen = set(watch.items)
            new = [item for item in found if item not in seen]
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
