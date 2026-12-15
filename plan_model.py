"""Model planner: asks a language model for the plan, in the same JSON the rules produce.

make(task, snapshot) sends the task and the visible element labels; revise()
sends the plan so far, the failed step and why, and asks for the remaining
steps only (finished steps are kept as they are). The reply is checked by
plan.plan_from like any model output. If the model is unreachable, slow, or
its JSON is not a valid plan, the rules plan is used and the reason is kept in
the plan's note ("fallback: ..."): the agent never runs without a plan.

HARNESS_PLANNER_MODEL picks the transport (stdlib urllib, no SDK):
  gemini  generateContent, text only, GEMINI_API_KEY and GEMINI_MODEL
  local   an OpenAI-compatible /chat/completions server at HARNESS_VLM_URL
The planner never sees the eval's success checks; expect comes from the task
and the page.
"""
import json
import os
import urllib.parse
import urllib.request

import config
import plan_rules
from plan import Plan, PlanError, checklist, plan_from

SCHEMA = ('Reply with JSON only: {"steps": [{"goal": str, "expect": {kind: value}, "max_turns": 1-5, '
          '"risky": bool}]}. expect kinds: field_value ["field", "value"], option_selected "value", '
          'checked "label", page_changes true, text_visible "text", url_contains "part". '
          "Use only words from the task and the page; never invent a success text. "
          "Mark risky any step that pays, buys, orders, deletes, sends or submits.")


def _prompt(task: str, snapshot, extra: str = "") -> str:
    labels = [el.get("text") for el in (getattr(snapshot, "elements", None) or [])[:60] if el.get("text")]
    return (f"You plan a web task as short verifiable steps (1-12). {SCHEMA}\n"
            f"Task: {task}\nURL: {getattr(snapshot, 'url', '')}\nVisible elements: {json.dumps(labels, ensure_ascii=False)}\n{extra}")


def parse(text: str) -> dict:
    text = (text or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise PlanError("no JSON object in the reply")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise PlanError(f"bad JSON: {exc.msg}") from None


def make(task: str, snapshot, call=None) -> Plan:
    try:
        return plan_from(parse((call or transport())(_prompt(task, snapshot))), "model", 1, "first plan")
    except Exception as exc:  # unreachable, timeout, bad JSON, invalid plan
        rules = plan_rules.make(task)
        return Plan(rules.steps, "rules", 1, f"fallback: {str(exc)[:120]}")


def revise(state, snapshot, reason: str, call=None) -> Plan:
    done = [dict(step) for step in state.plan[:state.step_index] if step.get("status") == "done"]
    extra = ("Plan so far:\n" + "\n".join(checklist(state.plan)) +
             f"\nThe active step failed: {reason}. Last failure: {json.dumps(state.last_failure, ensure_ascii=False)}\n"
             "Return ONLY the remaining steps, a different way to reach the goal if you can.")
    try:
        rest = parse((call or transport())(_prompt(state.task, snapshot, extra)))
        items = rest.get("steps") if isinstance(rest, dict) else rest
        return plan_from({"steps": done + list(items or [])}, "model", state.plan_version + 1, f"replan after {reason}")
    except Exception as exc:
        rules = plan_rules.revise(state, reason)
        return Plan(rules.steps, "rules", rules.version, f"fallback: {str(exc)[:120]}")


def transport():
    kind = os.environ.get("HARNESS_PLANNER_MODEL", "gemini")
    if kind == "local":
        return _local
    if kind == "gemini":
        return _gemini
    raise PlanError(f"HARNESS_PLANNER_MODEL must be gemini or local, not {kind!r}")


def _open(request, timeout: float, direct: bool = False):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if direct else urllib.request.build_opener()
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def _gemini(prompt: str) -> str:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise PlanError("GEMINI_API_KEY is not set")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 800}}
    request = urllib.request.Request(url, json.dumps(body).encode(), {"x-goog-api-key": key,
                                     "Content-Type": "application/json"}, method="POST")
    payload = _open(request, 60)
    parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    return "".join(part.get("text") or "" for part in parts)


def _local(prompt: str) -> str:
    base = os.environ.get("HARNESS_VLM_URL", "http://127.0.0.1:8080/v1").rstrip("/")
    body = {"model": os.environ.get("HARNESS_VLM_MODEL", "MAI-UI-2B"), "temperature": 0, "max_tokens": 800,
            "messages": [{"role": "user", "content": prompt}]}
    request = urllib.request.Request(base + "/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"}, method="POST")
    loopback = urllib.parse.urlparse(base).hostname in ("127.0.0.1", "localhost")
    payload = _open(request, float(os.environ.get("HARNESS_VLM_TIMEOUT", "120")), direct=loopback)
    return ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
