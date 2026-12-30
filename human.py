"""The human channel: questions (ask_user) and approvals, now or later.

A person can answer during the turn (an answerer or approver that replies),
or later: the episode then moves to WAITING_FOR_HUMAN and the loop stops.
answer() delivers a later reply; resolve_approval() delivers a later
approval decision. Both are events, so the pause survives a restart: the log
says exactly what is waiting and on which page.
"""
import time
import uuid

import fresh
import page_dialogs
from actions import Action, ActionResult
from episode import RUNNING, WAITING, IllegalTransition
from logger import remember


def ask(episode, actions, snapshot, answerer):
    """ask_user during a turn: answer now, or report that the episode must wait."""
    if answerer is None:
        return [], "waiting_user", None
    reply = str(answerer(actions, snapshot))
    remember(reply)
    episode.emit("user_answer", answer=reply)
    return [ActionResult(True, "")], None, None


def hold(episode, snapshot, actions) -> None:
    """Record what waits for approval, bound to this exact page (its DOM hash)."""
    asks = next((q for a in actions if (q := page_dialogs.question(episode.state, (a.params or {}).get("id"), snapshot.url))), "")
    episode.emit("approval_requested", url=snapshot.url, asks=asks, dom_hash=snapshot.dom_hash,
                 actions=[{"type": a.type, "params": dict(a.params)} for a in actions], covers=fresh.sign(actions, snapshot), calm=fresh.calm(getattr(snapshot, "text", "")))


def answer(episode, reply: str) -> None:
    """A later reply to a pending ask_user: record it and let the episode run again."""
    if episode.status != WAITING:
        raise IllegalTransition(f"no question is waiting (status {episode.status})")
    remember(str(reply))
    episode.emit("user_answer", answer=str(reply))
    episode.move(RUNNING, "answered")


def pending_request(episode):
    """The approval the episode waits on, or None."""
    if episode.status != WAITING:
        return None
    request = episode.log.last("approval_requested")
    resolved = episode.log.last("approval_resolved")
    if request is None or (resolved is not None and resolved.seq > request.seq):
        return None
    return request


def resolve_approval(episode, page, granted: bool) -> list[ActionResult]:
    """A person's later decision on a held approval. The grant covers the exact actions on the
    exact page: if the page changed since, nothing runs. Then call runtime.run to continue."""
    import runtime
    from perception import observe
    request = pending_request(episode)
    if request is None:
        raise RuntimeError("no approval is waiting")
    snap = observe(page)
    actions = [Action(item["type"], dict(item["params"])) for item in request.data["actions"]]
    same = fresh.same_page(request.data, actions, snap)
    episode.emit("approval_resolved", granted=bool(granted), page_unchanged=same)
    episode.move(RUNNING, "approved" if granted and same else "rejected" if not granted else "page_changed")
    if not (granted and same):
        return []
    started, turn_id = time.perf_counter(), uuid.uuid4().hex[:12]
    runtime.record_intent(episode, turn_id, snap, actions, None)
    results = runtime.execute(episode, page, snap, actions, [False] * len(actions), True)
    runtime.record_outcome(episode, turn_id, results, started, len(actions), None, None, None)
    return results
