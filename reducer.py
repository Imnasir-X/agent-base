"""The one place episode state changes: reduce(state, event) -> a new TaskState.

Pure: no browser, no files, no clock, the input state is never mutated (dataclasses.replace). The same events from the same start rebuild the same state: replay, crash recovery, a live UI.

Events (kind -> effect):
  context      hints for the policy (skills, memory, lessons); batch: run the task item by item (worklist.py)
  intent       the turn's grounded actions become `proposed`; their notes on the page are kept (notes.py)
  handoff      the harness asks the person; its reply is kept in `handoffs`, not as a completed action
  user_answer  an ask_user reply: annotates the in-flight action, or (episode waiting) records the answered question
  approval_resolved  a person decided on a held approval: nothing is pending now
  outcome      results land in completed/failures; step + 1 (not for a guard stop); a held turn (not_approved,
               waiting_user, waiting_approval) sets pending_approval
  replan       planning rule: forget an unproven done and look again (once)
  plan         a new plan version: the first unfinished step becomes active
  step_done, step_failed  the verifier accepted the active step (the next is active), or it ran out of turns (replan)
  status, committed  the lifecycle status (episode.py checks it first); a risky step that ran (once.py)
  mandate      the person confirmed these dictated commits; a "mandated" safety event spends their uses
  rules        the owner's rules and dial for the task's areas (areas.py), read by the policy every turn
  attachments  files the person attached: pictures and document excerpts for the policy (attachments.py)
Unknown kinds (targets, safety, verify, recovery, ...) are audit records.
"""
from dataclasses import replace

from actions import ActionResult
import guard
import notes
import once
import whole_list
import worklist as work
from planner import next_subgoal

HELD = ("not_approved", "waiting_user", "waiting_approval")
GUARD_STOPS = ("step_limit", "repeated_failure", "domain_blocked")


def reduce(state, event):
    kind, data = event.kind, event.data
    if kind == "context":
        new = replace(state, hints=data.get("hints") or {}, batch=bool(data.get("batch")))
        return replace(new, subgoal=next_subgoal(new, None))
    if kind == "intent":
        url = str((data.get("observation") or {}).get("url") or "")
        actions, seen = data.get("actions") or [], (state.visited + [url])[-8:]
        return replace(state, proposed=[_copy(a) for a in actions], visited=seen, notes=notes.keep(state.notes, actions, url))
    if kind == "handoff":
        key = f"{data['blocker']}|{data['page']}"
        asks = (state.handoffs.get(key) or {}).get("asks", 0) + 1
        return replace(state, handoffs={**state.handoffs, key: {"asks": asks, "reply": None}}, handoff_open=key)
    if kind == "user_answer":
        return _answer(state, str(data.get("answer") or ""))
    if kind == "approval_resolved": return replace(state, pending_approval=None)  # noqa: E701
    if kind == "committed": return replace(state, commits=(state.commits + data["items"])[-once.MOST:])  # noqa: E701
    if kind == "outcome":
        return _outcome(state, data)
    if kind == "replan":
        kept = [rec for rec in state.completed if rec.get("type") != "done"]
        return replace(state, completed=kept, replanned=True)
    if kind == "plan":
        return _plan(state, data)
    if kind in ("step_done", "step_failed"):
        return _step(state, int(data["index"]), kind[5:])
    if kind == "mandate":
        return replace(state, mandate=[dict(item, used=0) for item in data.get("items") or []])
    if kind in ("rules", "attachments"):
        return replace(state, **{kind: [dict(item) for item in data.get("items") or []]})
    if kind == "safety" and data.get("reason") == "mandated":
        spent = [dict(item) for item in state.mandate]
        for index in data.get("items") or []:
            spent[index]["used"] += 1
        return replace(state, mandate=spent, risky_turns=state.risky_turns + 1)
    if kind == "safety" and data.get("risky"):
        return replace(state, risky_turns=state.risky_turns + 1)
    if kind == "status":
        return replace(state, status=data["status"], stop_reason=data.get("reason") or state.stop_reason)
    return state


