"""Worklist: a task that changes every / all / each of something is done one item at a time.

A small model, told "archive every newsletter", archives one and says done. Here the harness keeps the list:
  1 list   the subgoal asks the policy to find every matching item (search, filters, every page; nothing changed yet)
           and return {"type": "worklist", "params": {"items": [names as shown]}} ([] when none match)
  2 items  the subgoal names one item at a time; the policy's done closes that item, not the task
  3 end    the done that closes the last item completes the task (or the done after an empty list)
A list made on a page with a next page is that page's share: its items are kept as drafts, the harness opens the next
page (more_pages, from verifier.py), and the policy lists that page's items too, until a page has no next page. A real
run saw "page 1 of 5", found nothing on it, and returned an empty list.
The list is state like any other: the reducer builds it from the worklist action's outcome and marks an item done
from a done's outcome (reducer.apply_results), so replay rebuilds it. A policy that never returns a worklist keeps
the old path: its done is checked once by done_gate.py.
"""
import re

import config
from actions import ActionResult, register_action

MAX_ITEMS = 50
MAX_PAGES = 10
MORE = "more_pages"  # a worklist result: this page's share, the next page is open
SHAPE = 'Return {"type": "worklist", "params": {"items": [each item\'s name exactly as shown]}}.'
_AMOUNT = re.compile(r"^\s*[^\w\s]?\s*\d[\d.,]*\s*[^\w\s]?\s*$")  # 9.35, $9.35, 10%
_LEAD = r"^\s*(?:please\s+|now\s+|then\s+)?"
_DOING = re.compile(_LEAD + r"(mark|archive|raise|lower|update|change|set|move|label|tag|delete|remove|refund|"
                    r"add|apply|approve|close|cancel|ship|publish|forward)\b(?!\s+(?:up|me|us)\b)", re.I)  # "add up all ..." asks a question
_EVERY = re.compile(r"\b(every|all|each)\b", re.I)
_DICTATED = re.compile(r"'[^']*'|\"[^\"]*\"|\u2018[^\u2019]*\u2019|\u201c[^\u201d]*\u201d|(?::|\bwith\b|\bsaying\b)\s.*$", re.S)
POLICIES = ("gemini", *config.CHAT_MODELS)  # adapters whose prompt offers the worklist action (policy_prompt.py)


def is_batch(task: str) -> bool:
    """A command to change every / all / each of something; quoted and dictated text does not count."""
    bare = _DICTATED.sub(" ", task or "")
    return bool(_DOING.search(bare) and _EVERY.search(bare) and not bare.rstrip().endswith("?"))


def enabled(task: str) -> bool:
    return config.MODEL in POLICIES and is_batch(task)


def items_of(params: dict) -> list[str] | None:
    raw = (params or {}).get("items")
    if not isinstance(raw, list) or len(raw) > MAX_ITEMS:
        return None
    seen = []
    if any(isinstance(item, (int, float)) for item in raw):
        return None  # element ids, not names: they mean nothing on the next page
    for item in raw:
        name = " ".join(str(item).split())[:200]
        if name and name not in seen:
            seen.append(name)
    return seen


def _run(page, params) -> ActionResult:
    if items_of(params) is not None:
        return ActionResult(True, "")
    if len(raw := (params or {}).get("items") or []) > MAX_ITEMS and not any(isinstance(item, (int, float)) for item in raw):
        return ActionResult(False, f"worklist_too_long: at most {MAX_ITEMS} items fit in one task. Give the first {MAX_ITEMS}; the last done says how many are left.")
    return ActionResult(False, "worklist_needs_items: give each item's name as shown on the page, not an element id")


register_action("worklist", _run)


# The next-page control of a list: rel=next, or a link or button outside any form that says Next / Older / > / ».
# Nobody checks this click, so it must only show a page: a real link to the same site, or a control without an address
# inside a pager. A wizard's or checkout's "Next" button is neither; the policy (and safety.py) decides about those.
PAGER = '[class*="pager" i], [class*="pagina" i], [class*="paging" i], [aria-label*="pagina" i]'
NEXT_JS = r"""() => {
  const shown = el => !!(el.offsetWidth || el.offsetHeight);
  const address = el => el.tagName === 'A' && !/^\s*(#|javascript:|$)/i.test(el.getAttribute('href') || '');
  const opens = el => {
    if (address(el)) return /^https?:$/.test(el.protocol) && el.host === location.host;
    const box = el.closest('PAGER');
    return !!box && box !== document.body && box !== document.documentElement && !el.form
      && el.getAttribute('type') !== 'submit';
  };
  const all = [...document.querySelectorAll('a[href], button, [role="link"], [role="button"]')]
    .filter(el => shown(el) && !el.closest('form') && !el.disabled && el.getAttribute('aria-disabled') !== 'true'
      && opens(el));
  const words = /^\s*(next( page)?|older( posts| entries)?|[›»→]|next\s*[›»→])\s*$/i;
  const hit = all.find(el => (el.getAttribute('rel') || '').split(/\s+/).includes('next'))
    || all.find(el => words.test(el.innerText || el.getAttribute('aria-label') || ''));
  document.querySelectorAll('[data-agent-next]').forEach(el => el.removeAttribute('data-agent-next'));
  if (!hit) return null;
  hit.setAttribute('data-agent-next', '1');
  return address(hit) ? hit.href : '';
}""".replace("PAGER", PAGER)


