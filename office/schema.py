"""The tool calls a model may make: one JSON object per step, built from the signatures in office/tools.py.

{"tool": name, "args": {...}} or {"done": "short answer"}. Anything else is rejected and never executed."""
import inspect
import json
import math

from openpyxl.utils.cell import range_boundaries

from office.tools import TOOLS

MAX_CELLS = 10_000
_BY_NAME = {"match": "match", "after": "match", "before": "match", "value": "scalar", "text": "str", "body": "text",
            "rows": "rows"}
_BY_TOOL = {("set_text", "text"): "text"}
_BY_ANNOTATION = {str: "str", int: "int", float: "number", bool: "bool", list: "rows"}
_MINIMUM = {"slide": 1, "level": 1, "min_size": 1, "table": 0, "row": 0, "col": 0}


class Invalid(ValueError):
    """The reply is not an allowed call."""


def _type(tool: str, param: inspect.Parameter) -> str:
    if (tool, param.name) in _BY_TOOL:
        return _BY_TOOL[tool, param.name]
    if param.name in _BY_NAME:
        return _BY_NAME[param.name]
    hint = param.annotation
    hint = next((a for a in getattr(hint, "__args__", ()) if a is not type(None)), hint)
    return _BY_ANNOTATION.get(hint, "str")


def params(func) -> dict:
    """{name: (type, required)} without the file itself."""
    found = list(inspect.signature(func).parameters.values())[1:]
    return {p.name: (_type(func.__name__, p), p.default is p.empty) for p in found}


def functions(kind: str) -> dict:
    return {f.__name__: f for f in TOOLS[kind]}


def describe_tools(kind: str) -> str:
    lines = []
    for name, func in functions(kind).items():
        args = ", ".join(f"{p}: {t}{'' if need else ' (optional)'}" for p, (t, need) in params(func).items())
        doc = " ".join((func.__doc__ or "").split())
        lines.append(f"- {name}({args}) {doc}".rstrip())
    return "\n".join(lines)


def _scalar(value) -> bool:
    if isinstance(value, float):
        return math.isfinite(value)
    return value is None or isinstance(value, (str, int))


def _fits(kind: str, value) -> bool:
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    return {"str": isinstance(value, str), "int": number and isinstance(value, int), "number": number and math.isfinite(value),
            "bool": isinstance(value, bool), "scalar": _scalar(value),
            "match": (isinstance(value, str) and bool(value.strip())) or (_fits_index(value)),
            "text": isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value)),
            "rows": isinstance(value, list) and bool(value) and all(
                isinstance(r, list) and r and all(_scalar(v) for v in r) for r in value)}[kind]


def _fits_index(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def check_args(kind: str, tool: str, args) -> dict:
    """The arguments, validated; optional ones given as null are dropped."""
    if tool not in functions(kind):
        raise Invalid(f"unknown tool for a {kind} file: {tool!r}")
    if not isinstance(args, dict):
        raise Invalid("args must be an object")
    spec = params(functions(kind)[tool])
    extra, missing = set(args) - set(spec), [n for n, (_, need) in spec.items() if need and n not in args]
    if extra or missing:
        raise Invalid(f"{tool}: unknown args {sorted(extra)}, missing args {missing}")
    clean = {}
    for name, value in args.items():
        wanted, need = spec[name]
        if value is None and not need:
            continue
        if not _fits(wanted, value):
            raise Invalid(f"{tool}: {name} must be {wanted}")
        if name in _MINIMUM and value < _MINIMUM[name]:
            raise Invalid(f"{tool}: {name} must be at least {_MINIMUM[name]}")
        if name in ("ref", "data", "categories", "cell", "anchor"):
            _check_range(tool, name, value)
        clean[name] = value
    return clean


def _check_range(tool: str, name: str, value: str) -> None:
    try:
        low_col, low_row, high_col, high_row = range_boundaries(value)
        size = (high_col - low_col + 1) * (high_row - low_row + 1)
    except (ValueError, TypeError):
        raise Invalid(f"{tool}: {name} is not a cell or range") from None
    if size > (1 if name in ("cell", "anchor") else MAX_CELLS):
        raise Invalid(f"{tool}: {name} covers too many cells")


def parse(reply: str, kind: str) -> tuple[str, object]:
    """("done", answer) or ("call", (tool, args))."""
    text = (reply or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, RecursionError):
        raise Invalid("reply is not one JSON object") from None
    if isinstance(data, dict) and set(data) == {"done"} and isinstance(data["done"], str):
        return "done", data["done"]
    if isinstance(data, dict) and set(data) == {"tool", "args"} and isinstance(data["tool"], str):
        return "call", (data["tool"], check_args(kind, data["tool"], data["args"]))
    raise Invalid('reply must be {"tool": name, "args": {...}} or {"done": "answer"}')
