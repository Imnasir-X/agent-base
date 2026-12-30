"""The turn loop (ARCHITECTURE.md). No Playwright or model imports. One turn, stage by stage:
  1-2 observe -> Snapshot            3 guard, then handoff (the page needs the person), every turn
  4-5 context_builder -> ModelView   6 the policy proposes   7 validate   8 ground on the Snapshot
  9 safety on the Snapshot: allow | ask | deny   10 execute (stop after a navigation)   11 verify   12 progress
Every stage appends events through episode.emit; the reducer is the only writer of state."""
import time
import uuid

import downloads
import feedback_hooks as hooks
import form_batch
import fresh
import guard
import handoff_rules
import human
import once
import page_dialogs
import planner
import progress
import propose
import recovery
import safety
import uploads
import verifier
import worklist
from actions import ActionResult, execute_turn
from context_builder import build
from episode import COMPLETED, CREATED, RUNNING, STOPPED, WAITING
from grounding import boxes
from logger import scrub
from perception import observe


def run(episode, page, policy, approver=None, answerer=None, criteria=None) -> dict:
    """Drive turns until the episode completes, stops, or waits for a person."""
    tally = {"turns": 0, "latency_ms": 0, "actions": []}
    if episode.status == CREATED:
        episode.move(RUNNING, settings=episode.settings.as_dict())
    while episode.status == RUNNING:
        if stop := "user_stop" if episode.stop_requested else "budget_exhausted" if episode.state.step >= episode.settings.budget() else None:
            episode.move(STOPPED, stop)
            break
        turn(episode, page, policy, approver, answerer, criteria, tally)
    answers = [a["params"].get("answer") for a in tally["actions"] if a["type"] == "done" and a["params"].get("answer")]
    return {"success": False, "num_turns": tally["turns"], "latency_ms": tally["latency_ms"], "answer": answers[-1] if answers else None,
            "actions": scrub(tally["actions"]), "status": episode.status, "stop_reason": episode.state.stop_reason}


def turn(episode, page, policy, approver, answerer, criteria, tally) -> None:
    started = time.perf_counter()
    page_dialogs.flag(snap := observe(page), episode.state)
    downloads.collect(episode, page)  # one that was slow to start
    turn_id = uuid.uuid4().hex[:12]
    if stop := guard.blocked(episode.state, snap):
        record_intent(episode, turn_id, snap, [], None)
        record_outcome(episode, turn_id, [], started, 0, stop, None, None)
        episode.move(STOPPED, stop)
        return
    if handoff_rules.hand_over(episode, snap, answerer):
        return
    if episode.state.hints is None:
        episode.emit("context", hints=planner.context(episode.state.task, snap.url), batch=planner.batch(episode.state.task))
    if episode.settings.planner != "off" and not episode.state.plan:
        planner.start(episode, snap)
    view = build(snap, episode.state, episode.settings)
    actions, error, results, goal = [], None, [], None
    try:
        actions = propose.next_actions(episode, policy, view, snap)
    except Exception as exc:
        error = "model:" + scrub(str(exc))[:300]
    record_intent(episode, turn_id, snap, actions, view)
    try:
        if not error:
            results, error, goal = _act(episode, page, snap, actions, approver, answerer, criteria)
    except Exception as exc: error = scrub(str(exc))  # noqa: E701
    latency = record_outcome(episode, turn_id, results, started, len(actions), error, getattr(policy, "last_usage", None), goal)
    tally["turns"] += 1
    tally["latency_ms"] += latency
    tally["actions"] += [{"type": a.type, "params": dict(a.params)} for a in actions]
    if episode.state.plan and not error:
        planner.after_turn(episode, page, snap, actions, results)
    _next(episode, page, snap, actions, results, error, goal)


