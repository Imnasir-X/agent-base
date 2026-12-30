"""When is submitting a form only a search? Judged from the page (perception_js facts), never from the model's words.
A search runs without a card, so every condition must hold and anything unsure is not a search. A free search still
sends its query to the site, so leak() refuses a private value the person did not give for it. No Playwright, no model."""
import re
from urllib.parse import unquote, urlparse

import guard
import logger

BANG, DANGER = ("পেমেন্ট", "মুছ", "কিনুন", "অর্ডার"), ("delete", "pay", "payment", "checkout", "buy", "purchase", "order", "refund")
_HARD = re.compile(r"\b(?:send|command|invit|creat|pay|delet|buy|transfer|refund)(?:e|es|ed|er|ing|s|ment|ation)?\b|\bsubmit order\b"
                   "|" + "|".join((*BANG, "পোস্ট", "প্রকাশ", "পাঠা")))
_SOFT = re.compile(r"\b(?:message|comment|reply|repli|post|chat|ask)(?:e?s|ing)?\b")
FINDS = re.compile(r"search|find|খুঁজ|খোঁজ|সার্চ|অনুসন্ধান")
_NAMED = re.compile(r"\b(?:search|find|go|filter|apply)\b|খুঁজ|খোঁজ|সার্চ|অনুসন্ধান|ফিল্টার|প্রয়োগ")
_PATHS = {"checkout", "pay", "payment", "buy", "purchase", "refund", "delete", "remove", *BANG}
_EMAIL, _NUMBER = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), re.compile(r"\d(?:[ ().-]{0,2}\d){8,}")  # 9+ digits


def only_searches(el: dict, url: str) -> bool:
    """True when submitting from el (Enter in this field, or a click on this submit button) can only search."""
    finder = el.get("finder") or {}
    button = bool(el.get("submit") or finder.get("own"))
    if not el or el.get("requires_approval") or el.get("masked") or finder.get("odd") or not (button or el.get("tag") == "input"):
        return False
    context, value = str(el.get("context") or "").lower(), str(el.get("value") or "")
    if el.get("in_form") or el.get("search"):
        if not (el.get("search") or (finder.get("get") and finder.get("bar") and finder.get("fields") == 1)):
            return False
        if finder and finder.get("to") not in {(urlparse(url).hostname or "").lower(), *guard.allow_hosts()}:
            return False
    else:
        heading = f"{context} {el.get('dialog_name') or ''}".strip().lower()
        if button or el.get("role") != "searchbox" or (el.get("in_dialog") and heading and not FINDS.search(heading)):
            return False
    text = str(el.get("text") or "").replace(value, "") if value else str(el.get("text") or "")  # typed text is not a name
    names = [str(part or "").lower() for part in (el.get("label"), text, finder.get("go"), finder.get("field"), context)]
    if _HARD.search(" ".join(names)) or any(_SOFT.search(part) and not FINDS.search(part) for part in names):
        return False
    path = unquote(f"{finder.get('path') or ''}/{el.get('form_action') or ''}".split("?")[0]).lower()
    if any(word in context.split() or f"/{word}" in context for word in DANGER) or _PATHS & set(re.split(r"[/_.;-]", path)):
        return False
    return not button or bool(_NAMED.search(str(finder.get("go") if finder else text).lower()))


def steps(actions) -> list:
    """The actions with every skill opened into its steps (an unknown or ill-typed skill stays as it is)."""
    from skills import expand
    out = []
    for action in actions:
        try:
            name, given = str((action.params or {}).get("name") or ""), (action.params or {}).get("params") or {}
            out += steps(expand(name, given)) if action.type == "composite" else [action]
        except (KeyError, ValueError):
            out.append(action)
    return out


def private(query: str, known: str) -> bool:
    """True when the query holds something that must not leave unless the task, an answer or the page already had it."""
    low, have = str(query).casefold(), str(known).casefold()
    given = [re.sub(r"\D", "", number) for number in _NUMBER.findall(have)]
    return (((len(low) > 200 or "\n" in low or "\r" in low) and low not in have)
            or any(len(s) >= 3 and s.casefold() in low and s.casefold() not in have for s in logger.held())
            or any(mail not in have for mail in _EMAIL.findall(low))
            or any(not any(re.sub(r"\D", "", number) in one for one in given) for number in _NUMBER.findall(low)))


def leak(actions, snapshot, task: str = "", state=None) -> str:
    """The deny reason when a search in this turn would send a private value, else "". """
    url, elements, typed = getattr(snapshot, "url", ""), {el.get("id"): el for el in snapshot.elements or []}, {}
    asked = [r for r in getattr(state, "completed", None) or [] if r.get("type") == "ask_user"]
    known = "\n".join([task, *(str(r["params"].get("answer") or "") for r in asked), str(getattr(snapshot, "text", "") or "")])
    for action in actions:  # an address the model wrote can carry a value out as well as a search box can
        query = unquote(urlparse(str((action.params or {}).get("url") or "")).query).lower() if action.type == "goto" else ""
        if query and (any(len(s) >= 3 and s.lower() in query and s not in known for s in logger.held())
                      or any(mail not in known.lower() for mail in _EMAIL.findall(query))):
            return "private_query: this address would send the site a private value nobody gave for it; use ask_user"
    for action in steps(actions):  # typed: this turn's typing, None for a saved secret
        params = action.params or {}
        eid, el = params.get("id"), elements.get(params.get("id")) or {}
        if action.type in ("type", "fill_secret"):
            typed[eid] = str(params.get("text") or "") if action.type == "type" else None
            sent = params.get("submit") and only_searches(el, url)
        else:
            clicks = action.type == "click_element" and el.get("value") is None and el.get("tag") != "a"
            sent = clicks and (el.get("search") or only_searches(el, url))
        if not sent:
            continue
        form = {i for i, o in elements.items() if i == eid or (el.get("in_form") and o.get("in_form")
                and (o.get("form_action"), o.get("frame")) == (el.get("form_action"), el.get("frame")))}
        values = {i: typed[i] if i in typed else None if elements[i].get("masked") else elements[i].get("value") or "" for i in form}
        if any(text is None or private(text, known) for text in values.values()):
            return "private_query: this search would send the site a private value nobody gave for it; use ask_user"
    return ""
