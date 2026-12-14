"""Stage 12: Task Progress. After every turn, pick exactly one next step.

    continue  the turn worked and the task is not finished
    replan    something failed (or was refused) and budget is left: the failure
              is in the state (last_failure), so the policy picks differently
    complete  a done that the verifier accepted
    wait      the episode needs a person (a question or an approval)
    stop      model error, a guard stop, or the budget is spent

Pure: it reads the turn's actions, results and error plus the state and
settings, and returns a decision. The runtime turns it into events.
"""
from dataclasses import dataclass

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
    if (error or "").startswith("model:"):
        return Next("stop", "model_error")
    if error in GUARD_STOPS:
        return Next("stop", error)
    if finished(actions, results):
        if settings.replan and not state.replanned and not _progress_made(state):
            return Next("replan", "done_without_progress")
        return Next("complete", "done")
    failed = error or next((r.reason for r in results if not r.success), "")
    if state.step >= settings.budget():
        return Next("stop", "budget_exhausted")
    return Next("replan", failed) if failed else Next("continue")
