"""Local Qwen3-VL-2B-Instruct. Same decide() signature as the stub.

This machine has no GPU and cannot load the 4 GB checkpoint. HARNESS_MODEL=qwen
posts the SoM image to a llama-server at config.QWEN_URL. The server is started
outside this module. The model returns text. Clicks still go out as element ids.
"""
import base64
import json
import re
import urllib.error
import urllib.request

from agent_base import config
from agent_base.actions import Action
from agent_base.model_gemini import _parse, _prompt

_EXAMPLE = 'Return only JSON {"actions":[{"type":"click_element","params":{"id":1}}]}. '


def _ask(observation, state) -> str:
    """The shared prompt's click example is not an answer. A small model copies it."""
    text = _prompt(observation, state)
    plain = (
        "Return only JSON. Use ids and values from State and Elements. "
        "A click does not fill a field. Use type or select with the value from state.fields. "
    )
    return text.replace(_EXAMPLE, plain, 1)


def _reply(payload) -> str:
    message = ((payload.get("choices") or [{}])[0].get("message") or payload.get("message") or {})
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "".join(part.get("text") or "" for part in content if isinstance(part, dict))
    text = re.sub(r"<think>.*?</think>", "", str(content), flags=re.S).strip()
    start = next((i for i, ch in enumerate(text) if ch in "{["), None)
    if start is None:
        return text
    try:
        obj, _end = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError:
        return text
    return json.dumps(_coerce(obj))


def _coerce(obj):
    """Accept action-as-name. The shared parser wants type inside actions."""
    if isinstance(obj, list):
        return [_coerce(item) for item in obj]
    if not isinstance(obj, dict):
        return obj
    next_action = obj.get("next_action")
    if "type" not in obj and isinstance(next_action, str):
        return {"type": next_action, "params": obj.get("params") or {}}
    if "type" not in obj and isinstance(next_action, dict):
        return _coerce(next_action)
    if "type" not in obj and isinstance(obj.get("action"), str):
        obj = {"type": obj["action"], "params": obj.get("params") or {}}
    for key in ("actions", "action"):
        value = obj.get(key)
        if isinstance(value, list):
            obj = dict(obj)
            obj[key] = [_coerce(item) for item in value]
        elif isinstance(value, dict):
            obj = dict(obj)
            obj[key] = _coerce(value)
    return obj


def decide(observation, state):
    if state.subgoal == "done":
        return [Action("done", {})]
    path = str(observation.som_screenshot_path)
    mime = "image/jpeg" if path.lower().endswith((".jpg", ".jpeg")) else "image/png"
    image = base64.b64encode(open(path, "rb").read()).decode()
    body = json.dumps({
        "temperature": 0,
        "max_tokens": 400,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image}"}},
                {"type": "text", "text": _ask(observation, state)},
            ],
        }],
    }).encode()
    request = urllib.request.Request(
        config.QWEN_URL.rstrip("/") + "/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            payload = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:240]
        raise RuntimeError(f"qwen {exc.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"qwen transport: {getattr(exc, 'reason', exc)}") from None
    return _parse({"candidates": [{"content": {"parts": [{"text": _reply(payload)}]}}]})