def _copy(action: dict) -> dict:  # a note is page text: not for completed, last_failure or agent_memory
    return {"type": action.get("type"), "params": {k: v for k, v in (action.get("params") or {}).items() if k != "note"}}


def _answer(state, reply: str):
    if state.handoff_open:  # not the policy's question: it must not count as progress toward the task
        record = {**state.handoffs[state.handoff_open], "reply": reply}
        return replace(state, handoffs={**state.handoffs, state.handoff_open: record}, handoff_open="")
    if state.status == "waiting_for_human" and state.pending_approval:
        asked = [_copy(a) for a in state.pending_approval if a.get("type") == "ask_user"]
        done = [{**a, "params": {**a["params"], "answer": reply}, "success": True, "reason": ""} for a in asked]
        return replace(state, completed=state.completed + done, pending_approval=None)
    proposed = [{**a, "params": {**a["params"], "answer": reply}} if a["type"] == "ask_user" else a
                for a in (_copy(a) for a in state.proposed)]
    return replace(state, proposed=proposed, pending_approval=None)


def _outcome(state, data: dict):
    error = data.get("error")
    if error in GUARD_STOPS:
        return replace(state, proposed=[])  # the guard refused to start a turn: not a step
    results = [ActionResult(bool(r.get("success")), r.get("reason") or "") for r in data.get("results") or []]
    if error in HELD:
        state = replace(state, pending_approval=[_copy(a) for a in state.proposed])
    if state.plan:
        state = replace(state, step_turns=state.step_turns + 1)
    new = apply_results(state, state.proposed, results)
    return replace(new, last_failure=guard.told(new))


def _activate(steps: list[dict], index: int) -> list[dict]:
    return [{**step, "status": "active"} if i == index and step.get("status") != "done" else step
            for i, step in enumerate(steps)]


def _plan(state, data: dict):
    steps = [dict(step) for step in data.get("steps") or []]
    index = next((i for i, step in enumerate(steps) if step.get("status") != "done"), len(steps))
    new = replace(state, plan=_activate(steps, index), step_index=index, step_turns=0,
                  plan_version=int(data.get("version") or 1), plan_source=str(data.get("source") or ""))
    return replace(new, subgoal=next_subgoal(new, None))


def _step(state, index: int, status: str):
    steps = [{**step, "status": status} if i == index else dict(step) for i, step in enumerate(state.plan)]
    if status == "done":
        new = replace(state, plan=_activate(steps, index + 1), step_index=index + 1, step_turns=0)
    else:
        new = replace(state, plan=steps)
    return replace(new, subgoal=next_subgoal(new, None))


def apply_results(state, actions: list[dict], results: list[ActionResult]):
    """Record results, keep last_failure, step + 1, then the next subgoal. Returns a new state."""
    padded = list(results) + [ActionResult(False, "exception")] * max(0, len(actions) - len(results))
    completed, failures, last_failure = list(state.completed), list(state.failures), state.last_failure
    items, saw_failure = state.worklist, False
    for action, result in zip(actions, padded):
        if result.reason.startswith("not_run"):
            continue  # a field after one that changed the form (form_batch.py): neither done nor failed
        action = _copy(action)
        record = {**action, "success": result.success, "reason": result.reason}
        if result.success:
            completed.append(record)
            items = work.record(items, action, state.visited[-1] if state.visited else "", result.reason) if state.batch else items
        else:
            failures.append({**record, "at": (state.visited or [""])[-1], "step": state.step, "after": len(completed)})
            last_failure = {"action": action, "reason": result.reason}
            saw_failure = True
    new = replace(state, completed=completed, failures=failures, last_failure=last_failure if saw_failure or not padded else None,
                  step=state.step + (not whole_list.turned(padded)),  # the harness turned a page (10 at most): not the policy's step
                  proposed=[], worklist=items, notes=whole_list.record(state, actions, padded))
    return replace(new, subgoal=next_subgoal(new, None))
