"""MAI-UI local VLM policy over llama.cpp's OpenAI-compatible endpoint."""
import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

from agent_base import config, mai_ui
from agent_base.actions import Action

_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_replies: list[str] = []
_task: str | None = None
MAX_TOKENS = 256


def decide(observation, state) -> list[Action]:
    return decide_with_usage(observation, state)[0]


def decide_with_usage(observation, state) -> tuple[list[Action], dict]:
    global _task
    if getattr(state, "step", 0) == 0 or state.task != _task:
        _replies.clear()
        _task = state.task
    path = observation.raw_screenshot_path or observation.som_screenshot_path
    with Image.open(path) as image:
        width, height = image.size
    with open(path, "rb") as handle:
        screenshot = base64.b64encode(handle.read()).decode()
    task = state.task
    if state.subgoal and state.subgoal != state.task:
        task += f"\nCurrent subgoal: {state.subgoal}"
    payload = post(messages(task, screenshot, _replies[-config.VLM_HISTORY:] if config.VLM_HISTORY > 0 else []))
    metadata = payload.get("usage") or {}
    usage = {
        "input_tokens": metadata.get("prompt_tokens"),
        "output_tokens": metadata.get("completion_tokens"),
        "model": config.VLM_MODEL,
    }
    text = content(payload)
    try:
        _, actions = mai_ui.parse(text, width, height, focus_id(state, observation.elements), observation.elements)
    except mai_ui.ParseError as exc:
        usage["fallback"] = str(exc)[:200]
        return fallback(state, str(exc)), usage
    _replies.append(text.strip())
    return actions, usage


def messages(task: str, screenshot: str, history: list[str]) -> list[dict]:
    out = [
        {"role": "system", "content": [{"type": "text", "text": mai_ui.SYSTEM_PROMPT}]},
        {"role": "user", "content": [{"type": "text", "text": task}]},
    ]
    out.extend({"role": "assistant", "content": [{"type": "text", "text": reply}]} for reply in history)
    out.append({"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{screenshot}"}},
    ]})
    return out


def focus_id(state, elements: list[dict]) -> int | None:
    text_fields = {int(el["id"]) for el in elements if el.get("tag") in ("input", "textarea")}
    focused = next((int(el["id"]) for el in elements if el.get("focused") and int(el["id"]) in text_fields), None)
    if focused is not None:
        return focused
    failed = (getattr(state, "last_failure", None) or {}).get("action") or {}
    records = list(getattr(state, "completed", None) or []) + ([failed] if failed else [])
    for record in reversed(records):
        params = record.get("params") or {}
        if record.get("type") == "click_element" and int(params.get("id", -1)) in text_fields:
            return int(params["id"])
    return None


def fallback(state, reason: str) -> list[Action]:
    last = (getattr(state, "completed", None) or [{}])[-1]
    if last.get("type") == "wait" and (last.get("params") or {}).get("fallback"):
        return [Action("ask_user", {
            "question": f"The local model gave no usable action twice ({reason[:120]}). What should I do next?",
            "fallback": True,
        })]
    return [Action("wait", {"kind": "fixed", "milliseconds": 1000, "fallback": True})]


def content(payload: dict) -> str:
    choices = payload.get("choices") or [{}]
    message = choices[0].get("message") or {}
    text = message.get("content") or ""
    if isinstance(text, list):
        text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
    return str(text)


def post(chat: list[dict]) -> dict:
    body = json.dumps({
        "model": config.VLM_MODEL,
        "messages": chat,
        "max_tokens": MAX_TOKENS,
        "temperature": 0.0,
        "top_p": 1.0,
        "seed": 42,
    }).encode()
    last = "local VLM request failed"
    for attempt in range(2):
        request = urllib.request.Request(
            config.VLM_URL + "/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            opener = _DIRECT if urllib.parse.urlsplit(request.full_url).hostname in ("127.0.0.1", "localhost", "::1") else None
            response = opener.open(request, timeout=config.VLM_TIMEOUT) if opener else urllib.request.urlopen(request, timeout=config.VLM_TIMEOUT)
            with response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            last = f"local VLM {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"
            if exc.code < 500:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = f"local VLM transport ({config.VLM_URL}): {getattr(exc, 'reason', exc)}"
        except json.JSONDecodeError:
            last = "local VLM returned non-JSON"
        if attempt == 0:
            time.sleep(1)
    raise RuntimeError(last)
