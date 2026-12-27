"""Before a done is accepted: three checks on the episode's own record. No answer key, so scores stay comparable.

  unacted  the task starts with a step that is always risky (refund, send, reply, delete, pay, post, ...) and no risky
           step was put forward in the whole episode: the done claims something that was never tried.
  batch    the task starts with a change to every / all / each of something: the first done is checked once against the
           full list, because a small model tends to stop after the first item (a policy without a worklist).
  item     with a worklist (worklist.py): an item's done after it was only opened (fewer than two acting steps since
           the item began) is pushed back once for that item.
Each check pushes back at most once per episode, as a failed done whose reason the model reads in last_failure. A
second done is accepted: the model may be right (nothing matched, or it cannot be done). A person's "no" counts as
a risky step put forward, so a refused task can finish at once.
"""
import re

PREFIX = "done_check:"
# Only a task that starts with a command is checked: "Check whether ... refund", "Let me know if ...", "Summarize all
# ..." ask for information, and a push-back there would steer the model toward a step nobody asked for.
_LEAD = r"^\s*(?:please\s+|now\s+|then\s+)?(?:do\s+an?\s+|issue\s+an?\s+|go\s+and\s+)?"
_ALWAYS_RISKY = re.compile(_LEAD + r"(refund|send|reply|forward|delete|remove|pay|transfer|withdraw|post|publish|share|"
                           r"buy|purchase|submit|schedule)\b", re.I)
_DOING = re.compile(_LEAD + r"(mark|archive|raise|lower|update|change|set|move|label|tag|delete|remove|refund|send|"
                    r"reply|add|apply|approve|close|cancel|ship|publish|forward)\b", re.I)
_EVERY = re.compile(r"\b(every|all|each)\b", re.I)
_QUESTION = re.compile(r"\?\s*$")
ACTING = ("click_element", "click_xy", "type", "select", "key", "composite")

MESSAGES = {
    "unacted": "Nothing has been changed yet: no step of this task was done. Do the step the task asks for now. "
               "If it cannot be done, finish with an answer that says so; never say it was done.",
    "item": "You only opened this item: nothing was changed for it yet. Do the task for it now (press its button, "
            "fill its field, then save), then finish with done. If it truly was already done, say done again.",
    "batch": "The task says every/all/each. Go back to the full list (clear any search or filter that hides items) and "
             "check that no matching item is left. Items you already changed are done: do not change them again. "
             "Then finish.",
}


def _unworked(state) -> str | None:
    """The current worklist item, when its done comes after it was only opened (fewer than two acting steps since
    the item began) and it was not pushed back yet. A real run opened order #1017 and said "marked as overdue"."""
    import worklist
    left = worklist.todo(state)
    if not left or _pushed(state, f"item {left[0]['item']}:"):
        return None
    since = 0
    for rec in reversed(state.completed or []):
        if rec.get("type") in ("done", "worklist"):
            break
        since += rec.get("type") in ACTING
    return left[0]["item"] if since < 2 else None


def _pushed(state, name: str) -> bool:
    return any(str(rec.get("reason", "")).startswith(PREFIX + name) for rec in getattr(state, "failures", []) or [])


def push_back(state) -> str | None:
    """The reason to refuse this done once, or None to accept it."""
    task = str(getattr(state, "task", "") or "")
    if not task or _QUESTION.search(task):
        return None
    if _ALWAYS_RISKY.search(task) and not getattr(state, "risky_turns", 0) and not getattr(state, "mandate", None) \
            and not _pushed(state, "unacted"):
        return f"{PREFIX}unacted {MESSAGES['unacted']}"
    item = _unworked(state)
    if item:
        return f"{PREFIX}item {item}: {MESSAGES['item']}"
    if _EVERY.search(task) and _DOING.search(task) and getattr(state, "worklist", None) is None and not _pushed(state, "batch"):
        return f"{PREFIX}batch {MESSAGES['batch']}"
    return None
