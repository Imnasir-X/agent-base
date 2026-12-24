"""Rule-based planner: turns the task's wording into checked steps. No model, deterministic.

First a composed site recipe (plan_recipes.py) for the start URL's app; otherwise, from the wording:

Split: on "then", and on a comma before a verb ("..., type ...", "..., click ...");
a trailing "and submit" / "and press enter" joins the step before it.
Expect, from the step's words only (never from the eval's success checks):
    type 'X' into Y   -> {"field_value": [Y, X]}   (with submit: {"page_changes": true})
    select 'X'        -> {"option_selected": X}
    anything else     -> {"page_changes": true}    (a click, a solved puzzle, ...)
risky: the step's words name a commit (approver's word list; "order" only as a verb).
revise: the failed step gets a fresh turn budget (+1, at most 5); finished steps
stay done. A rules plan cannot think of a new route; plan_model can.
"""
import re

import plan_recipes
from plan import Plan, PlanError, Step, plan_from
from plan_steps import commits

_SPLIT = re.compile(r"\s*\bthen\b\s*|\s*,\s*(?=(?:and\s+)?(?:type|click|select|press|choose|open|submit)\b)", re.I)
_TYPE = re.compile(r"^type '([^']*)' into (.+?)$", re.I)
_SELECT = re.compile(r"^(?:select|choose) '([^']*)'", re.I)
_TAIL = re.compile(r"^(?:and\s+)?(?:submit|press enter)\.?$", re.I)


def clauses(task: str) -> list[str]:
    parts = [part.strip(" ,.") for part in _SPLIT.split(task or "") if part and part.strip(" ,.")]
    out: list[str] = []
    for part in parts:
        if _TAIL.match(part) and out:
            out[-1] = f"{out[-1]} and {part.split()[-1].lower()}"
        else:
            out.append(re.sub(r"^and\s+", "", part, flags=re.I))
    return out or [task.strip()]


def step_for(goal: str) -> Step:
    submit = bool(re.search(r"\band (submit|enter)$", goal, re.I))
    core = re.sub(r"\s+and (submit|enter)$", "", goal, flags=re.I)
    typed, chosen = _TYPE.match(core), _SELECT.match(core)
    if typed and not submit:
        expect = {"field_value": [typed.group(2).strip(), typed.group(1)]}
    elif chosen:
        expect = {"option_selected": chosen.group(1)}
    else:
        expect = {"page_changes": True}
    return Step(goal[0].upper() + goal[1:], expect, 2, submit or commits(goal))


def make(task: str, url: str = "") -> Plan:
    steps = plan_recipes.steps_for(task, url)
    if steps:
        try:
            return plan_from({"steps": steps}, "rules", 1, "first plan")
        except PlanError:  # e.g. a goal over the length limit: fall back to the wording
            pass
    return plan_from({"steps": [step_for(goal).__dict__ for goal in clauses(task)]}, "rules", 1, "first plan")


def revise(state, reason: str) -> Plan:
    """A new version: done steps stay done, the failed one is retried with one more turn."""
    steps = []
    for index, raw in enumerate(state.plan):
        step = dict(raw)
        if index == state.step_index:
            step.update(status="todo", max_turns=min(5, int(step.get("max_turns") or 2) + 1))
        elif step.get("status") != "done":
            step["status"] = "todo"
        steps.append(step)
    return plan_from({"steps": steps}, "rules", state.plan_version + 1, f"retry after {reason}")
