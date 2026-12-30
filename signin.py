"""Signing in with a login the person saved for this very site: the one press on a form that needs no card, because the yes
was given when the login was saved (server/login_card.py says so on the card).

own(actions, snapshot, state)  True only for the sign-in button of a form on a host the vault has a login for, when every
filled field of that form came from the vault, the form posts to the same host, and it was pressed at most once before
in this task (a page for the user name, then one for the password). Anything else is asked as before: a sign-up, a new
password, a code, a payment, "Allow access", a name the model typed itself, a second try after a wrong password.
"""
import re
from urllib.parse import urlparse

import search_rule
import vault

OWN = "own_login"  # the approver's answer: go ahead, but nobody was asked just now (page_dialogs gives no OK for it)
_BUTTON = re.compile(r"^\W*(log ?-?in|sign ?-?in|login|signin|continue|next|লগ ?ইন( করুন)?|সাইন ?ইন( করুন)?|প্রবেশ( করুন)?|পরবর্তী)\W*$", re.I)
_FILLS = ("fill_secret", "type", "select", "wait", "scroll")


def _host(url) -> str:
    return (urlparse(str(url or "")).hostname or "").lower()


def _filled(state, steps, host: str) -> set[str]:
    """The ids of the fields the vault filled on this page: since the last press, or by this very skill."""
    saved, out = set(vault.names_for(host)), set()
    for rec in reversed(getattr(state, "completed", None) or []):
        if rec.get("type") not in _FILLS:
            break
        if rec.get("type") == "fill_secret" and rec["params"].get("secret_name") in saved:
            out.add(str(rec["params"].get("id")))
    for step in steps:
        if step.type == "fill_secret" and (step.params or {}).get("secret_name") in saved:
            out.add(str(step.params.get("id")))
    return out


def own(actions, snapshot, state) -> bool:
    steps, host = search_rule.steps(actions), _host(snapshot.url)
    if not steps or not vault.has_login(host) or any(s.type not in ("fill_secret", "click_element") for s in steps):
        return False
    presses = [s for s in steps if s.type == "click_element"]
    if len(presses) != 1 or steps[-1] is not presses[0] or any((s.params or {}).get("submit") for s in steps):
        return False
    button = next((el for el in snapshot.elements if str(el.get("id")) == str(presses[0].params.get("id"))), None)
    if not button or not button.get("in_form") or button.get("requires_approval") or button.get("frame") or not _BUTTON.match(button.get("text") or ""):
        return False
    finder = button.get("finder") or {}
    if finder.get("get") or str(finder.get("to") or "").lower() != host:
        return False  # a password in an address, or a form that sends it elsewhere
    here = urlparse(snapshot.url).path
    before = [urlparse(c["page"]).path for c in getattr(state, "commits", None) or [] if _host(c["page"]) == host and _BUTTON.match(c["press"])]
    if len(before) > 1 or here in before:
        return False
    form = [el for el in snapshot.elements if el.get("form_no") == button.get("form_no") and not el.get("frame") and el is not button]
    filled = _filled(state, steps, host)
    passwords = [el for el in form if "empty" in el]
    open_text = [el for el in form if str(el["id"]) not in filled and (el.get("value") or (el.get("masked") and not el.get("empty", False)))]
    return bool(filled & {str(el["id"]) for el in form}) and len(passwords) <= 1 and not open_text \
        and all(str(el["id"]) in filled for el in passwords)
