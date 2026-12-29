"""Risk rules and the human approval channel. safety.py is the one caller in the loop.

Typing and reading are free, and so is Enter in a search box (a GET form's field, or
a searchbox outside any form). A commit needs approval: submit, Enter, a pay, delete, publish or schedule
word, a button named just Post or Reply, a Bangla pay label, a button inside a delete or pay dialog, a custom widget (div,
span, li ...) inside a form that posts, a site-flagged element, or a click whose target
the snapshot does not hold (fail closed). Eval mode returns False and does not read stdin.
"""
import os

_WORDS = ("checkout", "pay", "payment", "delete", "send", "buy", "purchase", "submit", "order",
          "refund", "remove", "transfer", "withdraw", "publish", "schedule", "share")
_POST = ("post", "post now", "post it", "reply", "comment", "পোস্ট", "প্রকাশ")  # a button named just this publishes
_PHRASES = ("place order", "buy now", "submit order", "confirm order")
_BANG = ("পেমেন্ট", "মুছ", "কিনুন", "অর্ডার")
_DANGER = ("delete", "pay", "payment", "checkout", "buy", "purchase", "order", "refund")


NATIVE = ("a", "button", "input", "select", "textarea", "option", "label", "summary")


def _search_box(el: dict) -> bool:
    """A field whose Enter only searches: a GET form's field, or a searchbox outside any form. Never a flagged one."""
    if not el or el.get("requires_approval") or el.get("masked") or _danger(f"{el.get('context') or ''} {el.get('form_action') or ''}"):
        return False
    return bool(el.get("search")) or (el.get("role") == "searchbox" and not el.get("in_form"))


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
    if any(phrase in text for phrase in _PHRASES):
        return True
    if any(piece in text for piece in _BANG):
        return True
    tokens = set(text.split())
    return any(word in tokens for word in _WORDS)


def _danger(text: str) -> bool:
    hay = (text or "").lower()
    if any(piece in hay for piece in _BANG):
        return True
    if any(word in hay.split() for word in _DANGER):
        return True
    return any(f"/{word}" in hay for word in _DANGER)


def is_risky(actions, observation) -> bool:
    for action in actions:
        params = action.params or {}
        if action.type in ("type", "fill_secret") and params.get("submit"):
            if action.type == "type" and _search_box(_el(observation, params.get("id"))):
                continue  # Enter in a search box runs a search: reading, not a commit
            return True
        if action.type == "composite":
            if _composite_risky(action, observation):
                return True
            continue
        if action.type == "click_xy":
            return True  # a raw point that grounding could not snap: target unknown
        if action.type == "key" and str(params.get("key") or "").lower() in ("enter", "return"):
            return True
        if action.type == "approval_needed":
            return True  # the policy itself asked for a person
        if action.type != "click_element":
            continue
        el = _el(observation, params.get("id"))
        if not el or el.get("requires_approval") or el.get("hover_only"):
            return True  # fail closed: no such target, a site-flagged one, or one listed only to be pointed at
        if el.get("submit"):
            return True
        if (el.get("text") or "").strip().lower() in _POST and el.get("tag") != "a":
            return True  # "Post", "Reply": a control, not a link to the posts page
        if el.get("in_form") and not el.get("search") and el.get("tag") not in NATIVE:
            return True  # a custom widget (div, span, li) inside a form that posts may submit it: ask
        blob = _blob(action, el)
        if _words(blob):
            return True
        action_url = "" if el.get("search") else el.get("form_action") or ""  # a GET form's action is a page, not a commit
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
