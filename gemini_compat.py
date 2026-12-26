"""Gemini through its OpenAI-compatible endpoint, for a key sent as Authorization: Bearer.

GEMINI_ENDPOINT=openai switches both Gemini adapters (model_gemini.py, office/text_model.py) to it. It is the way
in when the key is injected by a network proxy that can only set Authorization, as in a cloud session; the native
endpoint wants the key in x-goog-api-key. GEMINI_EFFORT sets reasoning_effort (default none: no thinking, like the
native adapter's thinkingBudget 0). The reply is returned in the native shape, so the adapters' parsers stay as they are.
"""
import json
import os
import time
import urllib.error
import urllib.request

URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"


def enabled() -> bool:
    return os.environ.get("GEMINI_ENDPOINT", "").lower() == "openai"


def generate(model: str, text: str, image_png_b64: str | None = None, system: str | None = None,
             max_tokens: int = 400, json_out: bool = True, key: str | None = None) -> dict:
    """One completion; returns {"candidates": [...], "usageMetadata": {...}} like generateContent."""
    content = [{"type": "text", "text": text}]
    if image_png_b64:
        content.insert(0, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image_png_b64}})
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
    body = {"model": model, "messages": messages, "max_tokens": max_tokens,
            "reasoning_effort": os.environ.get("GEMINI_EFFORT", "none")}
    if json_out:
        body["response_format"] = {"type": "json_object"}
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + (key or os.environ.get("GEMINI_API_KEY", ""))}
    last = "gemini request failed"
    for attempt in range(4):
        request = urllib.request.Request(URL, data=json.dumps(body).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=150) as response:
                payload = json.loads(response.read().decode())
            break
        except urllib.error.HTTPError as exc:
            last = f"gemini {exc.code}: {exc.read().decode('utf-8', 'replace')[:240]}"
            if exc.code not in (429, 500, 503) or attempt == 3:
                raise RuntimeError(last) from None
            time.sleep(30 if exc.code == 429 else 2 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError) as exc:
            last = f"gemini transport: {getattr(exc, 'reason', exc)}"
            if attempt == 3:
                raise RuntimeError(last) from None
            time.sleep(2 * (attempt + 1))
    else:
        raise RuntimeError(last)
    choice = (payload.get("choices") or [{}])[0]
    usage = payload.get("usage") or {}
    return {"candidates": [{"content": {"parts": [{"text": (choice.get("message") or {}).get("content") or ""}]},
                            "finishReason": choice.get("finish_reason")}],
            "usageMetadata": {"promptTokenCount": usage.get("prompt_tokens"), "candidatesTokenCount": usage.get("completion_tokens")}}
