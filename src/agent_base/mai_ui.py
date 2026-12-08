"""MAI-UI's tool-call format and normalized screenshot coordinate conversion."""
import json
import re

from agent_base import grounding
from agent_base.actions import Action

SCALE = 999

SYSTEM_PROMPT = """You are a GUI agent controlling a desktop browser page. You are given a task,
your action history, and a screenshot. Choose one next action to complete the task.

Return a <thinking>...</thinking> section followed by:
<tool_call>{"name":"mobile_use","arguments":{...}}</tool_call>

Allowed actions:
{"action":"click","coordinate":[x,y]}
{"action":"type","text":"text"}
{"action":"swipe","direction":"up or down"}
{"action":"system_button","button":"enter"}
{"action":"wait"}
{"action":"terminate","status":"success or fail"}
{"action":"ask_user","text":"question"}

Click coordinates use the screenshot's normalized 0-999 grid. Return exactly one action.
Do not submit payments, delete data, or perform other irreversible actions without approval.
"""


class ParseError(ValueError):
    pass


def split(text: str) -> tuple[str, dict]:
    text = (text or "").strip()
    if "</think>" in text and "</thinking>" not in text:
        text = "<thinking>" + text.replace("</think>", "</thinking>")
    thought = re.search(r"<thinking>(.*?)</thinking>", text, re.DOTALL)
    call = re.search(r"<tool_call>(.*?)</tool_call>", text, re.DOTALL)
    if not call:
        raise ParseError(f"no <tool_call>: {text[:160]}")
    try:
        data = json.loads(call.group(1).strip().strip("`").strip())
    except json.JSONDecodeError:
        raise ParseError(f"tool_call json: {call.group(1)[:160]}") from None
    if not isinstance(data, dict) or not isinstance(data.get("arguments"), dict):
        raise ParseError(f"tool_call shape: {call.group(1)[:160]}")
    return (thought.group(1).strip() if thought else ""), data


def to_page(coordinate, width: float, height: float) -> tuple[float, float]:
    if not isinstance(coordinate, (list, tuple)) or len(coordinate) not in (2, 4):
        raise ParseError(f"coordinate: {coordinate!r}")
    try:
        values = [float(value) for value in coordinate]
    except (TypeError, ValueError):
        raise ParseError(f"coordinate: {coordinate!r}") from None
    if any(value < 0 or value > SCALE for value in values):
        raise ParseError(f"coordinate outside 0-{SCALE}: {coordinate!r}")
    if len(values) == 4:
        x, y = (values[0] + values[2]) / 2, (values[1] + values[3]) / 2
    else:
        x, y = values
    return round(min(x / SCALE * width, width - 1), 1), round(min(y / SCALE * height, height - 1), 1)


def to_actions(args: dict, width: float, height: float, focused_id: int | None,
               elements: list[dict]) -> list[Action]:
    kind = args.get("action")
    if kind == "click":
        x, y = to_page(args.get("coordinate"), width, height)
        target = grounding.snap(x, y, elements)
        if target is None:
            raise ParseError("click coordinate did not match an observed control")
        return [Action("click_element", {"id": int(target["id"]), "grounded_by": "vlm_snap"})]
    if kind == "type":
        if focused_id is None:
            raise ParseError("type with no focused text field")
        text = str(args.get("text", ""))
        submit = text.endswith("\n")
        return [Action("type", {
            "id": focused_id, "text": text.rstrip("\n"), "submit": submit,
        })]
    if kind == "swipe" and args.get("direction") in ("up", "down"):
        direction = "down" if args["direction"] == "up" else "up"
        return [Action("scroll", {"direction": direction})]
    if kind == "system_button" and str(args.get("button", "")).lower() == "enter":
        return [Action("key", {"key": "Enter"})]
    if kind == "wait":
        return [Action("wait", {"kind": "fixed", "milliseconds": 1000})]
    if kind == "terminate" and str(args.get("status", "")).lower() == "success":
        return [Action("done", {})]
    if kind == "ask_user":
        question = str(args.get("text", "")).strip()
        if not question:
            raise ParseError("ask_user without text")
        return [Action("ask_user", {"question": question})]
    if kind == "terminate" and str(args.get("status", "")).lower() == "fail":
        return [Action("ask_user", {"question": "MAI-UI reported that it could not complete the task. What should I do?"})]
    raise ParseError(f"unsupported MAI-UI action: {json.dumps(args)[:120]}")


def parse(text: str, width: float, height: float, focused_id: int | None,
          elements: list[dict]) -> tuple[str, list[Action]]:
    thinking, call = split(text)
    return thinking, to_actions(call["arguments"], width, height, focused_id, elements)
