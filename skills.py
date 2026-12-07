"""A small library of reusable action macros (skills.json).

Each skill is a named list of steps with {placeholders}. install() registers
every skill as a composite action, so a policy can return
{"type": "composite", "name": "type_and_submit", "params": {"id": 3, "text": "Ada"}}.
expand() is pure, so the approver checks every step of a skill before it runs.
The planner offers only skills whose triggers match the task words.
"""
import json
import re
from pathlib import Path

import config
from actions import Action, register_composite

_SLOT = re.compile(r"^\{(\w+)\}$")


_CACHE: dict[Path, dict] = {}


def library(path: Path | None = None) -> dict[str, dict]:
    path = path or (config.ROOT / "skills.json")
    if path not in _CACHE:
        _CACHE[path] = {item["name"]: item for item in json.loads(path.read_text(encoding="utf-8"))}
    return _CACHE[path]


def _fill(value, params: dict):
    if isinstance(value, str):
        match = _SLOT.match(value)
        if match:
            if match.group(1) not in params:
                raise KeyError(f"skill param {match.group(1)!r} missing")
            return params[match.group(1)]
        return value
    if isinstance(value, dict):
        return {key: _fill(item, params) for key, item in value.items()}
    return value


def expand(name: str, params: dict, lib: dict | None = None) -> list[Action]:
    from action_schema import validate
    skill = (lib or library()).get(name)
    if skill is None:
        raise KeyError(f"unknown skill {name!r}")
    return [validate({"type": step["type"], "params": _fill(step.get("params") or {}, params or {})})
            for step in skill["steps"]]


def install(lib: dict | None = None) -> list[str]:
    lib = lib or library()
    for name in lib:
        register_composite(name)(lambda page, params, _n=name: expand(_n, params, lib))
    return sorted(lib)


def for_task(task: str, lib: dict | None = None) -> list[dict]:
    words = set(re.findall(r"\w+", (task or "").lower()))
    return [{"name": item["name"], "description": item["description"], "params": item["params"]}
            for item in (lib or library()).values() if words & set(item.get("triggers") or [])]
