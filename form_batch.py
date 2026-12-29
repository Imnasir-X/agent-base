"""One act per turn, except filling several fields of one form.

The harness decides this, not the model: a person's approval must cover exactly what they saw. If typing and pressing
Send shared a turn, the approval card would show the old text and the new text would go out. So:

  limit(actions, snapshot, state)  what may run this turn: the first action, and after a type or select only further
      types and selects into other fields of the same form (at most MAX_FILL). The rest is dropped, not failed: the
      model sees the filled fields next turn and presses the button then.
  run(page, actions, refused, do)  runs them. Filling a field can change the form (a country picks the cities): before
      each later field the harness checks that it is still the field the model saw, else it and the rest do not run.
"""
import os
from contextlib import suppress

from actions import Action, ActionResult, locate

FILLS = ("type", "select")
FREE_AFTER_NAV = ("done", "wait")
NOT_RUN = "not_run"  # the reducer records neither success nor failure for it: the model just looks again

# What makes it the same field: never a secret's value, and any open dialog or alert counts as a change.
FIELD_JS = """(el) => {
  const secret = el.type === 'password' || el.getAttribute('data-agent-secret') === '1';
  const box = el.getBoundingClientRect();
  const loud = [...document.querySelectorAll('[role="dialog"],[role="alertdialog"],[role="alert"],dialog[open]')]
    .filter(n => n.getClientRects().length && n.innerText.trim()).length;
  return JSON.stringify([el.tagName, el.type, el.name, el.id, el.getAttribute('aria-label'), el.placeholder,
    el.disabled, el.readOnly, box.width > 1 && box.height > 1, el.options ? el.options.length : 0,
    secret ? '' : el.value, loud]);
}"""


def most() -> int:
    return int(os.environ.get("HARNESS_MAX_FILL", "6"))


def _fill(action, by_id: dict) -> dict | None:
    """The snapshot element a plain fill goes to; None when this is not one that may share a turn."""
    el = by_id.get((action.params or {}).get("id"))
    if action.type not in FILLS or action.params.get("submit") or not el or el.get("disabled") or el.get("blocked"):
        return None
    return el


def limit(actions: list[Action], snapshot, state=None) -> list[Action]:
    by_id = {el["id"]: el for el in snapshot.elements or []}
    first = _fill(actions[0], by_id) if actions else None
    if first is None or getattr(state, "plan", None):  # with a plan, every act is checked against its step
        return actions[:1]
    kept, home, used = actions[:1], (first.get("frame"), first.get("form_no")), {first["id"]}
    for action in actions[1:most()]:
        el = _fill(action, by_id)
        if el is None or el["id"] in used or (el.get("frame"), el.get("form_no")) != home:
            break
        kept.append(action)
        used.add(el["id"])
    if len(kept) == 1:
        return kept
    return [Action(a.type, {**a.params, "batch": n}) for n, a in enumerate(kept, 1)]


def _look(page, action) -> str | None:
    with suppress(Exception):
        return locate(page, action.params["id"]).evaluate(FIELD_JS, timeout=1000)
    return None


def run(page, actions, refused, do) -> list[ActionResult]:
    """do(page, action) -> ActionResult for each action that may still run; refused[i] is why action i may not."""
    before_url, out, stop = page.url, [], ""
    batch = len(actions) > 1 and all(action.type in FILLS for action in actions)
    seen = [_look(page, action) for action in actions] if batch else []
    for index, (action, bad) in enumerate(zip(actions, refused)):
        if batch and index and not stop:
            if actions[index - 1].type == "select":
                page.wait_for_timeout(200)  # a list that depends on this one reloads now
            if page.url != before_url or seen[index] is None or _look(page, action) != seen[index]:
                stop = f"{NOT_RUN}: the form changed after the field before it"
        if stop:
            out.append(ActionResult(False, stop))
        elif bad:
            out.append(ActionResult(False, bad if isinstance(bad, str) else "no_element_found"))
        elif page.url != before_url and action.type not in FREE_AFTER_NAV:
            out.append(ActionResult(False, "stale_after_navigation"))  # its target was on the old page
        else:
            out.append(do(page, action))
        if batch and not out[-1].success and not stop:
            stop = f"{NOT_RUN}: the field before it failed"
    return out
