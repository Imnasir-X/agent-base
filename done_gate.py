"""Before a done is accepted: three checks on the episode's own record. No answer key, so scores stay comparable.

  unacted  the task starts with a step that is always risky (refund, send, reply, delete, pay, post, ...) and no risky
           step was put forward in the whole episode: the done claims something that was never tried.
  batch    the task starts with a change to every / all / each of something: the first done is checked once against the
           full list, because a small model tends to stop after the first item (a policy without a worklist).
  item     with a worklist (worklist.py): an item's done after it was only opened (fewer than two acting steps since
           the item began) is pushed back once for that item.
  unsaved  on the page itself: a form or filter whose fields differ from what the page loaded (defaultValue) and that
           was never saved or applied. A real run typed a new price and said done; another chose "Pending" in a filter,
           never pressed Filter, and made an empty list. Pushed back once per page, for done and for worklist.
Each check pushes back at most once per episode, as a failed done whose reason the model reads in last_failure. A
second done is accepted: the model may be right (nothing matched, or it cannot be done). A person's "no" counts as
a risky step put forward, so a refused task can finish at once.
"""
import re

import once
from page_actions import settle

PREFIX = "done_check:"
# Only a task that starts with a command is checked: "Check whether ... refund", "Let me know if ...", "Summarize all
# ..." ask for information, and a push-back there would steer the model toward a step nobody asked for.
_LEAD = r"^\s*(?:please\s+|now\s+|then\s+)?(?:do\s+an?\s+|issue\s+an?\s+|go\s+and\s+)?"
_ALWAYS_RISKY = re.compile(_LEAD + r"(refund|send|reply|forward|delete|remove|pay|transfer|withdraw|post|publish|share|"
                           r"buy|purchase|submit|schedule|upload)\b"
                           r"(?!\s+(?:me|us|what|which|who|how|or|office|code|deadline|date|status|history|price)\b)", re.I)  # "Send me the list"
_DOING = re.compile(_LEAD + r"(mark|archive|raise|lower|update|change|set|move|label|tag|delete|remove|refund|send|"
                    r"reply|add|apply|approve|close|cancel|ship|publish|forward)\b(?!\s+(?:up|me|us)\b)", re.I)
_EVERY = re.compile(r"\b(every|all|each)\b", re.I)
_QUESTION = re.compile(r"\?\s*$")
ACTING = ("click_element", "click_xy", "type", "select", "key", "composite", "upload")
_NOT_YET = re.compile(r"\bstill\s+loading\b|(?:\bnot|n['\u2019]t)\s+(?:yet\s+|been\s+|fully\s+)*(?:appeared|loaded)\b", re.I)
_LEFT = re.compile(r"\b(I|we)\s+(have\s+not|haven't)\s[^.]{0,80}\byet\b|\b(I|we)\s+(still|also|now|next)\s+(need|have)\s+to\b|\b(I|we)('ll|\s+will)\s+(now|next|then)\b|"
                   r"\bstill\s+need(s)?\s+to\s+(be\s+)?(look|check|find|open|search|read|visit|do|go)", re.I)
LOADING_PUSHES = 2  # then the answer stands: a page that never loads must still be able to end the task

_TO_THE_END = re.compile(r"\bscroll\b[^.]{0,60}\b(?:until|till|to the (?:very )?(?:end|bottom)|all the way|no more)\b|\bkeep scrolling\b", re.I)
_HOW_MANY = re.compile(r"\bhow many\b", re.I)
_MONEY = re.compile(r"[£$€৳₹]\s?\d[\d.,]*|\b(?:BDT|Tk\.?|USD|EUR)\s?\d[\d.,]*", re.I)
_VAGUE = re.compile(r"\bat least (?:one|a)\b|\b(?:one|both|only one) (?:is|are|of)\b|\bnot (?:only|just)\b|\bboth\b", re.I)
_COUNT = re.compile(r"\d|\b(no|none|zero|nobody|nothing|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozen|"
                    r"hundred|single|only|not|cannot|can['\u2019]t|n['\u2019]t)\b", re.I)
