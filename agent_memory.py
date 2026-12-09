"""Opt-in episodic memory: a JSONL store of past trajectories.

Off unless HARNESS_MEMORY=1. After an episode, record() appends the task,
the site (host + path of the start page), success, and the completed steps
(secrets scrubbed). recall() returns the steps of past successful episodes
for the same task on the same site, newest first; hints() turns them into
short lines the planner puts in the model prompt. Leave it off for scored
evals: remembered answers across runs would inflate the score.
"""
import json
import os
import time
from pathlib import Path
from urllib.parse import urlparse

import config
from logger import scrub


def enabled() -> bool:
    return os.environ.get("HARNESS_MEMORY", "0") == "1"


def store_path() -> Path:
    return Path(os.environ.get("HARNESS_MEMORY_PATH") or (config.ROOT / "memory" / "episodes.jsonl"))


def site(url: str) -> str:
    parsed = urlparse(url or "")
    return f"{(parsed.hostname or '').lower()}{parsed.path or '/'}"


def _norm(task: str) -> str:
    return " ".join((task or "").lower().split())


def record(task: str, url: str, steps, success: bool, path: Path | None = None) -> None:
    path = path or store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = [{"type": s.get("type"), "params": s.get("params") or {}} for s in steps or [] if s.get("success", True)]
    row = {"ts": int(time.time()), "task": _norm(task), "site": site(url), "success": bool(success), "steps": scrub(kept)}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def recall(task: str, url: str, k: int = 1, path: Path | None = None) -> list[list[dict]]:
    path = path or store_path()
    if not path.exists():
        return []
    want = (_norm(task), site(url))
    hits = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("success") and (row.get("task"), row.get("site")) == want:
            hits.append(row["steps"])
    return list(reversed(hits))[:k]


def _line(step: dict) -> str:
    params = step.get("params") or {}
    label = params.get("text") or params.get("field") or params.get("option") or params.get("key") or ""
    if step.get("type") == "type":
        return f"type {params.get('text', '')!r} into {params.get('field', 'the field')}"
    return f"{step.get('type')} {label!r}".strip()


def hints(task: str, url: str, path: Path | None = None) -> list[str]:
    """Labels, not ids: ids are re-stamped every turn and may differ next time."""
    found = recall(task, url, 1, path)
    return [_line(step) for step in found[0]] if found else []
