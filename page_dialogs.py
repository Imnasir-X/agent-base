"""The browser's own little windows: alert, confirm, prompt. Playwright closes them unseen, with "No".

alert    is read and closed, and the model is told what it said.
confirm  "Delete this order?" gets Yes only when the person approved the press that raised it and the task asks for what
         it says. Else No, and the control is flagged from then on: the next press comes on a card with the question.
prompt   is closed; the model is told that it cannot be answered.
arm() is called before each act (runtime.py), told() after it (browser_tabs.after), flag() after each look.
"""
from dataclasses import replace

import scope

ASKED, SAID = "page_asked: ", "page_said: "


def arm(page, task: str | None) -> None:
    """task: when the act was approved by the person, what they asked for; None when nobody was asked."""
    if hasattr(page, "said"):
        page.said.clear()
        page.approved = task


def answer(tabs, dialog) -> None:
    text = " ".join(dialog.message.split())[:300]
    yes = dialog.type in ("alert", "beforeunload") or (dialog.type == "confirm" and tabs.approved is not None and not scope.outside(tabs.approved, text))
    try:
        dialog.accept() if yes else dialog.dismiss()
    except Exception:
        return  # its tab closed
    if dialog.type == "alert" or (dialog.type == "confirm" and yes):
        tabs.said.append((True, f"{SAID}{text!r}" + ("" if dialog.type == "alert" else ", and it was answered with OK")))
    elif dialog.type == "confirm":
        tabs.said.append((False, f"{ASKED}{text!r}, and it was answered with No because nobody approved it. If the task needs this, do the "
                                 "same step again: the person is asked first."))
    elif dialog.type == "prompt":
        tabs.said.append((False, f"page_wants_text: {text!r}. That window cannot be answered here. Find another way or say so in done."))


def told(page, result):
    """The result of the act that raised a window, with what the window said."""
    if not page.said:
        return result
    ok, words = page.said[-1]
    page.said.clear()
    return replace(result, success=ok, reason=words)


def question(state, eid, url: str) -> str:
    """What this page asked when this control was pressed before, or ""."""
    for rec in reversed(getattr(state, "failures", None) or []):
        reason = str(rec.get("reason", ""))
        if reason.startswith(ASKED) and rec.get("at") == url and str((rec.get("params") or {}).get("id")) == str(eid):
            return reason[len(ASKED):].split(", and it was answered")[0].strip("'\"")
    return ""


def flag(snapshot, state) -> None:
    """A control that raised a question nobody approved needs a person from now on (approver.py reads the flag)."""
    for el in snapshot.elements:
        if question(state, el["id"], snapshot.url):
            el["requires_approval"] = True
