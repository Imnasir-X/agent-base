"""decide() for hosted models behind an OpenAI-style Chat Completions API. Same signature as the stub.

  HARNESS_MODEL  host                       key               default model (all read images)
  deepseek       DeepSeek (paid)            DEEPSEEK_API_KEY  deepseek-flash (V4.1 Flash)
  amd            AMD Token Factory (free)   AMD_API_KEY       DeepSeek-V4.1-Flash
  zai            Z.AI (free Flash models)   ZAI_API_KEY       glm-4.6v-flash
A new host is one row in HOSTS and one in config.CHAT_MODELS. <NAME>_MODEL picks another model of that host;
<NAME>_EFFORT turns thinking on: none (default, fast), low, high or max. Stdlib urllib, no SDK. In a cloud session
the network proxy adds the key, and the variable holds a placeholder.

The model gets what Gemini gets (policy_prompt.py): the fixed rules as the system message, then the numbered
screenshot, the person's pictures, and this turn's state, elements and page text. The rules come first and never
change, so a prompt cache can serve them. Images sit in the user message only: DeepSeek answers 400 elsewhere.
A blank or cut reply is asked again once, then it is a model error. <NAME>_FALLBACK names a spare model (model_spare.py).
"""
import base64
import os
import re
from dataclasses import dataclass

import config
import model_http
import model_spare
from actions import Action
from policy_prompt import RULES, parse, pictures, turn

EFFORTS = ("none", "low", "high", "max")
THINKING_TOKENS = 8000  # thinking counts toward max_tokens: leave room for it, or the answer comes back empty
_WRAP = re.compile(r"<think>.*?</think>|<\|(?:begin|end)_of_box\|>", re.S)  # GLM may put its answer in a "box"


@dataclass(frozen=True)
class Host:
    label: str
    url: str
    key: str  # the variable with the key
    get_key: str  # where a person gets one
    switch: bool = False  # thinking is on/off ("thinking") instead of a level ("reasoning_effort")
    json_mode: bool = True  # takes response_format json_object; without it the prompt alone asks for JSON


HOSTS = {
    "deepseek": Host("DeepSeek", "https://api.deepseek.com/chat/completions", "DEEPSEEK_API_KEY", "platform.deepseek.com"),
    "amd": Host("AMD Token Factory", "https://developer.amd.com.cn/radeon/api/v1/chat/completions", "AMD_API_KEY",
                "developer.amd.com.cn/radeon"),
    "zai": Host("Z.AI", "https://api.z.ai/api/paas/v4/chat/completions", "ZAI_API_KEY", "z.ai", switch=True, json_mode=False),
}


def chat(name: str, content, system: str | None = None, max_tokens: int = 400, timeout: float = 150,
         model: str | None = None) -> dict:
    """One completion from HOSTS[name]; content is text or a list of parts. Returns the API's payload."""
    host = HOSTS[name]
    key, setting = os.environ.get(host.key), f"{name.upper()}_EFFORT"
    if not key:
        raise RuntimeError(f"{host.key} is not set")
    effort = os.environ.get(setting, "none").lower()
    if effort not in EFFORTS:
        raise RuntimeError(f"{setting} must be one of {', '.join(EFFORTS)}, not {effort!r}")
    thinks = effort != "none"
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
    body = {"model": model or config.CHAT_MODELS[name], "messages": messages, "max_tokens": max_tokens + THINKING_TOKENS * thinks,
            **({"thinking": {"type": "enabled" if thinks else "disabled"}} if host.switch else {"reasoning_effort": effort}),
            **({"response_format": {"type": "json_object"}} if host.json_mode else {})}
    return model_http.post_json(host.url, body, {"Authorization": "Bearer " + key}, name, timeout=timeout)


def text_of(payload: dict) -> str:
    return _WRAP.sub("", ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()


def decide_with_usage(name: str, observation, state) -> tuple[list[Action], dict]:
    with open(observation.som_screenshot_path, "rb") as handle:
        shot = base64.b64encode(handle.read()).decode()
    urls = ["data:image/png;base64," + shot] + ["data:image/jpeg;base64," + jpeg for jpeg in pictures(state)]
    content = [{"type": "image_url", "image_url": {"url": url}} for url in urls]
    content.append({"type": "text", "text": turn(observation, state)})
    main = config.CHAT_MODELS[name]

    def send(model):
        usage = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "model": model}
        attempts = (1, 2) if model == main else (1,)  # a spare is asked once: it is there for speed, on its own quota
        for attempt in attempts:
            payload = chat(name, content, system=RULES, max_tokens=config.REPLY_TOKENS, model=model)
            meta = payload.get("usage") or {}  # both tries count
            usage["input_tokens"] += meta.get("prompt_tokens") or 0
            usage["output_tokens"] += meta.get("completion_tokens") or 0
            usage["cached_tokens"] += (meta.get("prompt_cache_hit_tokens")
                                       or (meta.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
            try:
                return parse(text_of(payload)), usage
            except ValueError as exc:
                if attempt == attempts[-1]:
                    raise
                usage["fallback"] = f"asked again: {str(exc)[:160]}"

    return model_spare.ask(name, main, send, model_spare.hedge_after(name))
