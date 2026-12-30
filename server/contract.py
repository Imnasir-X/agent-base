"""The app contract: the only messages the Flutter app and this server exchange. See CONTRACT.md.

Server -> app (every message also carries task_id, seq and ts):
  status      {"text"}: what the agent is doing now      screenshot {"image"}: JPEG, base64, secret fields blacked out
  approval {"id", "action", "fields", "url", "advice"?}: a risky step waits
  question {"id", "text", "login"?}: the agent needs information; with login {"host", "user", "password"} (secret names) it
           is a login card: the vault has nothing for that site (server/login_card.py)
  done {"result", "verified", "checks"?}: finished (checks: the failed ones)    error {"text", "reason", "retryable"}: stopped
  suggestion  {"id", "text", "why", "auto", "status", "warning", ...}  on task_id "suggestions"; kind "question": "options", "belief"
  handoff {"specialist", "label", "leg", "legs", "task", "why", "files"?, "note"?}: a specialist takes over part of the task
  file {"name", "size", "kind", "modified", "made", "downloaded"?}: a file the agent made or downloaded (GET /files/{name})
App -> server:
  start {"task", "start_url"?, "files"?, "client_ref"?}    approve | reject {"task_id", "approval_id"}    stop {"task_id"}
  answer {"task_id", "question_id", "text"}    resume {"task_id", "after"}: resend everything after seq (a reconnect)
  login {"task_id", "question_id", "username", "password"}: a login card filled in; straight into the vault, never kept
  suggestion_reply {"id", "reply": accept | dismiss | never | undo | stop (watch cards), "count"?: items seen}
  belief_reply {"id", "reply": forget | wrong}    question_reply {"id", "option"}    advance {"hours"}  (sandbox: move the proactive world's clock)
  watch {"task", "start_url", "every_hours", "report_first"?}     watch_stop | watch_run {"id"}"""
import time
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, TypeAdapter

OUT_TYPES = ("status", "screenshot", "approval", "question", "done", "error", "suggestion", "handoff", "file")
FEED = "suggestions"  # the task_id of the proactive suggestion stream
WATCH_CARDS, QUESTION_CARDS = 1_000_000, 2_000_000  # their cards' ids start here, apart from suggestion ids
STOP_TEXT = {
    "user_stop": "Stopped.", "budget_exhausted": "Ran out of steps before finishing.", "step_limit": "Hit the step limit.",
    "repeated_failure": "Kept trying the same step and the page did not change.", "domain_blocked": "The page left the allowed sites.",
    "model_error": "The model failed to answer.", "plan_failed": "Could not complete the plan.",
    "model_unavailable": "The model's API is busy or its limit is reached. Nothing was done; try again later.",
    "read_only": "This page needs a person (a question or a login); a watch only reads."}
RETRYABLE = (set(STOP_TEXT) - {"domain_blocked", "read_only"}) | {"crashed"}


class Start(BaseModel):
    type: Literal["start"]
    task: str = Field(min_length=1, max_length=2000)
    start_url: str | None = Field(default=None, max_length=2000)
    files: list[str] = Field(default_factory=list, max_length=10)  # names from POST /files, in the files folder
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
class Login(BaseModel):  # only from this computer or over --tls (ws.handle); the values go to the vault, nowhere else
    type: Literal["login"]
    task_id: str
    question_id: str
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=512)


class Stop(BaseModel):
    type: Literal["stop"]
    task_id: str
class Resume(Stop):
    type: Literal["resume"]
    after: int = 0
class SuggestionReply(BaseModel):
    type: Literal["suggestion_reply"]
    id: int
    reply: Literal["accept", "dismiss", "never", "undo", "stop"]
    count: int = Field(0, ge=0)  # items the card showed when answered (0: all)


class Advance(BaseModel):
    type: Literal["advance"]
    hours: int = Field(default=1, ge=1, le=72)
class BeliefReply(BaseModel):
    type: Literal["belief_reply"]
    id: str
    reply: Literal["forget", "wrong"]
class QuestionReply(BaseModel):
    type: Literal["question_reply"]
    id: int
    option: str = Field(max_length=40)


class Watch(BaseModel):
    type: Literal["watch"]
    task: str = Field(min_length=1, max_length=1900)
    start_url: str = Field(max_length=2000, pattern="^https?://")
    every_hours: int = Field(ge=1, le=168)
    report_first: bool = False


class WatchId(BaseModel):
    type: Literal["watch_stop", "watch_run"]; id: str  # noqa: E702
INBOUND = TypeAdapter(
    Start | Decide | Answer | Login | Stop | Resume | SuggestionReply | BeliefReply | QuestionReply | Advance | Watch | WatchId)


def message(kind: str, task_id: str, /, **data) -> dict:  # "kind" is also a card field
    """An outbound message without its seq; the hub numbers it."""
    assert kind in OUT_TYPES, kind
    return {"type": kind, "task_id": task_id, "ts": round(time.time(), 3), **data}


def stopped(task_id: str, reason: str | None) -> dict:
    reason = reason or "stopped"
    return message("error", task_id, text=STOP_TEXT.get(reason, f"Stopped: {reason}"), reason=reason,
                   retryable=reason in RETRYABLE)


def _label(params: dict) -> str:
    return str(params.get("label") or params.get("text") or "").strip()[:60]


PLAIN = {"click_xy": "Clicking on the page", "fill_secret": "Filling in a saved secret", "scroll": "Scrolling",
         "wait": "Waiting for the page", "back": "Going back", "done": "Finishing up", "ask_user": "Asking you a question", "hover": "Pointing"}

def describe(action: dict) -> str:
    """A short status line for one action, as the app shows it."""
    kind, params = action.get("type"), action.get("params") or {}
    label = _label(params)
    if kind == "click_element":
        return f"Clicking '{label}'" if label else "Clicking"
    if kind == "type":
        return f"Typing '{str(params.get('text', ''))[:40]}'"
    if kind == "select":
        return f"Choosing '{params.get('option', '')}'"
    if kind == "upload": return f"Uploading {', '.join(params.get('files') or [])}"  # noqa: E701
    if kind == "goto":
        return f"Opening {urlparse(str(params.get('url', ''))).hostname or 'a page'}"
    if kind == "key":
        return f"Pressing {params.get('key', 'a key')}"
    if kind == "composite":
        return f"Running {params.get('name', 'a skill')}"
    return PLAIN.get(kind, "Working")


def approval_label(actions: list[dict]) -> str:
    for action in actions:
        params = action.get("params") or {}
        if action.get("type") == "click_element":
            return _label(params) or "Press a button without a name"
        if action.get("type") == "key":
            return f"Press {params.get('key', 'Enter')}"
        if action.get("type") in ("type", "fill_secret") and params.get("submit"):
            return "Type and submit"
    return describe(actions[0]) if actions else "Continue"
