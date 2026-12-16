"""MAI-UI prompt and output parsing. Pure: no HTTP, no browser.

Format follows Tongyi-MAI/MAI-UI (MAI-UI/src/prompt.py, mai_naivigation_agent.py):
the reply is <thinking>...</thinking> then <tool_call>{"name": "mobile_use",
"arguments": {...}}</tool_call>, and every coordinate is an integer on a 0-999
grid over the screenshot (SCALE_FACTOR = 999; a 4-number box means its centre).
The official prompt targets Android; the web copy below drops the `open` action
and the app list and keeps everything else as written.
parse() turns a reply into harness action dicts with page-pixel coordinates.
Anything it cannot map raises ParseError; the caller turns that into a safe action.
"""
import json
import re

SCALE = 999

SYSTEM_PROMPT = """You are a GUI agent. You are given a task and your action history, with screenshots. \
You need to perform the next action to complete the task.

## Output Format
For each function call, return the thinking process in <thinking> </thinking> tags, and a json object with \
function name and arguments within <tool_call></tool_call> XML tags:
```
<thinking>
...
</thinking>
<tool_call>
{"name": "mobile_use", "arguments": <args-json-object>}
</tool_call>
```

## Action Space

{"action": "click", "coordinate": [x, y]}
{"action": "long_press", "coordinate": [x, y]}
{"action": "type", "text": ""}
{"action": "swipe", "direction": "up or down or left or right", "coordinate": [x, y]} # "coordinate" is optional. \
Use the "coordinate" if you want to swipe a specific UI element.
{"action": "drag", "start_coordinate": [x1, y1], "end_coordinate": [x2, y2]}
{"action": "system_button", "button": "button_name"} # Options: back, home, menu, enter
{"action": "wait"}
{"action": "terminate", "status": "success or fail"}
{"action": "answer", "text": "xxx"} # Use escape characters \\', \\", and \\n in text part to ensure we can parse \
the text in normal python string format.
{"action": "ask_user", "text": "xxx"} # you can ask user for more information to complete the task.
{"action": "double_click", "coordinate": [x, y]}

## Note
- The screen is a web page in a desktop browser.
- Write a small plan and finally summarize your next action (with its target element) in one sentence in \
<thinking></thinking> part.
"""


class ParseError(ValueError):
    pass


def split(text: str) -> tuple[str, dict]:
    """(thinking, tool_call dict). Accepts </think> like the official parser."""
    text = (text or "").strip()
    if "</think>" in text and "</thinking>" not in text:
        text = "<thinking>" + text.replace("</think>", "</thinking>")
    thought = re.search(r"<thinking>(.*?)</thinking>", text, re.DOTALL)
    call = re.search(r"<tool_call>(.*?)</tool_call>", text, re.DOTALL)
    if not call:
        raise ParseError(f"no <tool_call>: {text[:160]}")
    body = call.group(1).strip().strip("`").strip()
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        raise ParseError(f"tool_call json: {body[:160]}") from None
    if not isinstance(data, dict) or not isinstance(data.get("arguments"), dict):
        raise ParseError(f"tool_call shape: {body[:160]}")
    return (thought.group(1).strip() if thought else ""), data


def to_page(coord, width: float, height: float) -> tuple[float, float]:
    """0-999 grid point (or [x1,y1,x2,y2] box) -> page pixels, clamped to the viewport."""
    if not isinstance(coord, (list, tuple)) or len(coord) not in (2, 4):
        raise ParseError(f"coordinate: {coord!r}")
    try:
        nums = [float(n) for n in coord]
    except (TypeError, ValueError):
        raise ParseError(f"coordinate: {coord!r}") from None
    if any(n < 0 or n > SCALE + 1 for n in nums):
        raise ParseError(f"coordinate off the 0-{SCALE} grid: {coord!r}")
    x, y = (nums[0], nums[1]) if len(nums) == 2 else ((nums[0] + nums[2]) / 2, (nums[1] + nums[3]) / 2)
    px = min(x / SCALE * width, width - 1)
    py = min(y / SCALE * height, height - 1)
    return round(px, 1), round(py, 1)


def to_actions(args: dict, width: float, height: float, focus_id: int | None) -> list[dict]:
    """One MAI-UI action -> harness action dicts. focus_id is the field clicked last."""
    kind = args.get("action")
    if kind == "click":
        x, y = to_page(args.get("coordinate"), width, height)
        return [{"type": "click_xy", "x": x, "y": y}]
    if kind == "type":
        text = str(args.get("text", ""))
        if focus_id is None:
            raise ParseError("type with no focused field (no earlier click on an element)")
        submit = text.endswith("\n")
        return [{"type": "type", "id": focus_id, "text": text.rstrip("\n"), "submit": submit}]
    if kind == "swipe" and args.get("direction") in ("up", "down"):
        # MAI-UI swipes move the finger; swiping up scrolls the page down.
        return [{"type": "scroll", "direction": "down" if args["direction"] == "up" else "up"}]
    if kind == "system_button" and str(args.get("button", "")).lower() == "enter":
        return [{"type": "key", "key": "Enter"}]
    if kind == "system_button" and str(args.get("button", "")).lower() == "back":
        return [{"type": "back"}]
    if kind == "wait":
        return [{"type": "wait", "kind": "fixed", "milliseconds": 1000}]
    if kind == "terminate":
        return [{"type": "done", "status": str(args.get("status", ""))}]
    if kind == "answer":
        return [{"type": "done", "answer": str(args.get("text", ""))}]
    if kind == "ask_user":
        question = str(args.get("text", "")).strip()
        if not question:
            raise ParseError("ask_user without text")
        return [{"type": "ask_user", "question": question}]
    raise ParseError(f"unsupported MAI-UI action: {json.dumps(args)[:120]}")


def parse(text: str, width: float, height: float, focus_id: int | None = None) -> tuple[str, list[dict]]:
    thinking, call = split(text)
    return thinking, to_actions(call["arguments"], width, height, focus_id)
