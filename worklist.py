"""Worklist: a task that changes every / all / each of something is done one item at a time.

A small model, told "archive every newsletter", archives one and says done. Here the harness keeps the list:
  1 list   the subgoal asks the policy to find every matching item (search, filters, every page; nothing changed yet)
           and return {"type": "worklist", "params": {"items": [names as shown]}} ([] when none match)
  2 items  the subgoal names one item at a time; the policy's done closes that item, not the task
  3 end    the done that closes the last item completes the task (or the done after an empty list)
The list is state like any other: the reducer builds it from the worklist action's outcome and marks an item done
from a done's outcome (reducer.apply_results), so replay rebuilds it. A policy that never returns a worklist keeps
the old path: its done is checked once by done_gate.py.
"""
import re

from actions import ActionResult, register_action

MAX_ITEMS = 50
_LEAD = r"^\s*(?:please\s+|now\s+|then\s+)?"
_DOING = re.compile(_LEAD + r"(mark|archive|raise|lower|update|change|set|move|label|tag|delete|remove|refund|"
                    r"add|apply|approve|close|cancel|ship|publish|forward)\b", re.I)
_EVERY = re.compile(r"\b(every|all|each)\b", re.I)
_DICTATED = re.compile(r"'[^']*'|\"[^\"]*\"|\u2018[^\u2019]*\u2019|\u201c[^\u201d]*\u201d|(?::|\bwith\b|\bsaying\b)\s.*$", re.S)
POLICIES = ("gemini",)  # adapters whose prompt offers the worklist action (model_gemini.py)


def is_batch(task: str) -> bool:
    """A command to change every / all / each of something; quoted and dictated text does not count."""
    bare = _DICTATED.sub(" ", task or "")
    return bool(_DOING.search(bare) and _EVERY.search(bare) and not bare.rstrip().endswith("?"))


def enabled(task: str) -> bool:
    import config
    return config.MODEL in POLICIES and is_batch(task)


def items_of(params: dict) -> list[str] | None:
    raw = (params or {}).get("items")
    if not isinstance(raw, list) or len(raw) > MAX_ITEMS:
        return None
    seen = []
    if any(isinstance(item, (int, float)) for item in raw):
        return None  # element ids, not names: they mean nothing on the next page
    for item in raw:
        name = " ".join(str(item).split())[:200]
        if name and name not in seen:
            seen.append(name)
    return seen


def _run(page, params) -> ActionResult:
    if items_of(params) is not None:
        return ActionResult(True, "")
    return ActionResult(False, "worklist_needs_items: give each item's name as shown on the page, not an element id")


register_action("worklist", _run)


def todo(state) -> list[dict]:
    return [entry for entry in (getattr(state, "worklist", None) or []) if entry["status"] == "todo"]


def record(worklist, action: dict, url: str = ""):
    """The list after one successful action (pure): a first worklist sets it (at the page it was made on); a done
    closes the current item."""
    if action.get("type") == "worklist" and worklist is None:
        return [{"item": name, "status": "todo", "at": url} for name in items_of(action.get("params")) or []]
    if action.get("type") == "done" and worklist:
        index = next((i for i, entry in enumerate(worklist) if entry["status"] == "todo"), None)
        if index is not None:
            return [{**entry, "status": "done"} if i == index else entry for i, entry in enumerate(worklist)]
    return worklist


def back(page, state, reason: str) -> None:
    """After a done closed one item, open the list again, so the next item starts where the list was made."""
    left = todo(state) if reason == "next_item" else []
    if left and left[0].get("at") and page.url != left[0]["at"]:
        page.goto(left[0]["at"])


def subgoal(state) -> str | None:
    """The subgoal while a worklist runs the task, or None when it does not."""
    if not getattr(state, "batch", False):
        return None
    worklist = getattr(state, "worklist", None)
    if worklist is None:
        return ("First make the worklist: find every item this task applies to (use search and filters and look at "
                "every page; change nothing yet), then return worklist with params {\"items\": [each item's name "
                "exactly as shown]}, or [] when none match.")
    left = todo(state)
    if not worklist:
        return "No item matches. Finish with done and say so."
    if not left:
        return "done"
    done = [entry["item"] for entry in worklist if entry["status"] == "done"]
    number = len(done) + 1
    return (f"Item {number} of {len(worklist)}: {left[0]['item']}. Do the task for this item only, then finish with "
            f"done. Already done (do not change them again): {done or 'none'}.")


def summary(items: list[str], answer: str) -> str:
    """The result to show for the whole task: every item, not only the policy's note on the last one."""
    if not items:
        return answer
    return f"Done for all {len(items)}: {', '.join(items)}." if len(items) > 1 else answer
