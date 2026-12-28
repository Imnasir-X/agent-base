"""Gemini Flash decide(). Same signature as the stub. Set HARNESS_MODEL=gemini.

Uses the generateContent REST API. No SDK. The key stays in GEMINI_API_KEY.
"""
import base64
import json
import os

import config
import gemini_compat
import model_http
from actions import Action
from policy_prompt import parse, pictures
from policy_prompt import prompt as _prompt


def decide(observation, state) -> list[Action]:
    return decide_with_usage(observation, state)[0]


def decide_with_usage(observation, state) -> tuple[list[Action], dict]:
    """Actions plus token usage from usageMetadata, for models.Adapter."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    with open(observation.som_screenshot_path, "rb") as handle:
        image = base64.b64encode(handle.read()).decode()
    payload = _post(key, image, _prompt(observation, state), pictures(state))
    meta = payload.get("usageMetadata") or {}
    usage = {"input_tokens": meta.get("promptTokenCount"), "output_tokens": meta.get("candidatesTokenCount"),
             "model": config.GEMINI_MODEL}
    return _parse(payload), usage


def _post(key: str, image: str, prompt: str, extra: list[str] = ()) -> dict:
    """The screenshot (PNG), then any attached pictures (JPEG), then the prompt."""
    if gemini_compat.enabled():  # GEMINI_ENDPOINT=openai: the key as Authorization: Bearer
        return gemini_compat.generate(config.GEMINI_MODEL, prompt, image, key=key, jpegs=list(extra))
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + config.GEMINI_MODEL + ":generateContent"
    )
    generation = {"responseMimeType": "application/json", "maxOutputTokens": 400}
    if "lite" not in config.GEMINI_MODEL:
        generation["thinkingConfig"] = {"thinkingBudget": 0}
    body = json.dumps({
        "contents": [{"parts": [
            {"inline_data": {"mime_type": "image/png", "data": image}},
            *({"inline_data": {"mime_type": "image/jpeg", "data": jpeg}} for jpeg in extra),
            {"text": prompt},
        ]}],
        "generationConfig": generation,
    }).encode()
    return model_http.post_json(url, json.loads(body), {"x-goog-api-key": key}, "gemini")


def _parse(payload: dict) -> list[Action]:
    parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    return parse("".join(part.get("text") or "" for part in parts if isinstance(part, dict)))