MESSAGES = {
    "message": "Your answer is what the page said after your last step. The task asks what it said at an earlier step. In order:",
    "made_up": "No page you have read shows the number in your answer. Never guess a number: open the page that shows it. If no "
               "page says it, say that plainly.",
    "count": "The task asks how many, and your answer gives no number. Open the page that shows it (a list often says only "
             "'in stock'), then answer with the number. If no page says it, say that plainly.",
    "unacted": "Nothing has been changed yet: no step of this task was done. Do the step the task asks for now. "
               "If it cannot be done, finish with an answer that says so; never say it was done.",
    "item": "You only opened this item: nothing was changed for it yet. Do the task for it now (press its button, "
            "fill its field, then save), then finish with done. If it truly was already done, say done again.",
    "unsaved": "You changed {fields} but did not press {button}, so nothing was saved or applied. Press {button} now, "
               "then go on. If you meant to leave it (the person asked for a draft, or said no), say it again.",
    "loading": "Your answer says it has not loaded yet. The page has had more time now: look again and answer from "
               "what it shows. Use wait if it is still loading; say it never loaded only if it still has not.",
    "unfinished": "Your answer says there is still something to do. Do it now; what you found so far is not lost: put it in "
                  "note. Finish with done only when the whole answer is there, or say plainly what cannot be found.",
    "scroll": "The task says to scroll until the end, and the page may load more. Use scroll with direction end, then answer.",
    "batch": "The task says every/all/each. Go back to the full list (clear any search or filter that hides items) and "
             "check that no matching item is left. Items you already changed are done: do not change them again. "
             "Then finish.",
}


def _unworked(state) -> str | None:
    """The current worklist item, when its done comes after it was only opened (fewer than two acting steps since
    the item began) and it was not pushed back yet. A real run opened order #1017 and said "marked as overdue"."""
    import worklist
    left = worklist.todo(state)
    if not left or _pushed(state, f"item {left[0]['item']}:"):
        return None
    since = 0
    for rec in reversed(state.completed or []):
        if rec.get("type") in ("done", "worklist"):
            break
        since += rec.get("type") in ACTING
    return left[0]["item"] if since < 2 else None


def _pushed(state, name: str) -> bool:
    return any(str(rec.get("reason", "")).startswith(PREFIX + name) for rec in getattr(state, "failures", []) or [])


def push_back(state) -> str | None:
    """The reason to refuse this done once, or None to accept it."""
    task = str(getattr(state, "task", "") or "")
    if not task or _QUESTION.search(task):
        return None
    if _ALWAYS_RISKY.search(task) and not getattr(state, "risky_turns", 0) and not getattr(state, "mandate", None) \
            and not _pushed(state, "unacted"):
        return f"{PREFIX}unacted {MESSAGES['unacted']}"
    item = _unworked(state)
    if item:
        return f"{PREFIX}item {item}: {MESSAGES['item']}"
    if _EVERY.search(task) and _DOING.search(task) and getattr(state, "worklist", None) is None and not _pushed(state, "batch"):
        return f"{PREFIX}batch {MESSAGES['batch']}"
    return None


def _pushed(state, name: str) -> int:
    return sum(str(rec.get("reason", "")).startswith(PREFIX + name) for rec in getattr(state, "failures", []) or [])


def not_at_the_end(state) -> str | None:
    """The reason to refuse, once, a done of a task that says "scroll until no more load", before the end was reached."""
    if not _TO_THE_END.search(str(getattr(state, "task", "") or "")) or _pushed(state, "scroll"):
        return None
    seen = [*(getattr(state, "completed", None) or []), *(getattr(state, "failures", None) or [])]
    ended = any(rec.get("type") == "scroll" and str(rec.get("reason", "")).startswith(("at_the_bottom", "still_loading")) for rec in seen)
    return None if ended else f"{PREFIX}scroll {MESSAGES['scroll']}"


