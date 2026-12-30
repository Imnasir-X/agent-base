"""The browser's part of a question about a whole list (whole_list.py): is there a real pager, does this page already
answer for the whole list, and if not, open the next page.

Only a real pager is followed, and only through worklist.NEXT_JS, which never presses a form's or wizard's button.
Nothing is turned when the page already answers (sorted, or the total is written on it).
"""
import re

import whole_list
import worklist
from actions import ActionResult

MAX_PAGES = whole_list.MAX_PAGES
_NOUNS = (r"(results?|items?|orders?|books?|products?|entries|records?|quotes?|matches|emails?|messages?|customers?|jobs?|"
          r"rows?|articles?|posts?|users?|files?)\b")

# Is the next control (marked by worklist.NEXT_JS) part of a list's pager, and how many pages has the list?
PAGER_JS = r"""() => {
  const el = document.querySelector('[data-agent-next="1"]');
  if (!el) return null;
  const pager = el.closest('PAGER');
  const beside = pager || el.closest('ul, ol, nav') || el.parentElement;
  const numbers = [...beside.querySelectorAll('a, button')].map(e => (e.innerText || '').trim())
    .filter(t => /^\d+$/.test(t)).map(Number);
  const href = el.getAttribute('href') || '';
  if (!pager && !numbers.length && !/(?<![a-z])(page|p|pg|start|offset|from)[=\/_-]?\d+/i.test(href)) return null;
  const of = document.body.innerText.match(/page\s*\d+\s*of\s*(\d+)/i);
  return of ? Number(of[1]) : Math.max(0, ...numbers);
}""".replace("PAGER", worklist.PAGER)


def stated(kind: str, answer: str, text: str) -> bool:
    """The page itself says the answer covers the whole list: the total is written on it, or, for a plain "how many",
    the number is on the page (if not, the model counted this page's rows itself)."""
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    text = re.sub(r"\bpage\s*\d+\s*of\s*\d+", " ", text, flags=re.I)
    if kind == "count" and any(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d.])", text) for n in re.findall(r"\d+\.\d+", answer)):
        return True  # "4.5 stars": a figure written on the page, not a number of rows
    for n in re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d{3})", "", answer)):
        if kind == "count":
            pattern = rf"(?<![\d.\-/:#]){n}(?![\d\-/:]|\.\d)"
        else:
            pattern = (rf"\bof\s+{n}\b(?!\.\d)|\btotal\s*:?\s*{n}\b(?!\.\d)|(?<![\d.\-])(?<![\-\u2013] )(?<!\bto ){n}\s+"
                       rf"(total\b|(\w+\s+)?{_NOUNS})")
        if re.search(pattern, text, re.I):
            return True
    return False


def _body(page) -> str:
    return page.evaluate("() => document.body.innerText")


def _settled(page, kind: str, answer: str) -> bool:
    if kind == "most":
        return bool(re.search(r"[?&](sort|order)\w*=[a-z]", page.url, re.I))  # sorted: the first page has it
    return kind != "every" and stated(kind, answer, _body(page))


def find(page) -> dict | None:
    """{"href", "pages"} for the list's next page, or None. pages is 0 when the pager does not say."""
    href = page.evaluate(worklist.NEXT_JS)
    pages = None if href is None else page.evaluate(PAGER_JS)
    return None if pages is None else {"href": href, "pages": pages}


def turn_page(page, action, state) -> ActionResult | None:
    """For a done: keep it as this page's answer and open the next page (MORE, LAST, CAPPED), or push it back once
    when the list is too long (long_list). None: the done stands."""
    kind, listed = whole_list.flag(state), whole_list.listed_pages(state)
    if action.type != "done" or not kind or (listed and listed[-1]["list"] in (whole_list.LAST, whole_list.CAPPED)):
        return None  # the last page's done is the combined answer
    try:
        if not listed and _settled(page, kind, str((action.params or {}).get("answer") or "")):
            return None
        pager = find(page)
        if pager is None:
            return None
        if not listed and pager["pages"] > MAX_PAGES:
            pushed = any(str(rec.get("reason", "")).startswith("long_list") for rec in state.failures)
            return None if pushed else ActionResult(False, whole_list.LONG.format(pages=pager["pages"]))
        seen = {note["page"] for note in listed} | {page.url}
        before = _body(page)
        page.locator('[data-agent-next="1"]').first.click(timeout=3000)
        page.wait_for_load_state()
        if not worklist.arrived(page, before, seen if pager["href"] else None):
            return None
        if find(page) is None:
            return ActionResult(True, whole_list.LAST)
        return ActionResult(True, whole_list.MORE if len(listed) + 2 < MAX_PAGES else whole_list.CAPPED)
    except Exception:
        return None
