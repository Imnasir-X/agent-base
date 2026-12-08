"""Qwen3-VL through Ollama's local multimodal chat API."""
import base64
import json
import urllib.error
import urllib.request

from agent_base import config
from agent_base.actions import Action
from agent_base.model_gemini import _parse
from agent_base.model_qwen import _ask, _reply


def decide(observation, state) -> list[Action]:
    if state.subgoal == "done":
        return [Action("done", {})]
    with open(observation.som_screenshot_path, "rb") as image_file:
        image = base64.b64encode(image_file.read()).decode()
    body = json.dumps({
        "model": config.OLLAMA_MODEL,
        "messages": [{
            "role": "user",
            "content": _ask(observation, state),
            "images": [image],
        }],
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": 400, "num_ctx": 4096},
    }).encode()
    request = urllib.request.Request(
        config.OLLAMA_URL + "/api/chat",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            payload = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:240]
        raise RuntimeError(f"ollama {exc.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"ollama transport: {getattr(exc, 'reason', exc)}") from None
    return _parse({"candidates": [{"content": {"parts": [{"text": _reply(payload)}]}}]})
