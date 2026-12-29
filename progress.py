"""Stage 12: Task Progress. After every turn, pick exactly one next step.

    continue  the turn worked and the task is not finished
    replan    something failed (or was refused) and budget is left: the failure
              is in the state (last_failure), so the policy picks differently
    complete  a done that the verifier accepted, or, with a plan, every step verified
    wait      the episode needs a person (a question or an approval)
    stop      model error, a guard stop, or the budget is spent

With a plan, a done from the policy is not enough: the task completes when
the verifier has accepted every step. An active step that used up its
max_turns asks for a replan ("step_budget"); the runtime then lets the
planner revise, or stops with "plan_failed" when no replans are left.

Pure: it reads the turn's actions, results and error plus the state and
settings, and returns a decision. The runtime turns it into events.
"""
from dataclasses import dataclass

import whole_list
from worklist import todo

GUARD_STOPS = ("step_limit", "repeated_failure", "domain_blocked")


@dataclass(frozen=True)
class Next:
    kind: str  # continue | replan | complete | wait | stop
    reason: str = ""


def finished(actions, results) -> bool:
    for index, action in enumerate(actions):
        if action.type == "done" and (index >= len(results) or results[index].success):
            return True
    return False


def _progress_made(state) -> bool:
    return any(rec.get("type") not in ("done", "wait") for rec in state.completed)


def decide(state, actions, results, error, settings) -> Next:
    """state is the state after the turn's outcome event."""
    if error in ("waiting_user", "waiting_approval"):
        return Next("wait", error)
    if (error or "").startswith("model:unavailable"):
        return Next("stop", "model_unavailable")  # the API was busy or over its limit (model_http.py): not the agent
    if (error or "").startswith("model:"):
        return Next("stop", "model_error")
    if error in GUARD_STOPS:
        return Next("stop", error)
    if state.plan:
        return _with_plan(state, actions, results, error, settings)
    if finished(actions, results):
        if todo(state):
            return Next("continue", "next_item")  # the done closed one worklist item (worklist.py)
        if whole_list.turned(results):
            return Next("continue", "next_page")  # the done answered one page of a list (whole_list.py)
        if settings.replan and not state.replanned and not _progress_made(state):
            return Next("replan", "done_without_progress")
        return Next("complete", "done")
    failed = error or next((r.reason for r in results if not r.success), "")
    if state.step >= settings.budget():
        return Next("stop", "budget_exhausted")
    return Next("replan", failed) if failed else Next("continue")


def _with_plan(state, actions, results, error, settings) -> Next:
    from plan import all_done, current
    if all_done(state):
        return Next("complete", "plan_done")
    if state.step >= settings.budget():
        return Next("stop", "budget_exhausted")
    step = current(state)
    if step and state.step_turns >= int(step.get("max_turns") or 2):
        return Next("replan", "step_budget")
    if finished(actions, results):
        return Next("replan", "plan_incomplete")  # the policy said done, the verifier did not agree
    failed = error or next((r.reason for r in results if not r.success), "")
    return Next("replan", failed) if failed else Next("continue")
