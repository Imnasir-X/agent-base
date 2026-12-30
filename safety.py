"""Stage 9: the one Safety Policy. It reads the Snapshot (page truth), never the ModelView.

check(actions, snapshot, approver) returns a Verdict:
  deny   never run, nobody is asked: a goto or an upload to a host outside the allowlist,
         a search that would send the site a private value nobody gave for it
         (private_query, search_rule.py), a risky action whose commit (refund, delete, send ...) the task never
         asked for (out_of_scope: it came from page text, not the person),
         or a risky action when no human channel exists (fail closed)
  ask    a person must decide now, but cannot answer yet: the approver
         returned None, so the episode pauses (WAITING_FOR_HUMAN)
  allow  run it ("mandated": a dictated, confirmed commit covers it exactly; mandate.py)
Risk rules live in approver.is_risky (commit words, Enter, submit, site-flagged
or unknown targets, unsnapped points, risky skills). An approver, when given,
sees every turn that would run: approver.approve allows safe turns itself and
only puts risky ones to a person (or denies them in eval mode).
"""
from dataclasses import dataclass
from urllib.parse import urlparse

import guard
import mandate as mandates
import scope
import search_rule
import uploads
from approver import is_risky
from signin import OWN  # noqa: F401  (runtime.py asks for it here)


@dataclass(frozen=True)
class Verdict:
    decision: str  # allow | ask | deny
    reason: str = ""
    risky: bool = False
    items: tuple = ()  # mandate items a "mandated" allow spends


def _forbidden_host(actions, snapshot) -> str | None:
    for action in actions:
        if action.type == "goto":
            host = (urlparse(str(action.params.get("url") or "")).hostname or "").lower()
            if host not in guard.allow_hosts():
                return host or "no_host"
        if action.type == "upload":  # a widget or form of another site: the file would go there
            host = uploads.goes_to(next((el for el in snapshot.elements or [] if el.get("id") == action.params.get("id")), {}), snapshot.url)
            if host not in guard.allow_hosts():
                return host or "no_host"
    return None


def _out_of_scope(actions, snapshot, task: str) -> str:
    for action in actions:
        eid = (action.params or {}).get("id")
        el = next((el for el in snapshot.elements or [] if el.get("id") == eid), {}) if eid is not None else {}
        extra = scope.outside(task, f"{el.get('text') or ''} {el.get('context') or ''}")
        if extra:
            return ",".join(sorted(extra))
    return ""


def _ask(approver, actions, snapshot):
    try:
        return approver(actions, snapshot)
    except TypeError:
        return approver(actions)


def check(actions, snapshot, approver=None, task: str = "", state=None) -> Verdict:
    """state, when given, brings the confirmed mandate and what the episode typed (mandate.covers)."""
    if not actions:
        return Verdict("allow")
    host = _forbidden_host(actions, snapshot)
    if host:
        return Verdict("deny", f"domain:{host}", True)
    leak = search_rule.leak(actions, snapshot, task, state)
    if leak:
        return Verdict("deny", leak, True)
    risky = is_risky(actions, snapshot)
    extra = _out_of_scope(search_rule.steps(actions), snapshot, task) if risky and task else ""  # a skill's steps too
    if extra:
        return Verdict("deny", f"out_of_scope:{extra}", True)
    items = getattr(state, "mandate", None)
    covered = mandates.covers(items, actions, snapshot, mandates.typed_texts(state.completed)) if risky and items else None
    if covered is not None:
        return Verdict("allow", "mandated", True, tuple(covered))
    if approver is None:
        return Verdict("deny", "no_approver", True) if risky else Verdict("allow")
    answer = _ask(approver, actions, snapshot)
    if answer is None:
        return Verdict("ask", "waiting_approval", risky)
    return Verdict("allow", (answer if isinstance(answer, str) else "approved") if risky else "", risky) if answer else Verdict("deny", "not_approved", risky)
