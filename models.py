"""One small model adapter interface. main.load_decide() returns an adapter.

An adapter is called like the old decide(observation, state) -> list[Action]
and keeps the usage of its last call (latency, tokens when the provider
reports them) on .last_usage, which the loop writes to the turn log.
Providers: "stub" (text heuristic / random / done), "gemini", "deepseek", "amd", "zai", and "local"
(alias "mai-ui"): MAI-UI-2B or another VLM on a local OpenAI-compatible server.
"""
import time
from dataclasses import asdict, dataclass
from typing import Callable, Protocol

import config
import model_http


@dataclass
class Usage:
    latency_ms: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None  # input served from the provider's prompt cache (cheaper), when it reports that
    model: str = ""
    fallback: str | None = None  # why a provider replaced unusable output with a safe action
    tries: list | None = None  # [model, status, seconds] of every HTTP try
    fallback_for: str | None = None  # the main model, when the spare one answered instead (model_spare.py)
    fallback_why: str | None = None


class Policy(Protocol):
    name: str
    last_usage: dict | None

    def __call__(self, observation, state) -> list: ...


class Adapter:
    """Wrap a provider function that returns (actions, usage_dict_or_None)."""

    def __init__(self, name: str, call: Callable):
        self.name = name
        self._call = call
        self.last_usage: dict | None = None

    def __call__(self, observation, state) -> list:
        started = time.perf_counter()
        self.last_usage = None
        tries: list = []
        token = model_http.TRIES.set(tries)
        try:
            actions, extra = self._call(observation, state)
        except Exception:
            if tries:  # a failed call's time is explained too; no model answered it
                self.last_usage = asdict(Usage(int((time.perf_counter() - started) * 1000), tries=list(tries)))
            raise
        finally:
            model_http.TRIES.reset(token)
        usage = Usage(int((time.perf_counter() - started) * 1000), model=self.name, tries=list(tries) or None)
        for key, value in (extra or {}).items():
            setattr(usage, key, value)
        self.last_usage = asdict(usage)
        return actions


def _stub(observation, state):
    from model_stub import decide
    return decide(observation, state), None


def _gemini(observation, state):
    from model_gemini import decide_with_usage
    return decide_with_usage(observation, state)


def _chat(name):
    def policy(observation, state):
        from model_chat import decide_with_usage
        return decide_with_usage(name, observation, state)
    return policy


def _local(observation, state):
    from model_local_vlm import decide_with_usage
    return decide_with_usage(observation, state)


PROVIDERS = {"stub": _stub, "gemini": _gemini, "local": _local, "mai-ui": _local,
             **{name: _chat(name) for name in config.CHAT_MODELS}}


def load(name: str) -> Adapter:
    if name not in PROVIDERS:
        raise ValueError(f"unknown HARNESS_MODEL {name!r}; choose one of {sorted(PROVIDERS)}")
    return Adapter(name, PROVIDERS[name])
