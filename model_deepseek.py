"""DeepSeek decide(). Same signature as the stub. Set HARNESS_MODEL=deepseek.

Uses DeepSeek's Chat Completions API over stdlib urllib; no SDK. The key stays in DEEPSEEK_API_KEY (in a cloud
session the network proxy adds it, and the variable holds a placeholder).
  DEEPSEEK_MODEL   model name, default deepseek-flash (V4.1 Flash, which reads images)
  DEEPSEEK_EFFORT  none (default: no thinking, fast and cheap), low, high or max
The model gets what Gemini gets (policy_prompt.py): the fixed rules as the system message, then the numbered
screenshot, the person's pictures, and this turn's state, elements and page text. The rules come first and never
change, so DeepSeek's prompt cache can serve them. Images may only sit in a user message (elsewhere the API
answers 400). JSON mode sometimes returns a blank or cut reply: that is asked again once, then it is a model error.
"""
import base64
import os

import config
import model_http
from actions import Action
from policy_prompt import RULES, parse, pictures, turn

URL = "https://api.deepseek.com/chat/completions"
EFFORTS = ("none", "low", "high", "max")
THINKING_TOKENS = 8000  # thinking counts toward max_tokens: leave room for it, or the answer comes back empty


def key() -> str:
    found = os.environ.get("DEEPSEEK_API_KEY")
    if not found:
        raise RuntimeError("DEEPSEEK_API_KEY is not set")
    return found


def chat(content, system: str | None = None, max_tokens: int = 400, json_out: bool = True, timeout: float = 150) -> dict:
    """One completion; content is text or a list of parts. Returns the API's payload."""
    effort = os.environ.get("DEEPSEEK_EFFORT", "none").lower()
    if effort not in EFFORTS:
        raise RuntimeError(f"DEEPSEEK_EFFORT must be one of {', '.join(EFFORTS)}, not {effort!r}")
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
    body = {"model": config.DEEPSEEK_MODEL, "messages": messages, "reasoning_effort": effort,
            "max_tokens": max_tokens + (0 if effort == "none" else THINKING_TOKENS)}
    if json_out:
        body["response_format"] = {"type": "json_object"}
    return model_http.post_json(URL, body, {"Authorization": "Bearer " + key()}, "deepseek", timeout=timeout)


def text_of(payload: dict) -> str:
    return ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


def decide(observation, state) -> list[Action]:
    return decide_with_usage(observation, state)[0]


def decide_with_usage(observation, state) -> tuple[list[Action], dict]:
    with open(observation.som_screenshot_path, "rb") as handle:
        shot = base64.b64encode(handle.read()).decode()
    urls = ["data:image/png;base64," + shot] + ["data:image/jpeg;base64," + jpeg for jpeg in pictures(state)]
    content = [{"type": "image_url", "image_url": {"url": url}} for url in urls]
    content.append({"type": "text", "text": turn(observation, state)})
    usage = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "model": config.DEEPSEEK_MODEL}
    for attempt in (1, 2):
        payload = chat(content, system=RULES)
        meta = payload.get("usage") or {}
        for ours, theirs in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens"),
                             ("cached_tokens", "prompt_cache_hit_tokens")):
            usage[ours] += meta.get(theirs) or 0  # both tries are billed
        try:
            return parse(text_of(payload)), usage
        except ValueError as exc:
            if attempt == 2:
                raise
            usage["fallback"] = f"asked again: {str(exc)[:160]}"
