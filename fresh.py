"""Is the control still what was judged? Two looks at the page, one for each way it can move on.

sign(actions, snapshot)  what an approval card covers: the target's words and form, and every field value of that form,
                         frames of other sites included. A later yes counts only when this is the same (human.py): a
                         button that vanished would otherwise hand its number, and the yes, to the next one.
stale(page, action, ..)  just before a step that nobody was asked about: the model took seconds to answer, and the page
                         may have turned "Next" into "Pay" or put another row in the same place meanwhile.
"""
import hashlib
import re
from types import SimpleNamespace

from actions import ActionResult, locate
from approver import is_risky

LIVE_JS = r"""el => {
  const read = (n, name) => Element.prototype.getAttribute.call(n, name);
  const form = (el.tagName !== 'FORM' && el.form) || el.closest('form');
  const typ = String(el.type || '').toLowerCase();
  const sends = (el.tagName === 'BUTTON' && typ === 'submit') || (el.tagName === 'INPUT' && ['submit', 'image'].includes(typ));
  const by = form && !sends ? form.querySelector('button:not([type="button"]):not([type="reset"]), input[type="submit"]') : el;
  const over = name => by && by.hasAttribute(name) ? read(by, name) : null;
  return {text: String(el.innerText || (sends ? el.value : '') || read(el, 'aria-label') || '').trim().slice(0, 140),
    sends, post: !!form && (over('formmethod') ?? read(form, 'method') ?? '').toLowerCase() === 'post',
    action: form ? over('formaction') || read(form, 'action') || '' : ''};
}"""
MOVED = "page_changed: the page changed while you were deciding: this element is now {now!r}. Nothing was pressed. Look again."


def _words(text) -> set[str]:
    return set(re.findall(r"[^\W_]+", str(text or "").lower()))


_TICKS = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]\.?m\.?)?|\b\d+\s*(?:s|m|h|d|sec|min|second|minute|hour|day)s?\b(?:\s+(?:ago|left))?|\bjust now\b", re.I)


def calm(text) -> str:
    """The page's words without its clocks: "12:04:31", "3 min ago". A page that ticks could never be approved else."""
    return hashlib.sha256(" ".join(_TICKS.sub(" ", str(text or "")).split()).encode()).hexdigest()


def same_page(held: dict, actions, snapshot) -> bool:
    """Is this still the page the person said yes to?"""
    if "covers" in held and sign(actions, snapshot) != held["covers"]:
        return False
    return snapshot.dom_hash == held["dom_hash"] or (snapshot.url == held.get("url") and calm(snapshot.text) == held.get("calm"))


def sign(actions, snapshot) -> list:
    """Plain lists, so the log keeps it and an episode rebuilt from its log compares the same."""
    by_id, out = {el.get("id"): el for el in snapshot.elements or []}, []
    for action in actions:
        el = by_id.get((action.params or {}).get("id"))
        if el is None:
            continue
        form = [o for o in snapshot.elements if el.get("form_no") and (o.get("form_no"), o.get("frame")) == (el["form_no"], el.get("frame"))]
        fields = [[o.get("label") or "", "" if o.get("masked") else str(o.get("value") or o.get("chosen") or o.get("checked") or "")[:2000]]
                  for o in form if o.get("value") is not None or "chosen" in o or "checked" in o]
        out.append([el.get("tag"), el.get("text"), bool(el.get("blocked")), bool(el.get("in_dialog")), el.get("form_action") or "", str((el.get("finder") or {}).get("to") or ""), fields])
    return out


def stale(page, action, snapshot) -> str:
    """Why this unasked step must not run after all, or ""."""
    params = action.params or {}
    submits = action.type == "type" and params.get("submit")
    el = next((el for el in snapshot.elements or [] if el.get("id") == params.get("id")), None)
    if el is None or not (submits or action.type == "click_element"):
        return ""
    try:
        now = locate(page, params["id"]).evaluate(LIVE_JS, timeout=1000)
    except Exception:
        return ""  # it is gone: the step itself says so
    text = el.get("text") if submits else now["text"] or el.get("text")
    old, new = _words(el.get("text")), _words(text)
    turned = now["post"] and not (el.get("submit") or (el.get("finder") or {}).get("get") is False)  # a search box now posts
    seen = {**el, "text": text, "form_action": now["action"], **({"search": False, "submit": now["sends"], "finder": {"get": False}} if turned else {})}
    if (not submits and old and new and not old & new) or is_risky([action], SimpleNamespace(elements=[seen], url=snapshot.url)):
        return MOVED.format(now=str(text)[:80])
    return ""


def refused(page, action, snapshot, risky: bool) -> ActionResult | None:
    """For the executor: the failed result when the step is stale, None when it may run. An approved step was checked."""
    why = "" if risky else stale(page, action, snapshot)
    return ActionResult(False, why) if why else None
