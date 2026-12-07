"""A small library of reusable, parameterised action macros (skills.json).

Each skill names typed params (skill_params.py) and a list of steps with
{placeholders}; a {"for_each": <field_map>} step repeats its inner steps with
{key} and {value}. install() registers every skill as a composite action, so a
policy can return {"type": "composite", "name": "login", "params": {...}}.
expand() is pure and validates params and every step, so the approver checks
every step of a skill before it runs. Skills marked requires_approval
(submit, delete, checkout, pay) always pause for a person.
The planner offers skills whose name or trigger words appear in the task.

    python skills.py list | show NAME | check
"""
import json
import re
import sys
from pathlib import Path

import config
from actions import Action, register_composite
from skill_params import SAMPLES, check_params, check_skill

_SLOT = re.compile(r"^\{(\w+)\}$")
_CACHE: dict[Path, dict] = {}
MAX_OFFERED = 6


def library(path: Path | None = None) -> dict[str, dict]:
    path = path or (config.ROOT / "skills.json")
    if path not in _CACHE:
        _CACHE[path] = load(json.loads(path.read_text(encoding="utf-8")))
    return _CACHE[path]


def load(items: list[dict]) -> dict[str, dict]:
    """Check every entry (shape, safety flag, and a dry expansion) and index by name."""
    lib: dict[str, dict] = {}
    for item in items:
        check_skill(item)
        if item["name"] in lib:
            raise ValueError(f"duplicate skill {item['name']!r}")
        lib[item["name"]] = item
    for name, item in lib.items():
        expand(name, {key: SAMPLES[kind] for key, kind in item["params"].items()}, lib)
    return lib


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


def _raw_steps(skill: dict, params: dict) -> list[dict]:
    out = []
    for step in skill["steps"]:
        if "for_each" in step:
            for key, value in params[step["for_each"]].items():
                out += [{"type": inner["type"], "params": _fill(inner.get("params") or {}, {"key": key, "value": value})}
                        for inner in step["steps"]]
        else:
            out.append({"type": step["type"], "params": _fill(step.get("params") or {}, params)})
    return out


def expand(name: str, params: dict, lib: dict | None = None) -> list[Action]:
    from action_schema import validate
    skill = (lib or library()).get(name)
    if skill is None:
        raise KeyError(f"unknown skill {name!r}")
    return [validate(step) for step in _raw_steps(skill, check_params(skill, params))]


def requires_approval(name: str, lib: dict | None = None) -> bool:
    """True for irreversible skills, and for names that are not skills at all."""
    skill = (lib or library()).get(name)
    return skill is None or bool(skill.get("requires_approval"))


def install(lib: dict | None = None) -> list[str]:
    lib = lib or library()
    for name in lib:
        register_composite(name)(lambda page, params, _n=name: expand(_n, params, lib))
    return sorted(lib)


def _score(item: dict, text: str, words: set) -> int:
    name = item["name"]
    score = 3 if name in words or name.replace("_", " ") in text else 0
    for trigger in item.get("triggers") or []:
        trigger = str(trigger).lower()
        score += (trigger in text) if " " in trigger else (trigger in words)
    return score


def for_task(task: str, lib: dict | None = None, limit: int = MAX_OFFERED) -> list[dict]:
    """Skills whose name or triggers appear in the task, best match first."""
    text = " ".join(re.findall(r"\w+", (task or "").lower()))
    words = set(text.split())
    scored = [(_score(item, text, words), item) for item in (lib or library()).values()]
    ranked = sorted((pair for pair in scored if pair[0]), key=lambda pair: (-pair[0], pair[1]["name"]))
    return [{"name": item["name"], "description": item["description"], "params": item["params"],
             "requires_approval": bool(item.get("requires_approval"))} for _, item in ranked[:limit]]


def describe(lib: dict | None = None) -> list[str]:
    """One line per skill: name, params, approval flag, description."""
    lines = []
    for name, item in sorted((lib or library()).items()):
        params = ", ".join(f"{key}:{kind}" for key, kind in item["params"].items())
        flag = " [approval]" if item.get("requires_approval") else ""
        lines.append(f"{name}({params}){flag} - {item['description']}")
    return lines


def main(argv: list[str]) -> int:
    command = argv[0] if argv else "list"
    if command == "list":
        print("\n".join(describe()))
    elif command == "show" and len(argv) > 1 and argv[1] in library():
        print(json.dumps(library()[argv[1]], indent=2, ensure_ascii=False))
    elif command == "check":
        print(f"ok: {len(library())} skills")
    else:
        print("usage: python skills.py list | show NAME | check", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
