"""Lessons: memory the feedback loop writes after analysing failures.

Off unless HARNESS_LESSONS=1. A lesson is keyed by the normalised task and the
site (host + path), like agent_memory, and holds element signatures to avoid:
the element's visible label plus its ordinal among elements with that label
(ids are re-stamped every turn, signatures survive). apply() drops avoided
elements from the observation before the policy sees them, and hints() gives
model policies the same lessons as prompt lines.

Lessons are learned from the eval's own fixtures, so a score with lessons on is
a "did the loop fix what it saw" number, never a generalisation score.
"""
import dataclasses
import json
import os
from pathlib import Path

import config
from agent_memory import _norm, site


def enabled() -> bool:
    return os.environ.get("HARNESS_LESSONS", "0") == "1"


def store_path() -> Path:
    return Path(os.environ.get("HARNESS_LESSONS_PATH") or (config.ROOT / "feedback" / "lessons.json"))


def load(path: Path | None = None) -> dict:
    path = path or store_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def save(data: dict, path: Path | None = None) -> Path:
    path = path or store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def key(task: str, url: str) -> str:
    return f"{_norm(task)} @ {site(url)}"


def signatures(elements: list[dict]) -> dict[int, dict]:
    """id -> {"text", "nth"}: nth counts earlier elements with the same label."""
    seen: dict[str, int] = {}
    out = {}
    for el in elements:
        label = (el.get("text") or "").strip().lower()
        out[el["id"]] = {"text": label, "nth": seen.get(label, 0)}
        seen[label] = seen.get(label, 0) + 1
    return out


def add_avoid(data: dict, task: str, url: str, sig: dict, why: str) -> bool:
    entry = data.setdefault(key(task, url), {"avoid": []})
    if any(a["text"] == sig["text"] and a["nth"] == sig["nth"] for a in entry["avoid"]):
        return False
    entry["avoid"].append({**sig, "why": why})
    return True


def for_task(task: str, url: str, data: dict | None = None) -> list[dict]:
    data = load() if data is None else data
    return list((data.get(key(task, url)) or {}).get("avoid", []))


def apply(observation, task: str, data: dict | None = None):
    """Return a copy of the observation without the avoided elements."""
    avoid = for_task(task, observation.url, data)
    if not avoid:
        return observation
    sigs = signatures(observation.elements)
    banned = {(a["text"], a["nth"]) for a in avoid}
    kept = [el for el in observation.elements if (sigs[el["id"]]["text"], sigs[el["id"]]["nth"]) not in banned]
    return dataclasses.replace(observation, elements=kept)


def hints(task: str, url: str, data: dict | None = None) -> list[str]:
    return [f"avoid the {a['nth'] + 1}{_suffix(a['nth'] + 1)} element labelled {a['text']!r} ({a['why']})"
            for a in for_task(task, url, data)]


def _suffix(n: int) -> str:
    return {1: "st", 2: "nd", 3: "rd"}.get(n if n < 20 else n % 10, "th")
