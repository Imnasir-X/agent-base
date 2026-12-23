"""The app contract: the only messages the Flutter app and this server exchange. See CONTRACT.md.

Server -> app (every message also carries task_id, seq and ts):
  status      {"text"}                                   what the agent is doing now
  screenshot  {"image"}                                  base64 JPEG of the page (secret fields blacked out)
  approval    {"id", "action", "fields", "url"}          a risky step waits for Approve / Reject
  question    {"id", "text"}                             the agent needs information
  done        {"result", "verified", "checks"?}          finished; verified says whether a check confirmed it
                                                         (sandbox presets: checks lists the failed checks)
  error       {"text", "reason", "retryable"}            stopped without finishing
  suggestion  {"id", "text", "why", "confidence", "auto", "status", "warning", ...}   on task_id "suggestions" (proactive)
App -> server:
  start   {"task", "start_url"?, "client_ref"?}
  approve {"task_id", "approval_id"}     reject {"task_id", "approval_id"}
  answer  {"task_id", "question_id", "text"}
  stop    {"task_id"}
  resume  {"task_id", "after"}           optional: resend everything after seq (after a reconnect)
  suggestion_reply {"id", "reply": accept | dismiss | never | undo}
  advance {"hours"}                      sandbox only: move the proactive world's clock
"""
import time
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, TypeAdapter

OUT_TYPES = ("status", "screenshot", "approval", "question", "done", "error", "suggestion")
FEED = "suggestions"  # the task_id of the proactive suggestion stream
STOP_TEXT = {
    "user_stop": "Stopped.",
    "budget_exhausted": "Ran out of steps before finishing.",
    "step_limit": "Hit the step limit.",
    "repeated_failure": "Kept failing at the same step.",
    "domain_blocked": "The page left the allowed sites.",
    "model_error": "The model failed to answer.",
    "plan_failed": "Could not complete the plan.",
}
RETRYABLE = {"budget_exhausted", "step_limit", "repeated_failure", "model_error", "plan_failed", "user_stop", "crashed"}


class Start(BaseModel):
    type: Literal["start"]
    task: str = Field(min_length=1, max_length=2000)
    start_url: str | None = Field(default=None, max_length=2000)
    client_ref: str | None = Field(default=None, max_length=100)


class Decide(BaseModel):
    type: Literal["approve", "reject"]
    task_id: str
    approval_id: str


class Answer(BaseModel):
    type: Literal["answer"]
    task_id: str
    question_id: str
    text: str = Field(max_length=2000)


class Stop(BaseModel):
    type: Literal["stop"]
    task_id: str


class Resume(BaseModel):
    type: Literal["resume"]
    task_id: str
    after: int = 0


class SuggestionReply(BaseModel):
    type: Literal["suggestion_reply"]
    id: int
    reply: Literal["accept", "dismiss", "never", "undo"]


class Advance(BaseModel):
    type: Literal["advance"]
    hours: int = Field(default=1, ge=1, le=72)


INBOUND = TypeAdapter(Start | Decide | Answer | Stop | Resume | SuggestionReply | Advance)


def message(kind: str, task_id: str, **data) -> dict:
    """An outbound message without its seq; the hub numbers it."""
    assert kind in OUT_TYPES, kind
    return {"type": kind, "task_id": task_id, "ts": round(time.time(), 3), **data}


def stopped(task_id: str, reason: str | None) -> dict:
    reason = reason or "stopped"
    return message("error", task_id, text=STOP_TEXT.get(reason, f"Stopped: {reason}"), reason=reason,
                   retryable=reason in RETRYABLE)


def _label(params: dict) -> str:
    return str(params.get("label") or params.get("text") or "").strip()[:60]


def describe(action: dict) -> str:
    """A short status line for one action, as the app shows it."""
    kind, params = action.get("type"), action.get("params") or {}
    label = _label(params)
    if kind == "click_element":
        return f"Clicking '{label}'" if label else "Clicking"
    if kind == "click_xy":
        return "Clicking on the page"
    if kind == "type":
        return f"Typing '{str(params.get('text', ''))[:40]}'"
    if kind == "fill_secret":
        return "Filling in a saved secret"
    if kind == "select":
        return f"Choosing '{params.get('option', '')}'"
    if kind == "goto":
        return f"Opening {urlparse(str(params.get('url', ''))).hostname or 'a page'}"
    if kind == "scroll":
        return "Scrolling"
    if kind == "key":
        return f"Pressing {params.get('key', 'a key')}"
    if kind == "wait":
        return "Waiting for the page"
    if kind == "back":
        return "Going back"
    if kind == "done":
        return "Finishing up"
    if kind == "ask_user":
        return "Asking you a question"
    if kind == "composite":
        return f"Running {params.get('name', 'a skill')}"
    return "Working"


def approval_label(actions: list[dict]) -> str:
    for action in actions:
        params = action.get("params") or {}
        if action.get("type") == "click_element" and _label(params):
            return _label(params)
        if action.get("type") == "key":
            return f"Press {params.get('key', 'Enter')}"
        if action.get("type") in ("type", "fill_secret") and params.get("submit"):
            return "Type and submit"
    return describe(actions[0]) if actions else "Continue"