def _act(episode, page, snap, actions, approver, answerer, criteria):
    if any(action.type == "ask_user" for action in actions):
        return human.ask(episode, actions, snap, answerer)
    refused = [guard.refusal(action, episode.state, snap.elements) or once.again(action, episode.state, snap)
               or form_batch.no_field(action, snap, episode.state) or uploads.refusal(action, snap, episode.state) for action in actions]
    verdict = safety.check(live := [a for a, bad in zip(actions, refused) if not bad], snap, approver, episode.state.task, episode.state)
    if live:
        episode.emit("safety", decision=verdict.decision, reason=verdict.reason, risky=verdict.risky, items=list(verdict.items))
    if verdict.decision == "ask":
        human.hold(episode, snap, live)
        return [], "waiting_approval", None
    if verdict.decision == "deny":  # each refused action carries why (not_approved, out_of_scope:refund ...) into last_failure
        return [ActionResult(False, verdict.reason) for _ in actions], "not_approved", None
    results = execute(episode, page, snap, actions, refused, verdict.risky, asked=verdict.reason != safety.OWN)
    results, goal = verifier.check_turn(page, actions, results, criteria, episode.state)
    if goal:
        episode.emit("verify", goal=goal)
    return results, None, goal


def execute(episode, page, snap, actions, refused, risky, asked=True) -> list[ActionResult]:
    before_url = page.url
    page_dialogs.arm(page, episode.state.task if risky and asked else None)
    out = form_batch.run(page, actions, refused, lambda on, action: fresh.refused(on, action, snap, risky)
                         or execute_turn(on, [uploads.ready(action, episode.state)])[0])
    out = downloads.collect(episode, page, out)
    hooks.log_targets(episode.emit, actions, snap, before_url, page.url)
    if risky and (did := once.committed(actions, out, snap, episode.state)):
        episode.emit("committed", items=did)
    if episode.settings.recovery and not risky and hooks.clicked(actions, out):
        if recovery.check_and_backtrack(page, before_url, episode.state.task):
            out = hooks.mark_dead_end(episode.emit, actions, out, snap)
    return out


def _next(episode, page, snap, actions, results, error, goal) -> None:
    decision = progress.decide(episode.state, actions, results, error, episode.settings)
    if decision.kind == "complete":
        episode.move(COMPLETED, decision.reason, goal=goal or ("plan_verified" if decision.reason == "plan_done" else "unverified"))
    elif decision.reason == "step_budget" and not planner.revise(episode, observe(page), decision.reason):  # the page as it is now
        episode.move(STOPPED, "plan_failed")
    elif decision.kind in ("stop", "wait"):
        episode.move(STOPPED if decision.kind == "stop" else WAITING, decision.reason)
    else:
        episode.emit("progress", next=decision.kind, reason=decision.reason)
        worklist.back(page, episode.state, decision.reason)
        if decision.reason == "done_without_progress":
            episode.emit("replan", why=decision.reason, step=episode.state.step)
            page.wait_for_timeout(1500)  # look again after delayed content has had time to appear


def record_intent(episode, turn_id, snap, actions, view) -> None:
    state, seen = episode.state, {"raw": snap.raw_screenshot_path, "som": snap.som_screenshot_path, "url": snap.url, "said": list(getattr(snap, "said", ()))}
    episode.emit("intent", turn_id=turn_id, step=state.step, task=state.task, subgoal=state.subgoal,
                 observation={**seen, "boxes": boxes(snap.elements, actions)},
                 view={"elements": len(view.elements), "dropped": view.dropped} if view else None,
                 actions=[{"type": a.type, "params": a.params} for a in actions], model=state.model_name)


def record_outcome(episode, turn_id, results, started, num_actions, error, usage, goal) -> int:
    latency = int((time.perf_counter() - started) * 1000)
    episode.emit("outcome", turn_id=turn_id, step=episode.state.step, num_actions=num_actions,
                 results=[{"success": r.success, "reason": r.reason} for r in results],
                 latency_ms=latency, error=error, usage=usage, goal=goal)
    return latency