BODY_JS = "() => document.body.innerText"


def arrived(page, was: str, seen=None) -> bool:
    """After a press on Next: is another page's list here? An app that swaps the list in place takes a moment, and may keep
    its address. was: the text before; seen: the addresses read already, when the control has one."""
    for _ in range(20):
        if (seen is None or page.url not in seen) and page.evaluate(BODY_JS) != was:
            page.wait_for_timeout(200)  # the rest of the rows
            return True
        page.wait_for_timeout(100)
    return False


def collecting(worklist) -> bool:
    """True while the list is still being gathered page by page."""
    return bool(worklist) and all(entry["status"] in ("draft", "page") for entry in worklist)


def more_pages(page, state) -> bool:
    """After a worklist on a page with a next page: open it and return True (the list is not final yet). False on
    the last page, after MAX_PAGES, or when the next page was already listed."""
    if not getattr(state, "batch", False):
        return False
    so_far = state.worklist if collecting(getattr(state, "worklist", None)) else []
    pages = {entry["at"] for entry in so_far} | {page.url}
    try:
        href = page.evaluate(NEXT_JS)
        if href is None or len(pages) >= MAX_PAGES or (href and href in pages):
            return False
        was = page.evaluate(BODY_JS)
        page.locator('[data-agent-next="1"]').first.click(timeout=3000)
        page.wait_for_load_state()
        return arrived(page, was, pages if href else None)
    except Exception:
        return False


def todo(state) -> list[dict]:
    return [entry for entry in (getattr(state, "worklist", None) or []) if entry["status"] == "todo"]


def record(worklist, action: dict, url: str = "", reason: str = ""):
    """The list after one successful action (pure): a worklist adds its items (at the page it was made on) to the
    drafts, and is final unless the reason is MORE (a next page was opened); a done closes the current item."""
    if action.get("type") == "worklist" and (worklist is None or collecting(worklist)):
        kept = [entry for entry in worklist or [] if entry["status"] == "draft"]
        names = {entry["item"] for entry in kept}
        new = kept + [{"item": name, "status": "draft", "at": url} for name in items_of(action.get("params")) or []
                      if name not in names]
        if reason == MORE:
            return new + [{"item": None, "status": "page", "at": url}]  # a page marker: gathering goes on
        return [{**entry, "status": "todo"} for entry in new][:MAX_ITEMS]
    if action.get("type") == "done" and worklist:
        index = _closed(worklist, str((action.get("params") or {}).get("answer") or ""))
        if index is not None:
            return [{**entry, "status": "done"} if i == index else entry for i, entry in enumerate(worklist)]
    if worklist and action.get("type") in ("type", "click_element", "key", "composite"):
        return _edited(worklist, action, url)
    return worklist


def _closed(worklist, answer: str) -> int | None:
    """Which item a done is about: the current one, unless the answer names another open item and not this one. A model
    that saw #1004 first did it first; ticking off #1017 for it would leave #1017 undone and call it finished."""
    left = [i for i, entry in enumerate(worklist) if entry["status"] == "todo"]
    named = [i for i in left if re.search(rf"(?<!\w){re.escape(str(worklist[i]['item']))}(?!\w)", answer, re.I)]
    return named[0] if len(named) == 1 else left[0] if left else None


_PRESSED = re.compile(r"""^pressed (['"])(.*)\1""")
_AWAY = re.compile(r"^\W*(back|cancel|close|next|prev(ious)?|home|inbox|all|list|menu|return|go to|view all|show)\b", re.I)


