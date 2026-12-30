"""Stage 11: verify what an action did, and whether the goal is met.

Step check. The executor already judges every action by a change of URL,
DOM or pixels (actions._judge). An action may also declare what success looks
like in params["expect"]; each condition must then hold on the page after it
ran, or the result becomes a failure "expect:<condition>":
    {"url_contains": "/cart", "text_visible": "Saved", "text_absent": "Error"}

Goal check. An episode may carry success criteria, a named check from
eval_checks ({"check": "text_visible", "args": {"text": "All done"}}). A done
is then accepted only if the check holds; otherwise it fails as
"goal_not_met" and the loop replans. Without criteria a done is accepted as
"unverified". The scored eval never passes criteria to the agent: that would
hand it the answer key, so eval scores stay comparable with earlier rows.

Plan steps. check_plan_step() decides whether the active plan step is done,
from its own expect (written by the planner from the task's words):
    field_value [field, value]  an input labelled like field holds value
    option_selected value       some dropdown shows value (by value or label)
    checked label               a checkbox labelled like label is ticked
    page_changes true           an acting action this turn changed the page
    text_visible / url_contains as above
"""
import re

import done_gate
import list_pages
import worklist
from actions import ActionResult, locate


def _holds(page, name: str, value) -> bool:
    if name == "url_contains":
        return str(value) in page.url
    if name in ("text_visible", "text_absent"):
        loc = page.get_by_text(str(value), exact=False)
        seen = loc.count() > 0 and loc.first.is_visible()
        return seen if name == "text_visible" else not seen
    return False  # an unknown condition never passes


def check_step(page, action, result: ActionResult) -> ActionResult:
    expect = (action.params or {}).get("expect")
    if not result.success or not isinstance(expect, dict) or action.type == "done":
        return result
    for name, value in expect.items():
        try:
            ok = _holds(page, name, value)
        except Exception:
            ok = False
        if not ok:
            return ActionResult(False, f"expect:{name}")
    return result


def check_goal(page, criteria: dict | None, state=None) -> str:
    """'verified', 'not_met' or 'unverified' (no criteria given)."""
    if not criteria:
        return "unverified"
    from eval_checks import run_check
    try:
        ok = run_check(page, criteria["check"], criteria.get("args") or {}, state)
    except Exception:
        ok = False
    return "verified" if ok else "not_met"


def check_turn(page, actions, results, criteria=None, state=None) -> tuple[list[ActionResult], str | None]:
    """Step checks for every action; a goal check for a successful done. Returns (results, goal)."""
    out = [check_step(page, action, result) for action, result in zip(actions, results)]
    for index, action in enumerate(actions):  # setting a field to what it already shows: name the button that applies it
        if action.type in ("select", "type") and index < len(out) and out[index].reason in ("no_screen_change", "no_dom_change"):
            forms = done_gate.forms_of(page)
            if forms:
                button = repr(forms[0]["button"])
                out[index] = ActionResult(False, f"already_set: that field already shows this; nothing changes until "
                                                 f"you press {button}. Press {button} now; do not set it again.")
    goal = None
    for index, action in enumerate(actions):
        if action.type in ("done", "worklist") and index < len(out) and out[index].success and state is not None:
            pushed = done_gate.unsaved(page, state)  # a form changed and never saved or applied (done_gate.py)
            if not pushed and action.type == "done":  # "it is still loading" is not an answer yet
                answer = (action.params or {}).get("answer")
                pushed = (done_gate.not_at_the_end(state) or done_gate.uncounted(state, answer, page) or done_gate.later_message(state, answer)
                          or done_gate.unfinished(state, answer) or done_gate.loading(page, state, answer))
            if pushed:
                out[index] = ActionResult(False, pushed)
                continue
            if action.type == "worklist" and worklist.more_pages(page, state):
                out[index] = ActionResult(True, worklist.MORE)  # this page's share: the next page is open now
        if action.type == "done" and index < len(out) and out[index].success:
            pushed = None if criteria or state is None else done_gate.push_back(state)
            if pushed:  # a claim never tried, or a batch not checked: refused once (done_gate.py)
                out[index] = ActionResult(False, pushed)
                continue
            turned = None if criteria or state is None or page is None else list_pages.turn_page(page, action, state)
            if turned:  # this page's share of a whole list (the next page is open), or a list too long to page through
                out[index] = turned
                continue
            goal = check_goal(page, criteria, state)
            if goal == "not_met":
                out[index] = ActionResult(False, "goal_not_met")
    return out, goal


ACTING = ("click_element", "click_xy", "type", "select", "key", "composite", "fill_secret", "goto", "back")
_WORD = re.compile(r"[a-z0-9@.]+|[\u0980-\u09ff]+")


def _like(label: str, elements, tags) -> list[dict]:
    words = set(_WORD.findall((label or "").lower()))
    return [el for el in elements if el.get("tag") in tags and words & set(_WORD.findall((el.get("text") or "").lower()))]


def _value(page, el) -> str | None:
    loc = locate(page, el["id"])
    return loc.input_value(timeout=1000) if loc.count() == 1 else None


def _step_holds(page, snapshot, name, value, actions, results) -> bool:
    if name == "page_changes":
        return any(a.type in ACTING and i < len(results) and results[i].success for i, a in enumerate(actions))
    if name == "field_value":
        return any(_value(page, el) == value[1] for el in _like(value[0], snapshot.elements, ("input", "textarea")))
    if name == "option_selected":
        script = """v => [...document.querySelectorAll('select')].some(s => s.value === v ||
            (s.selectedOptions[0] && s.selectedOptions[0].text.trim() === v))"""
        return any(frame.evaluate(script, value) for frame in page.frames)
    if name == "checked":
        return any(locate(page, el["id"]).is_checked()
                   for el in _like(value, snapshot.elements, ("input",)))
    return _holds(page, name, value)


def check_plan_step(page, snapshot, step: dict, actions, results) -> tuple[bool, str]:
    """(done, evidence) for the active plan step after this turn."""
    for name, value in (step.get("expect") or {}).items():
        try:
            ok = _step_holds(page, snapshot, name, value, actions, results)
        except Exception:
            ok = False
        if not ok:
            return False, f"{name} not met"
    return True, ", ".join(step.get("expect") or {})
