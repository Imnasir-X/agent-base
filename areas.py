"""Areas: the owner's plain-words rules and a trust dial for each part of the work (support, sales, finance ...).

DATA/areas.json is written only by the owner, through the app (PUT /areas). The agent never writes it.
  {"areas": [{"name": "Support", "sites": ["shop.example.com", "127.0.0.1/shop"], "words": ["refund", "ticket"],
              "dial": "ask", "rules": "Draft replies for my review. I issue refunds myself."}]}

Rules are words the model reads every turn (state.rules): guidance, not a lock.
The dial is the lock. The server's approver checks it on page truth, for a commit the task asked for:
  draft  Draft only: fill things in, never commit. Every commit is refused and nobody is asked.
  ask    Ask every time (the default, and the answer when no area matches): every commit asks.
  edits  Changes alone: a change inside the site (save, mark as shipped, update) runs; a send asks.
  alone  Works alone: changes and sends run.
The floor, whatever the dial: money (pay, buy, refund, transfer, place order) and deletes always ask, and so does
a commit whose kind can't be read (a raw point, a skill, a bare Enter, a site-flagged or unknown target).
Out-of-scope commits are refused before this (safety.py), a watch still only reads, and the social specialist's
advice still comes first.
Which area: the one whose site the page is on (the host or a subdomain of it, and the path prefix if one is given;
the port is ignored). Two areas on one site: the task's words choose. Still two: the more careful dial.
"""
import json
import os
import re
from urllib.parse import urlparse

import scope
from approver import is_risky

LEVELS = ("draft", "ask", "edits", "alone")  # most careful first
LABELS = {"draft": "Draft only", "ask": "Ask every time", "edits": "Changes alone", "alone": "Works alone"}
TOLD = {  # what the model is told, so it does not keep pressing a button that will not run
    "draft": "Draft only: fill things in but never press send, save, post or pay; finish with done and say what is left "
             "for the person to send.",
    "ask": "Every send, save, payment or delete asks the person first.",
    "edits": "Changes inside the site run on their own; sends, payments and deletes ask the person first.",
    "alone": "Changes and sends the task asked for run on their own; payments and deletes ask the person first.",
}
SAYS = {  # what the app shows the owner under the dial
    "draft": "It fills things in and leaves them for you. Nothing is sent, saved or paid.",
    "ask": "Every send, save, payment or delete waits for your OK.",
    "edits": "Changes inside these sites run on their own. Sends, payments and deletes wait for your OK.",
    "alone": "Changes and sends the task asked for run on their own. Payments and deletes still wait for your OK.",
}
SEND = {"send", "reply", "respond", "forward", "comment", "post", "publish", "share", "schedule", "invite", "submit"}
SEND_BANGLA = ("পাঠা", "উত্তর", "জবাব", "পোস্ট", "প্রকাশ", "শেয়ার", "মন্তব্য")
RANK = ("edit", "send", "delete", "money", "unclear")  # a turn is as careful as its most careful action
MAX_AREAS, MAX_SITES, MAX_RULES = 12, 10, 1500
SITE = re.compile(r"^[a-z0-9.-]+(:\d+)?(/[\w./-]*)?$")


def _clean(area) -> dict:
    """One area from the file or the app, or ValueError with a message the app can show."""
    if not isinstance(area, dict):
        raise ValueError("Each area must be an object.")
    name = str(area.get("name") or "").strip()
    if not name or len(name) > 40:
        raise ValueError("Give each area a name of up to 40 characters.")
    sites = [str(s).strip().lower().removeprefix("https://").removeprefix("http://").rstrip("/")
             for s in area.get("sites") or [] if str(s).strip()]
    bad = [s for s in sites if not SITE.match(s)]
    if bad or len(sites) > MAX_SITES:
        raise ValueError(f"{name}: sites are like shop.example.com or 127.0.0.1/shop, at most {MAX_SITES}"
                         + (f" ('{bad[0]}' is not one)." if bad else "."))
    dial = str(area.get("dial") or "ask")
    if dial not in LEVELS:
        raise ValueError(f"{name}: the dial is one of {', '.join(LEVELS)}.")
    rules = str(area.get("rules") or "").strip()
    if len(rules) > MAX_RULES:
        raise ValueError(f"{name}: keep the rules under {MAX_RULES} characters.")
    words = sorted({w.strip().lower() for w in area.get("words") or [] if str(w).strip()})[:20]
    return {"name": name, "sites": sites, "words": words, "dial": dial, "rules": rules}


