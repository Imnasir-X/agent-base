"""Gemini Flash decide(). Same signature as the stub. Set HARNESS_MODEL=gemini.

Uses the generateContent REST API. No SDK. The key stays in GEMINI_API_KEY.
"""
import base64
import json
import os

import config
import gemini_compat
import model_http
import model_spare
from actions import Action
from policy_prompt import parse, pictures
from policy_prompt import prompt as _prompt


GRID = "with x and y from 0 to 1000 across and down the screenshot"  # how Gemini points, whatever it is told


def on_page(actions: list[Action]) -> list[Action]:
    """Points from the 0-1000 grid to page pixels. Read as pixels, a click by position missed by a fifth of the screen."""
    size = (config.VIEWPORT["width"], config.VIEWPORT["height"])
    out = []
    for action in actions:
        params = dict(action.params or {})
        if action.type == "click_xy":
            for name, length in zip(("x", "y"), size):
                try:
                    params[name] = round(min(max(float(params[name]), 0), 999) * length / 1000, 1)
                except (KeyError, TypeError, ValueError):
                    pass  # the schema says what is wrong with it
        out.append(Action(action.type, params))
    return out


def decide(observation, state) -> list[Action]:
    return decide_with_usage(observation, state)[0]


def decide_with_usage(observation, state) -> tuple[list[Action], dict]:
    """Actions plus token usage from usageMetadata, for models.Adapter."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    with open(observation.som_screenshot_path, "rb") as handle:
        image = base64.b64encode(handle.read()).decode()
    prompt, extra = _prompt(observation, state).replace("with screenshot pixel x and y", GRID), pictures(state)

    def send(model):
        payload = _post(key, image, prompt, extra, model)
        meta = payload.get("usageMetadata") or {}
        usage = {"input_tokens": meta.get("promptTokenCount"), "output_tokens": meta.get("candidatesTokenCount"),
                 "model": model}
        return on_page(_parse(payload)), usage

    return model_spare.ask("gemini", config.GEMINI_MODEL, send, model_spare.hedge_after("gemini"))


def _post(key: str, image: str, prompt: str, extra: list[str] = (), model: str | None = None) -> dict:
    """The screenshot (PNG), then any attached pictures (JPEG), then the prompt."""
    model = model or config.GEMINI_MODEL
    if gemini_compat.enabled():  # GEMINI_ENDPOINT=openai: the key as Authorization: Bearer
        return gemini_compat.generate(model, prompt, image, key=key, jpegs=list(extra), max_tokens=config.REPLY_TOKENS)
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + model + ":generateContent"
    )
    generation = {"responseMimeType": "application/json", "maxOutputTokens": config.REPLY_TOKENS}
    if "lite" not in model:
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