def moved_on(worklist, trail, names):
    """The list when a click opens another item: the item opened before it, on which a button was pressed since, is done.
    A model that goes straight on without its done would leave every item open, look for more, and end as stuck."""
    def item(name):
        name = " ".join(str(name or "").lower().split())
        return next((i for i, entry in enumerate(worklist) if entry["item"] and len(name) > 2 and (
            name == str(entry["item"]).lower() or (len(name) >= 20 and str(entry["item"]).lower().startswith(name)))), None)
    now = next((i for i in map(item, names or []) if i is not None), None) if worklist and not collecting(worklist) else None
    if now is None:
        return worklist
    acted = False
    for step in reversed(trail):
        name = (_PRESSED.match(step) or [None, None, ""])[2]
        before = item(name)
        if before is not None:
            if not acted or before == now or worklist[before]["status"] != "todo":
                return worklist
            return [{**entry, "status": "done"} if i == before else entry for i, entry in enumerate(worklist)]
        acted = acted or bool(name and not _AWAY.match(name))
    return worklist


def _edited(worklist, action: dict, url: str) -> list[dict]:
    """The current item remembers the numbers typed for it, and which of them were followed by a press (a save)."""
    index = next((i for i, entry in enumerate(worklist) if entry["status"] == "todo"), None)
    params = action.get("params") or {}
    if index is None or (action["type"] == "type" and not _AMOUNT.match(str(params.get("text", "")))):
        return worklist
    entry = dict(worklist[index])
    if action["type"] == "type":
        entry["typed"] = {**entry.get("typed", {}), f"{url}|{params.get('id')}": str(params["text"])}
    if action["type"] != "type" or params.get("submit"):
        entry["pressed"] = dict(entry.get("typed", {}))
    return [entry if i == index else other for i, other in enumerate(worklist)]


def saved_already(action, state) -> str:
    """Why a number may not be changed again, or "": it was typed and saved for this item before. A model that comes
    back to the page reads its own new price as the old one and raises it twice, or types it again and gets lost.
    Another number is refused once only: a page may have turned the first one down."""
    params, left = action.params or {}, todo(state)
    text, url = str(params.get("text", "")), (state.visited or [""])[-1]
    before = left[0].get("pressed", {}).get(f"{url}|{params.get('id')}") if action.type == "type" and left else None
    if before is None or not _AMOUNT.match(text):
        return ""
    if before == text:
        return f"already_saved: {before} is saved for {left[0]['item']!r}. This item is ready: finish with done now."
    if any(str(rec.get("reason", "")).startswith("already_saved") and rec.get("at") == url for rec in state.failures or []):
        return ""
    return (f"already_saved: for {left[0]['item']!r} you set this field to {before} and pressed save. The page shows your own "
            "new value, not the original: changing it again would apply the change twice. This item is ready: finish with done. "
            "Only if the page refused the value, type it again.")


def back(page, state, reason: str) -> None:
    """After a done closed one item, or once the list is whole: open the page the next item was listed on."""
    last = (getattr(state, "completed", None) or [{}])[-1]
    whole = last.get("type") == "worklist" and last.get("reason") != MORE
    left = todo(state) if reason == "next_item" or whole else []
    if left and left[0].get("at") and page.url != left[0]["at"]:
        page.goto(left[0]["at"])


def subgoal(state) -> str | None:
    """The subgoal while a worklist runs the task, or None when it does not."""
    if not getattr(state, "batch", False):
        return None
    worklist = getattr(state, "worklist", None)
    if collecting(worklist):
        found = [entry["item"] for entry in worklist if entry["status"] == "draft"]
        return (f"This list has more pages and the next one is open now. Found on earlier pages: {found or 'none'}. "
                "Look at this page and return worklist with the matching items on it ([] when none); they are added "
                f"to the list. Change nothing yet. {SHAPE}")
    if worklist is None:
        return ("First make the worklist: find every item this task applies to (use search and filters and look at "
                f"every page; change nothing yet), then {SHAPE[0].lower()}{SHAPE[1:]} Use [] when none match.")
    left = todo(state)
    if not worklist:
        return "No item matches. Finish with done and say so."
    if not left:
        return "done"
    done = [entry["item"] for entry in worklist if entry["status"] == "done"]
    number = len(done) + 1
    return (f"Item {number} of {len(worklist)}: {left[0]['item']}. Do the task for this item only, then finish with "
            f"done. Already done (do not change them again): {done or 'none'}.")


def summary(items: list[str], answer: str) -> str:
    """The result to show for the whole task: every item, not only the policy's note on the last one."""
    if not items:
        return answer
    return f"Done for all {len(items)}: {', '.join(items)}." if len(items) > 1 else answer