# The links on this page that carry one of the names the task puts in quotes: [[name, element id]]. A list cuts long names short.
NAMED_JS = r"""names => names.map(name => { const want = name.toLowerCase();
  const hit = [...Document.prototype.querySelectorAll.call(document, 'a[href]')].find(a => { const t = (a.innerText || '').trim().toLowerCase(), cut = t.replace(/\s*(\.\.\.|\u2026)$/, '');
    return t === want || (a.title || '').trim().toLowerCase() === want || (cut !== t && cut.length > 5 && want.startsWith(cut)); });
  return hit ? [name, hit.getAttribute('data-agent-id')] : null; }).filter(Boolean)"""
_NAMES = re.compile(r"(?<!\w)'([^']{3,80})'(?!\w)|\"([^\"]{3,80})\"|\u201c([^\u201d]{3,80})\u201d")


def _opened(name: str, trail) -> bool:
    for step in trail:
        pressed = re.match(r"pressed (['\"])(.*)\1", step)
        text = re.sub(r"\s*(\.\.\.|\u2026)$", "", pressed[2].lower()) if pressed else ""
        if len(text) > 2 and (name.lower().startswith(text) or text.startswith(name.lower())):
            return True
    return False


def _shown(count: str, task: str, text: str) -> bool:
    """The count stands beside what is counted ("20 available", "copies: 20"), on the page or in a note."""
    noun = re.search(r"\bhow many\s+(\w+)", task, re.I)
    beside = rf"(?:{re.escape(noun[1][:5]) if noun else 'items'}\w*|available|in stock|left|remaining|total)"
    return bool(re.search(rf"\b{count}\b[^\d\n]{{0,20}}\b{beside}|\b{beside}[^\d\n]{{0,20}}\b{count}\b", text, re.I))


def uncounted(state, answer, page=None) -> str | None:
    """The reason to refuse an answer to "how many" that has no number in it (a price is not a count), or a number no page
    showed while the things the task names were never opened: a small model made up "1 copy" from "In stock". Twice at most."""
    task, answer, pushed = str(getattr(state, "task", "") or ""), str(answer or ""), _pushed(state, "count")
    if not answer or not _HOW_MANY.search(task) or pushed >= 2:
        return None
    bare = _VAGUE.sub(" ", _MONEY.sub(" ", _NAMES.sub(" ", answer)))
    names = [name for found in _NAMES.findall(task) for name in found if name and not _opened(name, getattr(state, "trail", None) or [])]
    links = page.evaluate(NAMED_JS, names) if names and page is not None else []
    text = " ".join([page.evaluate("() => document.body.innerText") if links else "", *(n["note"] for n in getattr(state, "notes", None) or [])])
    made_up = (links or (pushed and names)) and not all(_shown(n, task, text) for n in re.findall(r"(?<![\d.])\d+(?![\d.]*\d)", bare))
    if made_up or (not pushed and not _COUNT.search(bare)):
        where = ", then ".join(f"{name!r} (id {number})" for name, number in links) or " and ".join(map(repr, names if pushed else []))
        return f"{PREFIX}count {MESSAGES['made_up' if _COUNT.search(bare) else 'count']}" + (f" Not opened yet: {where}. Open each, and note its number before you leave it." if where else "")
    return None


_THEN = re.compile(r"\b(?:message|says?|said|shows?|text|notice|error)\b.*\b(?:then|after that|afterwards)\b", re.I | re.S)


