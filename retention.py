"""Deleting old run history, so screenshots of private pages do not pile up forever.

HARNESS_KEEP_DAYS (default 14; 0 keeps everything) decides how long a finished run is kept:
  runs/*.png            the per-turn screenshots (raw, marked, model view)
  logs/*.jsonl          the per-episode turn logs
  <data>/tasks/<id>.*   a finished server task: its record, messages, episode log and screenshot folder
A task still queued, running or waiting is never deleted, however old. Age is the newest change to any of a run's files.
Kept on purpose: results/ (scores), the browser session (logins), secrets, the social record (social_limits.json,
social_overrides.jsonl: the posting lines and the weekly review need them) and what the proactive agent learned.

prune(data_dir, days=None, now=None) -> {"screenshots", "logs", "tasks", "task_ids"}
forget(hub, task_ids)  drops deleted tasks from a running server's memory.
The server prunes at start and then once a day.
"""
import json
import os
import shutil
import time
from pathlib import Path

import config

DAY = 86400
LIVE = ("queued", "running", "waiting")


def keep_days() -> int:
    try:
        return max(0, int(os.environ.get("HARNESS_KEEP_DAYS", "14")))
    except ValueError:
        return 14


def _newest(paths) -> float:
    times = [p.stat().st_mtime for p in paths if p.is_file()]  # a folder's own time changes when it is created
    for folder in (p for p in paths if p.is_dir()):
        times += [f.stat().st_mtime for f in folder.rglob("*") if f.is_file()]
    return max(times, default=0.0)


def _old_files(folder: Path, pattern: str, cutoff: float) -> int:
    gone = 0
    for path in folder.glob(pattern) if folder.exists() else []:
        if path.is_file() and path.stat().st_mtime < cutoff:
            try:
                path.unlink(missing_ok=True)
                gone += 1
            except OSError:  # Windows: a file still open elsewhere cannot be deleted; it goes next time
                continue
    return gone


def _old_tasks(tasks: Path, cutoff: float) -> list[str]:
    gone = []
    for index in tasks.glob("*.json") if tasks.exists() else []:
        try:
            status = json.loads(index.read_text(encoding="utf-8")).get("status")
        except (OSError, ValueError):
            continue
        tid = index.stem
        parts = [index, tasks / f"{tid}.jsonl", tasks / f"{tid}.episode.jsonl", tasks / tid]
        if status in LIVE or _newest(parts) >= cutoff:
            continue
        try:
            for part in parts:
                if part.is_dir():
                    shutil.rmtree(part, ignore_errors=True)
                else:
                    part.unlink(missing_ok=True)
        except OSError:  # Windows: a file still open elsewhere; the rest goes next time
            continue
        gone.append(tid)
    return gone


def prune(data_dir=None, days: int | None = None, now: float | None = None) -> dict:
    days = keep_days() if days is None else days
    if days <= 0:
        return {"screenshots": 0, "logs": 0, "tasks": 0, "task_ids": []}
    cutoff = (now or time.time()) - days * DAY
    ids = _old_tasks(Path(data_dir) / "tasks", cutoff) if data_dir else []
    return {"screenshots": _old_files(config.RUN_DIR, "*.png", cutoff), "logs": _old_files(config.LOG_DIR, "*.jsonl", cutoff),
            "tasks": len(ids), "task_ids": ids}


def forget(hub, task_ids) -> None:
    with hub.lock:
        for tid in task_ids:
            hub.tasks.pop(tid, None)
            hub.events.pop(tid, None)
