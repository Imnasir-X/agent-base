"""Paths, model switch, and feature flags. Set before a run, not mid-turn.

LOG_PATH is assigned by main or eval_runner before an episode. Importing
this module has no side effects; entry points call ensure_dirs(). The only
mutable global that changes during a run is actions.COMPOSITES, and that
registry is documented in actions.py.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "eval_fixtures"
LOG_DIR = ROOT / "logs"
RUN_DIR = ROOT / "runs"
SESSION_DIR = ROOT / "session"
RESULTS_DIR = ROOT / "results"

# main.py reads these. agent.py does not choose a model.
MODEL = os.environ.get("HARNESS_MODEL", "stub")  # "stub" | "gemini" | "deepseek" | "amd" | "zai" | "local" (see models.py)
STUB_MODE = os.environ.get("HARNESS_STUB_MODE", "heuristic")  # "heuristic" | "random" | "done"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
CHAT_MODELS = {  # the hosts of model_chat.py
    "deepseek": os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"),
    "amd": os.environ.get("AMD_MODEL", "DeepSeek-V4.1-Flash"),
    "zai": os.environ.get("ZAI_MODEL", "glm-4.6v-flash"),
}

REPLY_TOKENS = 1200  # the policy's reply: one turn may return up to 6 field values, and 400 cuts that JSON
SETTLE_MS = 500
MAX_STEPS = 5
POS_TOLERANCE = 8
PIXEL_DIFF_THRESHOLD = 0.01
EVAL_RUNS = 3
VIEWPORT = {"width": 1100, "height": 800}

LOG_PATH = LOG_DIR / "turns.jsonl"


def fallback_model(provider: str) -> str:
    """The spare model of a provider (<PROVIDER>_FALLBACK, same host and key; see model_spare.py), or ""."""
    main = {"gemini": GEMINI_MODEL, **CHAT_MODELS}.get(provider)
    spare = os.environ.get(f"{provider.upper()}_FALLBACK", "").strip()
    return spare if main and spare != main else ""


def model_name() -> str:
    """The model behind MODEL, as results name it: a score that a spare model may have helped with says so."""
    name = {"gemini": GEMINI_MODEL, **CHAT_MODELS}.get(MODEL) or f"{MODEL}:{STUB_MODE}"
    spare = fallback_model(MODEL)
    return f"{name}+or-{spare}" if spare else name


def ensure_dirs() -> None:
    """Create the output folders. Called by entry points, never at import."""
    for path in (LOG_DIR, RUN_DIR, SESSION_DIR, RESULTS_DIR):
        path.mkdir(exist_ok=True)
