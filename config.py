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
MODEL = os.environ.get("HARNESS_MODEL", "stub")  # "stub" | "gemini" | "deepseek" | "local" (see models.py)
STUB_MODE = os.environ.get("HARNESS_STUB_MODE", "heuristic")  # "heuristic" | "random" | "done"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")

SETTLE_MS = 500
MAX_STEPS = 5
POS_TOLERANCE = 8
PIXEL_DIFF_THRESHOLD = 0.01
EVAL_RUNS = 3
VIEWPORT = {"width": 1100, "height": 800}

LOG_PATH = LOG_DIR / "turns.jsonl"


def model_name() -> str:
    """The model behind MODEL, as results name it."""
    return {"gemini": GEMINI_MODEL, "deepseek": DEEPSEEK_MODEL}.get(MODEL) or f"{MODEL}:{STUB_MODE}"


def ensure_dirs() -> None:
    """Create the output folders. Called by entry points, never at import."""
    for path in (LOG_DIR, RUN_DIR, SESSION_DIR, RESULTS_DIR):
        path.mkdir(exist_ok=True)
