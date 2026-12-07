"""Typed skill parameters and the library checks that run when skills.json loads.

Each skill declares its params as {"name": "type"}. check_params() turns raw
values into typed ones or raises SkillParamError, so a bad value never reaches
a step. A secret_ref is the NAME of a vault secret, never the secret itself.
check_skill() refuses a library entry that is malformed, names an undeclared
placeholder, or looks irreversible without requires_approval.
"""
import datetime
import re

_REF = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
_SLOT = re.compile(r"^\{(\w+)\}$")
IRREVERSIBLE = ("submit", "checkout", "delete", "pay", "payment", "purchase", "buy", "order", "send", "remove")
MAX_TEXT = 2000
MAX_FIELDS = 30


class SkillParamError(ValueError):
    pass


def _element_id(name, value):
    if isinstance(value, bool) or not (isinstance(value, int) or (isinstance(value, str) and value.isdigit())):
        raise SkillParamError(f"{name}: element id must be a positive integer")
    if int(value) < 1:
        raise SkillParamError(f"{name}: element id must be >= 1")
    return int(value)


def _text(name, value):
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise SkillParamError(f"{name}: text must be a string of at most {MAX_TEXT} characters")
    return value


def _secret_ref(name, value):
    if not isinstance(value, str) or not _REF.match(value):
        raise SkillParamError(f"{name}: secret_ref must be a vault secret name like LOGIN_USER, not a value")
    return value


def _date(name, value):
    try:
        if not (isinstance(value, str) and _DATE.match(value)):
            raise ValueError
        datetime.date.fromisoformat(value)
    except ValueError:
        raise SkillParamError(f"{name}: date must be a real YYYY-MM-DD date") from None
    return value


def _field_map(name, value):
    if not isinstance(value, dict) or not 1 <= len(value) <= MAX_FIELDS:
        raise SkillParamError(f"{name}: field_map must map 1-{MAX_FIELDS} element ids to text")
    return {_element_id(f"{name} key", key): _text(f"{name}[{key}]", text) for key, text in value.items()}


TYPES = {"element_id": _element_id, "text": _text, "secret_ref": _secret_ref, "date": _date, "field_map": _field_map}
SAMPLES = {"element_id": 1, "text": "x", "secret_ref": "SAMPLE", "date": "2026-01-01", "field_map": {1: "x"}}


def check_params(skill: dict, params: dict | None) -> dict:
    """Typed copy of params. Missing -> KeyError, unknown or ill-typed -> SkillParamError."""
    params = dict(params or {})
    spec = skill.get("params") or {}
    unknown = sorted(set(params) - set(spec))
    if unknown:
        raise SkillParamError(f"skill {skill['name']!r} has no param {unknown[0]!r}")
    for key in spec:
        if key not in params:
            raise KeyError(f"skill param {key!r} missing")
    return {key: TYPES[kind](key, params[key]) for key, kind in spec.items()}


def _slots(value, found: set):
    if isinstance(value, str) and _SLOT.match(value):
        found.add(_SLOT.match(value).group(1))
    elif isinstance(value, dict):
        for item in value.values():
            _slots(item, found)
    return found


def irreversible(skill: dict) -> bool:
    words = set(skill["name"].split("_")) | {str(t).lower() for t in skill.get("triggers") or []}
    return any(word in words for word in IRREVERSIBLE)


def check_skill(skill: dict) -> None:
    """Raise SkillParamError when a library entry is malformed or unsafe."""
    name = str(skill.get("name") or "")
    if not _NAME.match(name):
        raise SkillParamError(f"bad skill name {name!r}")
    if not skill.get("description") or not skill.get("steps"):
        raise SkillParamError(f"{name}: needs a description and at least one step")
    spec = skill.get("params")
    if not isinstance(spec, dict) or any(kind not in TYPES for kind in spec.values()):
        raise SkillParamError(f"{name}: params must map names to one of {sorted(TYPES)}")
    if irreversible(skill) and skill.get("requires_approval") is not True:
        raise SkillParamError(f"{name}: irreversible skills must set requires_approval")
    for step in skill["steps"]:
        if "for_each" in step:
            if spec.get(step["for_each"]) != "field_map":
                raise SkillParamError(f"{name}: for_each must name a field_map param")
            used = set().union(*(_slots(inner.get("params") or {}, set()) for inner in step.get("steps") or []))
            allowed = {"key", "value"}
        else:
            used, allowed = _slots(step.get("params") or {}, set()), set(spec)
        if used - allowed:
            raise SkillParamError(f"{name}: undeclared placeholder {sorted(used - allowed)[0]!r}")
