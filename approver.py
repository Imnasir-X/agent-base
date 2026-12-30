"""Risk rules and the human approval channel. safety.py is the one caller in the loop.

Typing and reading are free, and so is submitting what only searches (search_rule.only_searches, judged from the
page). A commit needs approval: submit, Enter, a pay, delete, publish or schedule word, a button named just Post or Reply, a Bangla pay label, a button inside a delete or pay dialog, a custom widget (div,
span, li ...) inside a form that posts, a site-flagged element, or a click whose target
the snapshot does not hold (fail closed). Eval mode returns False and does not read stdin.
"""
import os

import press_words
from search_rule import BANG as _BANG
from search_rule import DANGER as _DANGER
from search_rule import only_searches

NATIVE = ("a", "button", "input", "select", "textarea", "option", "label", "summary")


def _el(observation, eid) -> dict:
    for el in observation.elements or []:
        if el.get("id") == eid:
            return el
    return {}


def _blob(action, el) -> str:
    params = action.params or {}
    parts = [
        params.get("text") or "", params.get("key") or "",
        el.get("text") or "", el.get("context") or "", el.get("form_action") or "",
    ]
    return " ".join(str(part) for part in parts).lower()


def _words(text: str) -> bool:
    if any(phrase in text for phrase in press_words.PHRASES):
        return True
    if any(piece in text for piece in _BANG):
        return True
    tokens = set(text.split())
    return any(word in tokens for word in press_words.WORDS)


def _danger(text: str) -> bool:
    hay = (text or "").lower()
    if any(piece in hay for piece in _BANG):
        return True
    if any(word in hay.split() for word in _DANGER):
        return True
    return any(f"/{word}" in hay for word in _DANGER)


def is_risky(actions, observation) -> bool:
    url = getattr(observation, "url", "")
    for action in actions:
        params = action.params or {}
        if action.type in ("type", "fill_secret") and params.get("submit"):
            if action.type == "type" and only_searches(_el(observation, params.get("id")), url):
                continue  # Enter in a search box runs a search: reading, not a commit
            return True
        if action.type == "composite":
            if _composite_risky(action, observation):
                return True
            continue
        if action.type == "click_xy":
            return True  # a raw point that grounding could not snap: target unknown
        if action.type == "key" and ("\n" in str(params.get("key")) or "\r" in str(params.get("key")) or press_words.ENTER.search(str(params.get("key") or "").strip().lower())):
            return True
        if action.type == "goto" and press_words.leads(str(params.get("url") or "").partition("//")[2].partition("/")[2]):
            return True  # a typed address can delete just as a link can
        if action.type in ("approval_needed", "upload"):
            return True  # the policy asked for a person; or a file leaves the computer, often the moment it is chosen
        if action.type in ("select", "type") and _el(observation, params.get("id")).get("sends") and press_words.posts(_el(observation, params.get("id"))):
            return True  # choosing sends the form
        if action.type != "click_element":
            continue
        el = _el(observation, params.get("id"))
        if not el or el.get("requires_approval") or el.get("hover_only"):
            return True  # fail closed: no such target, a site-flagged one, or one listed only to be pointed at
        found = bool(el.get("submit")) and only_searches(el, url)  # the button of a form that only searches
        if el.get("submit") and not found:
            return True
        if press_words.acts(el):
            return True  # "Post", "Send!", "পাঠান", a "Continue" that a script turns into a submit, a link to /delete
        if el.get("in_form") and not el.get("search") and el.get("tag") not in NATIVE:
            return True  # a custom widget (div, span, li) inside a form that posts may submit it: ask
        blob = _blob(action, el)
        if _words(blob):
            return True
        action_url = "" if el.get("search") or found else el.get("form_action") or ""  # a search's action is a page
        if _danger(f"{el.get('context') or ''} {action_url}"):
            return True
    return False


def _composite_risky(action, observation) -> bool:
    """Check every step of a skill. Unknown, ill-typed or requires_approval skills are risky."""
    from skills import expand, requires_approval
    name = str(action.params.get("name") or "")
    try:
        if requires_approval(name):
            return True
        steps = expand(name, action.params.get("params") or {})
    except (KeyError, ValueError):
        return True
    return is_risky(steps, observation)


def approve(actions, observation, mode: str | None = None) -> bool:
    mode = mode or os.environ.get("HARNESS_APPROVER", "eval")
    if not is_risky(actions, observation):
        return True
    if mode == "interactive":
        print("Approve this action? [y/N]", flush=True)
        return input().strip().lower() in ("y", "yes")
    return False


def commit_words(text: str) -> bool:
    """True when text names a commit (pay, delete, submit, order ...), as the risk rules read it."""
    return _words(str(text or "").lower())
