"""Text model adapters for the office agent: call(system, user) -> str.

HARNESS_TEXT_MODEL picks one, and nothing is picked by default: documents may hold personal data, so the owner
chooses where their text goes.
  gemini  generateContent (GEMINI_API_KEY, config.GEMINI_MODEL)
  local   an OpenAI-compatible server: HARNESS_TEXT_URL, HARNESS_TEXT_NAME
"""
import json
import os
import urllib.parse
import urllib.request

import config
import gemini_compat

MAX_TOKENS = 2000
TIMEOUT = 120


class NotConfigured(RuntimeError):
    pass


def _post(url: str, body: dict, headers: dict) -> dict:
    local = urllib.parse.urlparse(url).hostname in ("127.0.0.1", "localhost")
    opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if local else []))
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers},
                                     method="POST")
    with opener.open(request, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode())


class GeminiText:
    def __init__(self):
        self.key = os.environ.get("GEMINI_API_KEY")
        if not self.key:
            raise NotConfigured("GEMINI_API_KEY is not set")

    def __call__(self, system: str, user: str) -> str:
        if gemini_compat.enabled():
            payload = gemini_compat.generate(config.GEMINI_MODEL, user, system=system, max_tokens=MAX_TOKENS, key=self.key)
            return payload["candidates"][0]["content"]["parts"][0]["text"]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"parts": [{"text": user}]}],
                "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": MAX_TOKENS}}
        payload = _post(url, body, {"x-goog-api-key": self.key})
        parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        return "".join(part.get("text") or "" for part in parts)


class LocalText:
    def __init__(self):
        self.url = os.environ.get("HARNESS_TEXT_URL", "").rstrip("/")
        if not self.url:
            raise NotConfigured("no local text model is configured: set HARNESS_TEXT_URL (and HARNESS_TEXT_NAME)")

    def __call__(self, system: str, user: str) -> str:
        body = {"model": os.environ.get("HARNESS_TEXT_NAME", "local"), "temperature": 0, "max_tokens": MAX_TOKENS,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        payload = _post(self.url + "/chat/completions", body, {})
        return ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


class ScriptedModel:
    """For tests: replies with the given steps in order (dicts become JSON), then says done. Keeps the prompts."""

    def __init__(self, steps):
        self.steps, self.prompts = list(steps), []

    def __call__(self, system: str, user: str) -> str:
        self.prompts.append((system, user))
        step = self.steps.pop(0) if self.steps else {"done": "finished"}
        return step if isinstance(step, str) else json.dumps(step, ensure_ascii=False)


def configured():
    name = os.environ.get("HARNESS_TEXT_MODEL", "")
    if name not in ("gemini", "local"):
        raise NotConfigured("no text model is configured: set HARNESS_TEXT_MODEL=gemini or local")
    return GeminiText() if name == "gemini" else LocalText()
