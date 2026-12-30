"""An approved step that went through is remembered, and is not repeated by accident.

A model saw no "sent" message, forgot that it had pressed Send, and sent the same reply twice (last_3_actions says only
"click, success"). So the harness writes each risky step that ran to the log itself (event "committed"); the policy
sees the list every turn, and the first try to press the same control on the same page again is refused. Only the
first: the page may have turned the form down, or the task may ask for two. It then goes through safety as usual.
"""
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


def again(action, state, snapshot) -> str:
    """Why this press may not run yet, or "": it ran on this page before, for the same item."""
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
