"""Hard stops before a run touches a real site.

A step ceiling, a repeat-failure stop, and a domain allowlist. The loop
calls blocked() after observe and before the action runs.
"""
import os
from urllib.parse import urlparse


def ceiling() -> int:
    return int(os.environ.get("HARNESS_MAX_STEPS", "8"))


def allow_hosts() -> set[str]:
    raw = os.environ.get("HARNESS_ALLOW_DOMAINS", "127.0.0.1,localhost")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _same(rec: dict) -> tuple:
    params = rec.get("params") or {}
    return (rec.get("type"), str(params.get("id")), rec.get("reason"))


def repeated(state, limit: int = 3) -> bool:
    fails = list(state.failures or [])
    if len(fails) < limit:
        return False
    last = fails[-limit:]
    return len({_same(rec) for rec in last}) == 1


def looping(urls: list[str]) -> str | None:
    """The pages, when the last six turns went round between two or three of them (A B A B A B): a loop, not progress."""
    last = list(urls)[-6:]
    for period in (2, 3):
        if len(last) == 6 and len(set(last)) == period and all(last[i] == last[i - period] for i in range(period, 6)):
            return ", ".join(last[:period])
    return None


LOOP = ("You are going round in circles between the same pages ({pages}). Stop paging back and forth: use the search "
        "box or a filter, or open a different page.")


def refusal(action, state) -> str:
    """Why this action may not run, or "": not on the page, or a second edit of a field the last turn filled."""
    params = action.params or {}
    if params.get("grounded_by") == "dom_missing":
        return "no_element_found"  # grounding: not on the snapshot
    last, pages = (state.completed or [{}])[-1], list(state.visited or [])[-2:]
    same_page = len(pages) == 2 and pages[0] == pages[1]
    if action.type == "type" and last.get("type") == "type" and same_page and \
            str((last.get("params") or {}).get("id")) == str(params.get("id")):
        return (f"already_typed: the last turn typed {str(last['params'].get('text', ''))[:60]!r} into this field; "
                "it now shows your own value, not the original. Do not type it again: save or submit.")
    return ""


def blocked(state, observation) -> str | None:
    """Return a stop reason, or None when the turn may proceed."""
    if state.step >= ceiling():
        return "step_limit"
    if repeated(state):
        return "repeated_failure"
    host = (urlparse(getattr(observation, "url", "") or "").hostname or "").lower()
    if host and host not in allow_hosts():
        return "domain_blocked"
    return None
