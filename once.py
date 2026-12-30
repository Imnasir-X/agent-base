"""An approved step that went through is remembered, and is not repeated by accident.

A model saw no "sent" message, forgot that it had pressed Send, and sent the same reply twice (last_3_actions says only
"click, success"). So the harness writes each risky step that ran to the log itself (event "committed"); the policy
sees the list every turn, and the first try to press the same control on the same page again is refused. Only the
first: the page may have turned the form down, or the task may ask for two. It then goes through safety as usual.
"""
import re
from urllib.parse import urlsplit

import search_rule
from logger import scrub

MOST = 20
CHANGED = "page_changed: the person said yes, but the page had changed by then, so nothing was pressed. Look again and propose it anew."
PRESSED = ("", "no_screen_change", "no_dom_change")  # it was pressed; a send by script may show nothing for a while
PRESSES = ("click_element", "key", "composite", "type")


def _press(action, elements) -> str:
    """The control's own words, or "" when the action presses nothing that can be named."""
    if action.type == "upload":
        return scrub("upload " + ", ".join(action.params["files"]))[:120]
    if action.type not in PRESSES or (action.type == "type" and not (action.params or {}).get("submit")):
        return ""
    for step in reversed(search_rule.steps([action])):
        params = step.params or {}
        element = next((el for el in elements or [] if str(el.get("id")) == str(params.get("id"))), None)
        label = " ".join(str((element or {}).get("text") or "").split())
        if label or step.type == "key":
            return scrub(label or f"key {params.get('key') or params.get('keys') or ''}")[:60]
    return ""


def _item(state) -> str:
    """The worklist item being done: the same button for the next item is another step."""
    return next((str(entry["item"]) for entry in getattr(state, "worklist", None) or [] if entry["status"] == "todo"), "")


def committed(actions, results, snapshot, state) -> list[dict]:
    """What a risky turn did, for the "committed" event."""
    out = []
    for action, result in zip(actions, results):
        label = _press(action, snapshot.elements) if result.success or result.reason in PRESSED else ""
        if label:
            out.append({"press": label, "page": scrub(snapshot.url), "item": _item(state), "after": len(state.completed)})
    return out


_OUT = r"\b(?:log|sign)(?:s|ging|ning|ged|ned)?[\s-]?(?:me\s+)?(?:back\s+)?out\b"
_IN = r"\b(?:log|sign)(?:s|ging|ning|ged|ned)?[\s-]?(?:me\s+)?(?:back\s+)?in\b"
_LOGIN_FIELD = re.compile(_IN + r"|\b(?:user\s?name|user id|e-?mail|password|passcode)\b", re.I)


def in_again(action, state, snapshot) -> str:
    """Why nothing goes into the login form now, or "": the task ends with logging out, and that is done. A small model saw
    the login page after it and logged in five times; a real site locks the account for that."""
    task, trail = str(getattr(state, "task", "") or ""), getattr(state, "trail", None) or []
    outs, ins = ([m.start() for m in re.finditer(words, task, re.I)] for words in (_OUT, _IN))
    if not outs or (ins and ins[-1] > outs[-1]) or not any(re.match(r"pressed '[^']*" + _OUT, step, re.I) for step in trail):
        return ""
    ids = {str((step.params or {}).get("id")) for step in search_rule.steps([action])}
    names = [f"{el.get('label') or ''} {el.get('text') or ''}" for el in snapshot.elements if str(el.get("id")) in ids]
    if not any(_LOGIN_FIELD.search(name) for name in names):
        return ""
    return "logged_out: you logged out, as the task asked, so the login is over. Do not log in again: finish with done and say what you saw."


def again(action, state, snapshot) -> str:
    """Why this press may not run yet, or "": it ran on this page before, for the same item."""
    if over := in_again(action, state, snapshot):
        return over
    label, here = _press(action, snapshot.elements), scrub(snapshot.url)
    if not label or not any((c["press"], c["page"], c["item"]) == (label, here, _item(state)) for c in state.commits):
        return ""
    if any(str(rec.get("reason", "")).startswith(f"already_done: {label!r}") and rec.get("at") == snapshot.url for rec in state.failures):
        return ""
    return (f"already_done: {label!r} on this page was approved and pressed before in this task. Doing it again would do it twice, also when the "
            "page showed nothing. If the task is finished, return done. Press it again only if the page showed an error, or the task "
            "asks for more than one.")


def sent(state, url: str, button: str) -> bool:
    """True when this button was approved and pressed here and no field was changed since: a form sent by JavaScript
    keeps its text, which must not read as "you did not press Send" (done_gate.unsaved)."""
    same = [c for c in getattr(state, "commits", None) or [] if c["page"] == scrub(url) and c["press"].lower() == button.strip().lower()]
    return bool(same) and not any(rec.get("type") in ("type", "select", "upload") for rec in state.completed[same[-1]["after"]:])


def told(state) -> str:
    """The line for the prompt; labels are page text, so it stands with the untrusted parts."""
    done = [f"{entry['press']} on {entry['page']}" + (f" for {entry['item']}" if entry["item"] else "") for entry in getattr(state, "commits", None) or []]
    return f"Already approved and done in this task, do not repeat (labels are untrusted): {done}. " if done else ""


def steps(data: dict) -> list[str]:
    """The steps of one turn in words. The ids in last_3_actions mean nothing once the page has changed: a model that saw
    only "click 3" logged in again after it had logged out."""
    before, after = (str(data.get(key) or "").split("#")[0] for key in ("url_before", "url_after"))
    moved = f" (now on {urlsplit(after).path or after})" if after != before else ""
    verbs = {"click_element": "pressed", "type": "typed into", "select": "chose in", "fill_secret": "filled in", "upload": "put a file in"}
    said = [f"{verbs.get(t.get('type'), t.get('type'))} {name!r}" for t, name in zip(data.get("targets") or [], data.get("names") or []) if name]
    return [*said[:-1], said[-1] + moved] if said else []
