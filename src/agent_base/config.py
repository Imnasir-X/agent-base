"""Paths, model switch, and feature flags. Set before a run, not mid-turn.

LOG_PATH is assigned by main or eval_runner before an episode. The only
mutable global that changes during a run is actions.COMPOSITES, and that
registry is documented in actions.py.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "data" / "eval_fixtures"
LOG_DIR = ROOT / "logs"
RUN_DIR = ROOT / "runs"
SESSION_DIR = ROOT / "session"
LOG_DIR.mkdir(exist_ok=True)
RUN_DIR.mkdir(exist_ok=True)
SESSION_DIR.mkdir(exist_ok=True)

# main.py reads these. agent.py does not choose a model.
MODEL = os.environ.get("HARNESS_MODEL", "stub")  # "stub" | "real" | "gemini" | "qwen" | "ollama" | "local"
QWEN_DIR = Path(os.environ.get("QWEN_DIR", str(ROOT / "models" / "Qwen3-VL-2B-Instruct")))
# llama-server base URL. The 4 GB checkpoint does not load on this machine.
QWEN_URL = os.environ.get("QWEN_URL", "http://127.0.0.1:8088")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3-vl:4b")
VLM_URL = os.environ.get("HARNESS_VLM_URL", "http://127.0.0.1:8080/v1").rstrip("/")
VLM_MODEL = os.environ.get("HARNESS_VLM_MODEL", "MAI-UI-2B")
VLM_TIMEOUT = float(os.environ.get("HARNESS_VLM_TIMEOUT", "240"))
VLM_HISTORY = int(os.environ.get("HARNESS_VLM_HISTORY", "3"))
STUB_MODE = os.environ.get("HARNESS_STUB_MODE", "heuristic")  # "heuristic" | "random" | "done"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
# Duplicate-label hints in the model element list. Set 0 for the A/B without them.
SHOW_CONTEXT = os.environ.get("HARNESS_CONTEXT", "1") != "0"

SETTLE_MS = 500
MAX_STEPS = 5
POS_TOLERANCE = 8
PIXEL_DIFF_THRESHOLD = 0.01
EVAL_RUNS = 3
VIEWPORT = {"width": 1100, "height": 800}

# SpaceXAI via the xAI API. Image understanding sample uses grok-4.7.
# https://docs.x.ai/developers/model-capabilities/images/understanding
XAI_BASE_URL = os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1")
XAI_MODEL = os.environ.get("XAI_MODEL", "grok-4.7")

LOG_PATH = LOG_DIR / "turns.jsonl"
