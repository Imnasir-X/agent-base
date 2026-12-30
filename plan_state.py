"""What a new plan, a finished step and a failed step do to the state (reducer.py). Pure."""
from dataclasses import replace

from planner import next_subgoal


def _activate(steps: list[dict], index: int) -> list[dict]:
    return [{**one, "status": "active"} if i == index and one.get("status") != "done" else one
            for i, one in enumerate(steps)]


def plan(state, data: dict):
    steps = [dict(step) for step in data.get("steps") or []]
    index = next((i for i, step in enumerate(steps) if step.get("status") != "done"), len(steps))
    new = replace(state, plan=_activate(steps, index), step_index=index, step_turns=0,
                  plan_version=int(data.get("version") or 1), plan_source=str(data.get("source") or ""))
    return replace(new, subgoal=next_subgoal(new, None))


def step(state, index: int, status: str):
    steps = [{**one, "status": status} if i == index else dict(one) for i, one in enumerate(state.plan)]
    if status == "done":
        new = replace(state, plan=_activate(steps, index + 1), step_index=index + 1, step_turns=0)
    else:
        new = replace(state, plan=steps)
    return replace(new, subgoal=next_subgoal(new, None))