def check(areas) -> list[dict]:
    if not isinstance(areas, list) or len(areas) > MAX_AREAS:
        raise ValueError(f"Send a list of at most {MAX_AREAS} areas.")
    clean = [_clean(area) for area in areas]
    names = [a["name"].lower() for a in clean]
    if len(set(names)) != len(names):
        raise ValueError("Two areas have the same name.")
    return clean


def load(path) -> list[dict]:
    """The owner's areas. A missing or broken file gives none, so every commit asks (fail closed)."""
    try:
        return check(json.loads(open(path, encoding="utf-8").read()).get("areas") or [])
    except (OSError, ValueError, AttributeError):
        return []


def save(path, areas) -> list[dict]:
    clean = check(areas)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump({"areas": clean}, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return clean


def _on(site: str, url: str) -> bool:
    parsed = urlparse(url or "")
    host, path = (parsed.hostname or "").lower(), parsed.path or "/"
    want_host, _, want_path = site.partition("/")
    want_host = want_host.split(":")[0]
    if not host or not (host == want_host or host.endswith("." + want_host)):
        return False
    return not want_path or path == "/" + want_path or path.startswith("/" + want_path.rstrip("/") + "/")


def _said(area: dict, task: str) -> bool:
    have = scope.words(task)
    return any(scope.words(word) <= have for word in area["words"])


def here(areas: list[dict], url: str, task: str = "") -> list[dict]:
    """The areas this page belongs to; the task's words break a tie between areas on one site."""
    on = [a for a in areas if any(_on(site, url) for site in a["sites"])]
    said = [a for a in on if _said(a, task)]
    return said if len(on) > 1 and said else on


def dial(areas: list[dict], url: str, task: str = "") -> tuple[str, str]:
    """(level, area name) for a commit on this page: no area means ask; two means the more careful."""
    on = here(areas, url, task)
    if not on:
        return "ask", ""
    pick = min(on, key=lambda a: LEVELS.index(a["dial"]))
    return pick["dial"], pick["name"]


def named(areas: list[dict], task: str, url: str = "") -> list[dict]:
    """The areas a task belongs to: the start page's, then those whose words the task uses (at most three)."""
    out = []
    for area in here(areas, url, task) + [a for a in areas if _said(a, task)]:
        if area not in out:
            out.append(area)
    return out[:3]


def brief(picked: list[dict]) -> list[dict]:
    """What the model reads every turn (state.rules): each area's rules and what its dial lets run."""
    return [{"area": a["name"], "dial": TOLD[a["dial"]], "rules": a["rules"]} for a in picked]


def _one(action, els: dict) -> str:
    params, kind = action.params or {}, action.type
    if kind == "click_element" or (kind == "type" and params.get("submit")):
        el = els.get(params.get("id"))
        if not el or el.get("requires_approval"):
            return "unclear"
        label = str(el.get("text") or "") if kind == "click_element" else ""
        around = f"{el.get('context') or ''} {el.get('form_action') or ''}"
        for text in (label, around):
            weight = scope.weight(text)
            if weight:
                return "money" if weight == "money" else "delete"
        if kind == "type":
            return "send"  # Enter in a form: it may send what was typed
        blob = f"{label} {around}"
        sends = scope.words(blob) & SEND or any(stem in blob for stem in SEND_BANGLA)
        return "send" if sends else "edit"
    return "unclear"  # a raw point, a bare key, a skill, a request for a person


def kind(actions, snapshot) -> str:
    """edit | send | delete | money | unclear: what the risky actions of one turn would do."""
    els = {el.get("id"): el for el in getattr(snapshot, "elements", None) or []}
    kinds = [_one(a, els) for a in actions if is_risky([a], snapshot)]
    return max(kinds, key=RANK.index) if kinds else "edit"


def decide(level: str, what: str) -> bool | None:
    """True: run without asking. None: ask the person. False: refuse, nobody asked (Draft only)."""
    if level == "draft":
        return False
    if what in ("money", "delete", "unclear") or level == "ask":
        return None
    return True if what == "edit" or level == "alone" else None
