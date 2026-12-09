"""The loop. It imports no Playwright or model SDK.

Actions are validated and grounded before execution. Plans add scripted
actions and per-subgoal checks; approval-flagged targets still pause.
"""
import time
import uuid

import feedback_hooks as hooks
import lessons
import recovery
from action_schema import validate_all
from grounding import ground_all
from agent_base import guard
from agent_base.actions import execute_turn
from agent_base.approver import is_risky, must_pause
from agent_base.logger import log_turn_end, log_turn_start, remember, scrub
from agent_base.perception import observe
from agent_base.plan_gate import prepare
from agent_base.plan_run import capture, executable, mark_url, scripted_actions, settle
from agent_base.planner import context, next_subgoal
from agent_base.reward import reward as score_episode
from agent_base.state import advance


def approved(actions, approver) -> bool:
    """None allows ordinary actions. A callable gates the whole turn."""
    if approver is None:
        return True
    return bool(approver(actions))


def _answer(actions, obs, answerer, state):
    from agent_base.actions import ActionResult
    state.pending_approval = [{"type": a.type, "params": dict(a.params)} for a in actions]
    if answerer is None:
        return [], "waiting_user"
    reply = str(answerer(actions, obs))
    remember(reply)
    for action in actions:
        if action.type == "ask_user":
            action.params["answer"] = reply
    state.pending_approval = None
    return [ActionResult(True, "")], None


def run_episode(page, state, decide, approver=None, max_steps: int = 5, answerer=None) -> dict:
    turns = 0
    latency_total = 0
    taken = []
    finished = False
    while state.step < max_steps and state.step < guard.ceiling():
        started = time.perf_counter()
        obs = observe(page)
        if lessons.enabled():
            obs = lessons.apply(obs, state.task)
        stop = guard.blocked(state, obs)
        if stop:
            turn_id = uuid.uuid4().hex[:12]
            log_turn_start(turn_id, state, obs, [])
            log_turn_end(turn_id, state.step, [], int((time.perf_counter() - started) * 1000), 0, stop)
            break
        state.subgoal = next_subgoal(state, obs)
        if state.hints is None:
            state.hints = context(state.task, obs.url)
        if state.plan:
            mark_url(state, page)
            prepare(state, page)
        actions = []
        error = None
        scripted = scripted_actions(state) if state.plan else None
        try:
            proposed = scripted if scripted is not None else list(decide(obs, state))
            if state.plan:
                capture(state, proposed)
                actions = executable(state, proposed)
            else:
                actions = ground_all(validate_all(proposed), obs.elements)
        except Exception as exc:
            error = "model:" + scrub(str(exc))[:300]
        turn_id = uuid.uuid4().hex[:12]
        log_turn_start(turn_id, state, obs, actions)
        results = []
        try:
            if error:
                pass
            elif any(action.type == "ask_user" for action in actions):
                results, error = _answer(actions, obs, answerer, state)
            elif must_pause(actions, obs, approver):
                state.pending_approval = [{"type": a.type, "params": dict(a.params)} for a in actions]
                error = "not_approved"
            else:
                before_url = page.url
                results = execute_turn(page, actions)
                hooks.log_targets(actions, obs, before_url, page.url)
                if recovery.enabled() and hooks.clicked(actions, results) and not is_risky(actions, obs):
                    if recovery.check_and_backtrack(page, before_url, state.task):
                        results = hooks.mark_dead_end(actions, results, obs)
        except Exception as exc:
            error = scrub(str(exc))
        finally:
            latency = int((time.perf_counter() - started) * 1000)
            usage = getattr(decide, "last_usage", None)
            log_turn_end(turn_id, state.step, results, latency, len(actions), error, usage)
        latency_total += latency
        turns += 1
        taken.extend({"type": a.type, "params": dict(a.params)} for a in actions)
        advance(state, actions, results)
        if (error or "").startswith("model:") or error == "waiting_user":
            break
        if state.plan:
            if settle(state, page):
                break
        elif _finished(actions, results):
            if not hooks.replan_empty_finish(state, taken):
                finished = True
                break
    planned = bool(state.plan and state.plan.get("status") == "done")
    episode = {
        "success": planned if state.plan else finished,
        "num_turns": turns,
        "latency_ms": latency_total,
        "actions": scrub(taken),
    }
    if state.plan:
        episode["subgoals"] = list(state.plan.get("results") or [])
        episode["replans"] = state.plan.get("replans") or 0
    episode["reward"] = score_episode(episode)
    return episode


def _finished(actions, results) -> bool:
    for index, action in enumerate(actions):
        if action.type != "done":
            continue
        if index >= len(results) or results[index].success:
            return True
    return False
