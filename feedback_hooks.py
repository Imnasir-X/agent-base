"""Feedback-loop hooks the agent loop calls: target logging, dead-end marking, replan.

Kept out of agent.py so the loop stays short. Each hook is a no-op unless its
flag is on (HARNESS_RECOVERY, HARNESS_REPLAN); log_targets always runs, since
failure_analysis needs the element signatures to turn failures into lessons.
"""
import os
import time

import lessons
from logger import log_episode

def clicked(actions, results) -> bool:
    return any(a.type == "click_element" and i < len(results) and results[i].success
               for i, a in enumerate(actions))


def log_targets(actions, obs, before_url, after_url) -> None:
    """One line per executed turn: each target's label signature and whether the page moved."""
    sigs = lessons.signatures(obs.elements)
    targets = [{"type": a.type, "sig": sigs.get(a.params.get("id"))} for a in actions if a.params.get("id") in sigs]
    if targets:
        log_episode("targets", {"targets": targets, "url_before": before_url, "url_after": after_url})


def mark_dead_end(actions, results, obs):
    from actions import ActionResult
    sigs = lessons.signatures(obs.elements)
    out = list(results)
    for i, a in enumerate(actions):
        if a.type == "click_element" and i < len(out) and out[i].success:
            out[i] = ActionResult(False, "dead_end")
            log_episode("recovery", {"kind": "backtrack", "sig": sigs.get(a.params.get("id"))})
    return out


def replan_empty_finish(state, taken) -> bool:
    """Planning rule (HARNESS_REPLAN=1): a done with no progress yet gets one wait-and-look again.

    Returns True when the loop should keep going instead of stopping.
    """
    if os.environ.get("HARNESS_REPLAN", "0") != "1" or getattr(state, "_replanned", False):
        return False
    progress = [rec for rec in state.completed if rec.get("type") not in ("done", "wait")]
    if progress:
        return False
    state._replanned = True
    state.completed = [rec for rec in state.completed if rec.get("type") != "done"]
    log_episode("replan", {"why": "done_without_progress", "step": state.step})
    time.sleep(1.5)
    return True