def later_message(state, answer) -> str | None:
    """The reason to refuse, once, an answer that repeats what the page said after the last step, when the task asks what it
    said at an earlier one ("log in, tell me the message it shows, then log out")."""
    said = [note["note"] for note in getattr(state, "notes", None) or [] if ", the page said: " in note["note"]]
    words = lambda text: " ".join(re.findall(r"\w+", text.lower()))  # noqa: E731
    texts = [words(note.split(", the page said: ", 1)[1]) for note in said]
    given = words(str(answer or ""))
    if len(set(texts)) < 2 or not _THEN.search(str(getattr(state, "task", "") or "")) or _pushed(state, "message"):
        return None
    if texts[-1] not in given or any(text in given for text in texts[:-1] if text != texts[-1]):
        return None
    return f"{PREFIX}message {MESSAGES['message']} {said[-2]!r}; {said[-1]!r}."


def unfinished(state, answer) -> str | None:
    """The reason to refuse, once, a done whose own answer says that work is left ("I still need to look up ...")."""
    if not _LEFT.search(str(answer or "")) or _pushed(state, "unfinished"):
        return None
    return f"{PREFIX}unfinished {MESSAGES['unfinished']}"


def loading(page, state, answer) -> str | None:
    """The reason to refuse a done whose own answer says the page had not loaded; None otherwise. A spinner on the page
    is no reason by itself: some never go away."""
    if not _NOT_YET.search(str(answer or "")):
        return None
    if _pushed(state, "loading") >= LOADING_PUSHES:
        return None
    if page is not None:
        settle(page)
    return f"{PREFIX}loading {MESSAGES['loading']}"


# Fields that differ from what the page loaded, in forms that have a button to save or apply them.
UNSAVED_JS = r"""() => {
  const out = [];
  for (const form of document.querySelectorAll('form')) {
    const button = form.querySelector('button:not([type="button"]):not([type="reset"]), input[type="submit"]');
    if (!button || !(button.offsetWidth || button.offsetHeight)) continue;
    if (/^\W*(saved|sent|applied|done|updated|added|submitted)\W*$/i.test(button.innerText || button.value || '')) continue;  // saved by script
    const changed = [];
    for (const el of form.querySelectorAll('input, textarea, select')) {
      if (el.disabled || ['hidden', 'submit', 'button', 'reset'].includes(el.type)) continue;
      const moved = el.tagName === 'SELECT' ? [...el.options].some(o => o.selected !== o.defaultSelected)
        : el.type === 'file' ? el.files.length > 0 : ['checkbox', 'radio'].includes(el.type) ? el.checked !== el.defaultChecked : el.value !== el.defaultValue;
      const label = (el.labels && el.labels[0] && el.labels[0].innerText) || el.getAttribute('aria-label') || el.name || 'a field';
      if (moved) changed.push(label.trim().slice(0, 40));
    }
    if (changed.length) out.push({fields: changed, button: (button.innerText || button.value || 'Save').trim().slice(0, 30)});
  }
  return out;
}"""


def forms_of(page) -> list[dict]:
    """[{"fields": [labels], "button": text}] for each form with changes never saved or applied."""
    try:
        return page.evaluate(UNSAVED_JS) or []
    except Exception:
        return []


def unsaved(page, state) -> str | None:
    """The reason to refuse a done or worklist once on this page, while a form on it has changes never saved or
    applied; None when there are none, when it was pushed back here already, or when a person just said no."""
    last = getattr(state, "last_failure", None) or {}
    if str(last.get("reason", "")).startswith(("not_approved", "out_of_scope")):
        return None
    fills = [rec for rec in getattr(state, "completed", None) or [] if rec.get("type") in ("type", "select", "upload")]
    if fills and (fills[-1].get("params") or {}).get("submit"):
        return None  # the last thing typed was sent with Enter: a search by script keeps its text in the field
    forms = [form for form in forms_of(page) if not once.sent(state, page.url, form["button"])] if page is not None else []
    where = page.url.split("#")[0] if forms else ""
    if not forms or _pushed(state, f"unsaved {where} "):
        return None
    fields = ", ".join(f"'{name}'" for name in forms[0]["fields"][:3])
    return f"{PREFIX}unsaved {where} " + MESSAGES["unsaved"].format(fields=fields, button=repr(forms[0]["button"]))
