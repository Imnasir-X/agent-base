"""Hard stops before a run touches a real site: a step ceiling, a repeat-failure stop, a domain allowlist. The loop calls
blocked() after observe, before the action runs."""
import json
import os
from urllib.parse import urlparse

import press_words


def ceiling() -> int:
    return int(os.environ.get("HARNESS_MAX_STEPS", "8"))


def allow_hosts() -> set[str]:
    raw = os.environ.get("HARNESS_ALLOW_DOMAINS", "127.0.0.1,localhost")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _same(rec: dict) -> tuple:
    params = rec.get("params") or {}
    return (rec.get("type"), str(params.get("id")), rec.get("reason"), rec.get("at"))


QUIET = ("wait", "scroll", "ask_user")  # a success of these is not a way out of a loop
BLOCK = 6  # failed turns in a row on one page, whatever was tried
AGAIN = ("You did this 2 times on this page and nothing changed. A click, a skill or a point on the same element is the "
         "same step. Do something else: another element, another page, or finish with done and say what does not work.")


def act(rec: dict) -> tuple:
    """What a failed record tried, so that a click, a skill that only clicks and a point on one element are one act.
    Pure: skills.expand reads a file, and the reducer uses this."""
    kind, params = rec.get("type"), rec.get("params") or {}
    if kind == "composite":
        inner = params.get("params") or {}
        rest = set(inner) - {"id"}
        if "id" in inner and len(rest) < 2 and rest <= {"text", "query", "date", "option"}:
            word = next(iter(rest), None)
            return ("click_element" if not word else "select" if word == "option" else "type", str(inner["id"]))
        return (kind, str(params.get("name")), json.dumps(inner, sort_keys=True, ensure_ascii=False))
    if kind in ("done", "worklist", "ask_user"):
        return (kind, rec.get("reason"))  # different push-backs do not add up
    if kind == "click_xy":
        return (kind, *(round(float(params.get(axis) or 0) / 20) for axis in "xy"))
    own = {"key": "key", "goto": "url", "scroll": "direction"}.get(kind, "id")
    return (kind, str(params.get(own)))


def _failed(state) -> list[dict]:
    return [rec for rec in state.failures or [] if rec.get("reason") != "stale_after_navigation"]
def _no_way_out_since(state, rec: dict) -> bool:
    return all(done.get("type") in QUIET for done in (state.completed or [])[rec.get("after", 0):])


def tries(state) -> int:
    """In how many turns the newest failed act failed on this page, with no success since."""
    fails = _failed(state)
    if not fails:
        return 0
    newest = (act(fails[-1]), fails[-1].get("at"))
    return len({rec.get("step", index) for index, rec in enumerate(fails)
                if (act(rec), rec.get("at")) == newest and _no_way_out_since(state, rec)})


def _stuck(state) -> bool:
    """The last BLOCK turns all failed on one page, whatever they tried."""
    turns = {}
    for rec in _failed(state):
        turns.setdefault(rec.get("step"), rec)
    last = [turns.get(state.step - back) for back in range(1, BLOCK + 1)]
    return all(last) and len({rec.get("at") for rec in last}) == 1 and _no_way_out_since(state, last[-1])


def repeated(state, limit: int = 3) -> bool:
    fails = list(state.failures or [])
    same = len(fails) >= limit and len({_same(rec) for rec in fails[-limit:]}) == 1
    return same or tries(state) >= limit or _stuck(state)


def looping(urls: list[str]) -> str | None:
    """The pages, when the last six turns went round between two or three of them (A B A B A B): a loop, not progress."""
    last = list(urls)[-6:]
    for period in (2, 3):
        if len(last) == 6 and len(set(last)) == period and all(last[i] == last[i - period] for i in range(period, 6)):
            return ", ".join(last[:period])
    return None
LOOP = ("You are going round in circles between the same pages ({pages}). Stop paging back and forth: use the search "
        "box or a filter, or open a different page.")


def told(state) -> dict | None:
    """The next last_failure: a warning on the second try of one act, or a loop between pages the guard would not stop."""
    last = state.last_failure
    if not last:
        pages = looping(state.visited)
        return {"action": None, "reason": LOOP.format(pages=pages)} if pages else None
    reason = str(last.get("reason", ""))
    if tries(state) == 2 and AGAIN not in reason \
            and not reason.startswith(("not_approved", "out_of_scope", "done_check", "stale_after_navigation")):
        return {**last, "reason": f"{reason}. {AGAIN}"}
    return last


def _last_fill(completed: list) -> list[dict]:
    """The last successful record, or all that the last turn filled together (params.batch = 1..n, form_batch.py)."""
    out, above = [], None
    for rec in reversed(completed or []):
        number = (rec.get("params") or {}).get("batch")
        if out and (above is None or number is None or number >= above):
            break
        out, above = [*out, rec], number
    return out


def refusal(action, state, elements=()) -> str:
    """Why this action may not run, or "": not on the page, no list asked for, page not yet answered, field just filled."""
    import whole_list  # late: actions -> perception -> guard would be a cycle
    import worklist
    params = action.params or {}
    if action.type == "worklist" and not state.batch:
        return "no_worklist: this task is not done item by item. Take the next step, or finish with done."
    early = whole_list.page_first(action, state, elements) or worklist.saved_already(action, state)
    if early:
        return early
    if params.get("grounded_by") == "dom_missing":
        return "no_element_found"  # grounding: not on the snapshot
    pages = list(state.visited or [])[-2:]
    if action.type != "type" or len(pages) < 2 or pages[0] != pages[1]:
        return ""
    for last in _last_fill(state.completed):
        old = last.get("params") or {}
        now = next((el.get("value") for el in elements if str(el.get("id")) == str(params.get("id"))), None)
        if old.get("submit") or (now is not None and now != str(old.get("text", ""))):
            continue  # it was sent (another search), or the field gave its text away (a tag): this is new text
        if last.get("type") == "type" and str(old.get("id")) == str(params.get("id")):
            return (f"already_typed: the last turn typed {str(old.get('text', ''))[:60]!r} into this field; "
                    f"it now shows your own value, not the original. Do not type it again: {press_words.save_hint(params.get('id'), elements)}.")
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
