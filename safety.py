"""Stage 9: the one Safety Policy. It reads the Snapshot (page truth), never the ModelView.

check(actions, snapshot, approver) returns a Verdict:
  deny   never run, nobody is asked: a goto to a host outside the allowlist,
         or a risky action when no human channel exists (fail closed)
  ask    a person must decide now, but cannot answer yet: the approver
         returned None, so the episode pauses (WAITING_FOR_HUMAN)
  allow  run it
Risk rules live in approver.is_risky (commit words, Enter, submit, site-flagged
or unknown targets, unsnapped points, risky skills). An approver, when given,
sees every turn that would run: approver.approve allows safe turns itself and
only puts risky ones to a person (or denies them in eval mode).
"""
from dataclasses import dataclass
from urllib.parse import urlparse

import guard
from approver import is_risky


@dataclass(frozen=True)
class Verdict:
    decision: str  # allow | ask | deny
    reason: str = ""
    risky: bool = False


def _forbidden_goto(actions) -> str | None:
    for action in actions:
        if action.type == "goto":
            host = (urlparse(str(action.params.get("url") or "")).hostname or "").lower()
            if host not in guard.allow_hosts():
                return host or "no_host"
    return None


def _ask(approver, actions, snapshot):
    try:
        return approver(actions, snapshot)
    except TypeError:
        return approver(actions)


def check(actions, snapshot, approver=None) -> Verdict:
    if not actions:
        return Verdict("allow")
    host = _forbidden_goto(actions)
    if host:
        return Verdict("deny", f"domain:{host}", True)
    risky = is_risky(actions, snapshot)
    if approver is None:
        return Verdict("deny", "no_approver", True) if risky else Verdict("allow")
    answer = _ask(approver, actions, snapshot)
    if answer is None:
        return Verdict("ask", "waiting_approval", risky)
    return Verdict("allow", "approved" if risky else "", risky) if answer else Verdict("deny", "not_approved", risky)
