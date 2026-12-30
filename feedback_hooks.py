"""Feedback-loop hooks the runtime calls: target logging and dead-end marking.

Each writes events through the episode's emit, so failure_analysis reads them
from the same log as everything else. Signatures are taken from the Snapshot
(every element), so they stay stable whatever the ModelView left out. The
no-progress replan rule moved to progress.py (decision) and reducer.py (state).
"""
import lessons


def clicked(actions, results) -> bool:
    return any(a.type == "click_element" and i < len(results) and results[i].success
               for i, a in enumerate(actions))


def log_targets(emit, actions, snapshot, before_url, after_url) -> None:
    """One event per executed turn: each target's label signature and whether the page moved."""
    sigs = lessons.signatures(snapshot.elements)
    targets = [{"type": a.type, "sig": sigs.get(a.params.get("id"))} for a in actions if a.params.get("id") in sigs]
    if targets:
        emit("targets", targets=targets, url_before=before_url, url_after=after_url,
             names=[str(next((el.get("label") if a.type != "click_element" and el.get("label") else el.get("text") for el in snapshot.elements
                              if el["id"] == a.params.get("id")), "") or "")[:60] for a in actions if a.params.get("id") in sigs])


def mark_dead_end(emit, actions, results, snapshot):
    from actions import ActionResult
    sigs = lessons.signatures(snapshot.elements)
    out = list(results)
    for i, a in enumerate(actions):
        if a.type == "click_element" and i < len(out) and out[i].success:
            out[i] = ActionResult(False, "dead_end")
            emit("recovery", action="backtrack", sig=sigs.get(a.params.get("id")))
    return out
