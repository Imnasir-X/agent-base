"""Gemini Flash decide(). Same signature as the stub. Set HARNESS_MODEL=gemini.

Uses the generateContent REST API. No SDK. The key stays in GEMINI_API_KEY.
"""
import base64
import json
import os
import time
import urllib.error
import urllib.request

from agent_base import config
from agent_base.actions import Action
from agent_base.planner_prompt import plan_fields
from action_schema import InvalidAction, validate_all


def decide(observation, state) -> list[Action]:
    return decide_with_usage(observation, state)[0]


def decide_with_usage(observation, state) -> tuple[list[Action], dict]:
    """Actions plus token usage from usageMetadata, for models.Adapter."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    with open(observation.som_screenshot_path, "rb") as handle:
        image = base64.b64encode(handle.read()).decode()
    payload = _post(key, image, _prompt(observation, state))
    meta = payload.get("usageMetadata") or {}
    usage = {"input_tokens": meta.get("promptTokenCount"), "output_tokens": meta.get("candidatesTokenCount"),
             "model": config.GEMINI_MODEL}
    return _parse(payload), usage


def _prompt(observation, state) -> str:
    summary = {
        "task": state.task,
        "subgoal": state.subgoal,
        "last_3_actions": state.completed[-3:],
        "last_failure": state.last_failure,
        "skills": (state.hints or {}).get("skills", []),
        "past_successful_steps": (state.hints or {}).get("memory", []),
    }
    fields = plan_fields(state)
    if fields:
        summary["fields"] = fields
    elements = []
    for el in observation.elements:
        item = {
            "id": el["id"], "tag": el["tag"], "text": el["text"],
            "requires_approval": bool(el.get("requires_approval")),
        }
        if config.SHOW_CONTEXT:
            for key in ("under", "in", "pos"):
                if el.get(key):
                    item[key] = el[key]
        elements.append(item)
    hint = ""
    if any(el.get("pos") for el in elements):
        hint = " Duplicate labels include under (heading), in (section), and pos (n of n)."
    return (
        "You are a GUI agent. Return only JSON {\"actions\":[{\"type\":\"click_element\",\"params\":{\"id\":1}}]}. "
        "Do not return bounding boxes. "
        + ("Return the actions this subgoal needs, using state.fields. " if fields else "Return exactly one next action. ")
        + "Use an element id from the list. Do not repeat last_failure. "
        "If requires_approval is true, return approval_needed instead of click_element. "
        "Allowed types: click_element, click_xy, type, select, key, scroll, goto, wait, done, approval_needed, composite. "
        "click_element params need id. type params need id and text. select params need id and option. "
        "A skill may be called as {\"type\":\"composite\",\"name\":\"skill_name\",\"params\":{...}}. "
        "Only use click_xy when a target has no id in the observed element list."
        + hint
        + f" State: {json.dumps(summary, ensure_ascii=False)}. "
        f"Elements: {json.dumps(elements, ensure_ascii=False)}."
    )


def _post(key: str, image: str, prompt: str) -> dict:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + config.GEMINI_MODEL + ":generateContent"
    )
    generation = {"responseMimeType": "application/json", "maxOutputTokens": 400}
    if "lite" not in config.GEMINI_MODEL:
        generation["thinkingConfig"] = {"thinkingBudget": 0}
    body = json.dumps({
        "contents": [{"parts": [
            {"inline_data": {"mime_type": "image/png", "data": image}},
            {"text": prompt},
        ]}],
        "generationConfig": generation,
    }).encode()
    last = "gemini request failed"
    for attempt in range(4):
        request = urllib.request.Request(
            url, data=body,
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=150) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:240]
            last = f"gemini {exc.code}: {detail}"
            if exc.code not in (429, 500, 503) or attempt == 3:
                raise RuntimeError(last) from None
            time.sleep(30 if exc.code == 429 else 2 * (attempt + 1))
            continue
        except (urllib.error.URLError, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            last = f"gemini transport: {reason}"
            if attempt == 3:
                raise RuntimeError(last) from None
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(last)


def _parse(payload: dict) -> list[Action]:
    parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    text = "".join(part.get("text") or "" for part in parts if isinstance(part, dict)).strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError(f"model json: {text[:180]}") from None
    if isinstance(data, list):
        raws = data
    elif isinstance(data, dict) and ("actions" in data or "action" in data):
        raws = data["actions"] if "actions" in data else data["action"]
        raws = raws if isinstance(raws, list) else [raws]
    elif isinstance(data, dict):
        raws = [data]
    else:
        raise ValueError(f"model shape: {text[:180]}")
    if not raws:
        raise ValueError("model returned no actions")
    try:
        return validate_all(raws)
    except InvalidAction as exc:
        raise ValueError(f"model action: {exc}") from None
