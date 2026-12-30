"""Did the step do anything? What the page was before it (look), and what became of it (judge).

A page often answers late: a send by script takes a second, a link opens after a short animation. Judged after 100 ms
it reads as "nothing happened", and a model that is told so sends again. So a step that changed nothing yet is given
QUIET_S more, and as long as a request it started is still open, up to BUSY_S. A page that does change costs no time.
"""
import re
import time
from contextlib import suppress

from perception import dom_hash, pixels_differ

QUIET_S, BUSY_S = 0.6, 6.0
# What a person would notice although the document is the same: a popover that opens, the cursor in a text field.
SEEN_JS = """() => { const f = document.activeElement;
  return [document.body ? document.body.innerText : '', !!f && f.matches('input, textarea, [contenteditable]') ? f.outerHTML.slice(0, 200) : '']; }"""


class Look:
    def __init__(self, page):
        self.url, self.digest, self.seen = page.url, dom_hash(page), page.evaluate(SEEN_JS)
        self.png = page.screenshot(type="png")
        self.open: set = set()  # requests started since: a send may still be on its way
        self.tab = getattr(page, "_page", page)
        self.heard = {"request": self._start, "requestfinished": self.open.discard, "requestfailed": self.open.discard}
        self.heard = {name: (lambda request, fn=fn: fn(request)) for name, fn in self.heard.items()}
        for name, fn in self.heard.items():
            self.tab.on(name, fn)

    def _start(self, request) -> None:
        if request.resource_type in ("xhr", "fetch", "document"):  # not a picture, not a beacon
            self.open.add(request)

    def close(self) -> None:
        for name, fn in self.heard.items():
            with suppress(Exception):
                self.tab.remove_listener(name, fn)

    def changed(self, page) -> bool:
        try:
            return page.url != self.url or dom_hash(page) != self.digest or page.evaluate(SEEN_JS) != self.seen
        except Exception as exc:
            if not re.search(r"navigat|context was destroyed|detached", str(exc), re.I):
                raise
            with suppress(Exception):
                page.wait_for_load_state("domcontentloaded", timeout=5000)
            return True  # the old document is gone: the step opened another page


def judge(page, before: Look) -> tuple[bool, str]:
    started = time.monotonic()
    try:
        page.wait_for_timeout(100)  # a new tab, a window or a download announces itself only now
        while not before.changed(page):
            spent = time.monotonic() - started
            if spent > (BUSY_S if before.open else QUIET_S):
                return False, "no_dom_change" if pixels_differ(before.png, page.screenshot(type="png")) else "no_screen_change"
            page.wait_for_timeout(100)
        return True, ""
    finally:
        before.close()


def why(exc: Exception) -> str:
    """The reason a step raised, in words the model can use. "exception" alone made it try the same again."""
    text = str(exc)
    late = "Timeout" in type(exc).__name__
    if cover := re.search(r"<([^>]{1,80})>[^\n]*intercepts pointer events", text):
        return f"timeout: covered by <{cover[1][:60]}>. Close or scroll away what lies over it first."
    for part, said in (("element is not enabled", "timeout: this control is disabled now. Fill in what it waits for first."),
                       ("element is not editable", "timeout: this field cannot be typed into. Click it to see how it is set."),
                       ("Malformed value", "wrong_format: use YYYY-MM-DD for a date, HH:MM for a time, YYYY-MM for a month."),
                       ("Cannot type text into input[type=number]", "wrong_format: this field takes a number only, without a unit or a comma."),
                       ("is not an <input>", "exception: this is not a text field. Click it, or choose the field inside it."),
                       ("Element is not a <select>", "not_a_select: click it to open it, then click the option."),
                       ("Unknown key", "unknown_key: use names such as Enter, Escape, Tab, ArrowDown, Control+a."),
                       ("ERR_NAME_NOT_RESOLVED", "exception: there is no site with that name."),
                       ("ERR_", "exception: the page did not open.")):
        if part in text:
            return said
    return "timeout" if late else "exception"
