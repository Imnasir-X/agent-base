"""select, scroll and key: three actions where what the model says and what the browser wants differ.

select  by the words on the option first, then by its hidden value, in any capitals. "2" means the option that says 2,
        not the one whose value is 2. In a list that takes several, the choices made before stay.
scroll  the page, or the box that scrolls in its place: many apps keep the page still and scroll an inner list.
key     ctrl, esc, cmd, return ... are read as meant.
"""
import time

from actions import ActionResult, _judged, _precheck, locate, register_action

OPTIONS_JS = """el => [...el.options].map(o => ({text: o.text.trim().replace(/\\s+/g, ' '), value: o.value, off: o.disabled, on: o.selected}))"""
# Scrolls what a person would expect to move: the page when it can, else the largest visible box that can.
SCROLL_JS = """down => {
  const step = (down ? 1 : -1) * Math.round(innerHeight * 0.7), page = document.scrollingElement || document.documentElement;
  const room = n => down ? n.scrollHeight - n.clientHeight - n.scrollTop > 2 : n.scrollTop > 2;
  const boxes = [...document.querySelectorAll('*')].filter(n => n !== page && n !== document.body && n.scrollHeight - n.clientHeight > 40
      && n.clientHeight > 100 && /auto|scroll|overlay/.test(getComputedStyle(n).overflowY) && n.checkVisibility())
    .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight);
  const dialog = boxes.find(n => n.closest('[role="dialog"], dialog[open], [aria-modal="true"]'));
  const able = [...(dialog ? [dialog] : []), page, ...boxes].filter(room);
  const pick = able[0];
  if (!pick) return '';
  const was = pick.scrollTop;
  pick.scrollBy({top: step, behavior: 'instant'});
  return pick.scrollTop === was ? '' : 'moved';
}"""
KEYS = {"ctrl": "Control", "control": "Control", "cmd": "Meta", "command": "Meta", "meta": "Meta", "alt": "Alt", "option": "Alt",
        "shift": "Shift", "enter": "Enter", "return": "Enter", "esc": "Escape", "escape": "Escape", "tab": "Tab", "space": "Space",
        "del": "Delete", "delete": "Delete", "backspace": "Backspace", "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft",
        "right": "ArrowRight", "arrowup": "ArrowUp", "arrowdown": "ArrowDown", "arrowleft": "ArrowLeft", "arrowright": "ArrowRight",
        "home": "Home", "end": "End", "pageup": "PageUp", "page up": "PageUp", "pagedown": "PageDown", "page down": "PageDown"}


def key_name(text) -> str:
    raw = str(text or "Enter")
    if raw.strip("\r\n") == "":
        return "Enter"
    parts = [part.strip() for part in raw.split("+")] if len(raw) > 1 else [raw]
    named = [KEYS.get(part.lower(), part) for part in parts if part]
    if len(named) > 1 and len(named[-1]) == 1:
        named[-1] = named[-1].lower()  # Ctrl+A is not Ctrl+Shift+a
    return "+".join(named) or "+"


def option_of(options: list[dict], wanted: str) -> dict | None:
    want = " ".join(wanted.split())
    low = want.casefold()
    rules = (lambda o: o["text"] == want, lambda o: o["value"] == want, lambda o: o["text"].casefold() == low,
             lambda o: o["value"].casefold() == low)
    for rule in rules:
        if hit := next((o for o in options if rule(o)), None):
            return hit
    near = [o for o in options if low and low in o["text"].casefold()]
    return near[0] if len(near) == 1 else None  # two that fit: the model must say which


def _select(page, params) -> ActionResult:
    loc = locate(page, params["id"])
    if err := _precheck(page, loc):
        return ActionResult(False, err)
    options = loc.evaluate("el => el.tagName === 'SELECT'") and loc.evaluate(OPTIONS_JS)
    if options is False:
        return ActionResult(False, "not_a_select: click it to open it, then click the option.")
    hit = option_of(options, str(params.get("option", "")))
    if hit is None or hit["off"]:
        names = [o["text"][:40] for o in options if not o["off"] and o["text"]]
        return ActionResult(False, f"no_such_option: {str(params.get('option', ''))[:40]!r} cannot be chosen. Options: {names[:30]}"
                                   + (f" and {len(names) - 30} more" if len(names) > 30 else ""))
    if hit["on"]:
        return ActionResult(True, "")  # it shows this already
    keep = [n for n, o in enumerate(options) if o["on"]] if loc.evaluate("el => el.multiple") else []
    loc.select_option(index=[*keep, options.index(hit)], timeout=3000)
    page.wait_for_timeout(100)
    return ActionResult(True, "")


TALL_JS = "() => [...document.querySelectorAll('*')].reduce((sum, n) => sum + (n.clientHeight > 100 ? n.scrollHeight : 0), 0)"
BOTTOM_JS = "() => { for (let n = 0; n < 60 && (" + SCROLL_JS + ")(true); n++); }"


def _grew(page, before: int | None = None, wait: float = 1.5) -> bool:
    """Does a list that loads as you scroll get longer within a moment?"""
    before, until = page.evaluate(TALL_JS) if before is None else before, time.monotonic() + wait
    while time.monotonic() < until:
        page.wait_for_timeout(100)
        if page.evaluate(TALL_JS) > before:
            return True
    return False


def _to_the_end(page) -> ActionResult:
    """All the way down, again and again while the page loads more (at most 60 times or 60 s)."""
    until, loads = time.monotonic() + 60, 0
    while loads < 60 and time.monotonic() < until:
        tall = page.evaluate(TALL_JS)
        page.evaluate(BOTTOM_JS)
        if not _grew(page, tall, 3.0):
            return ActionResult(True, f"at_the_bottom: the end of the page, after {loads} more loads.")
        loads += 1
        while time.monotonic() < until and _grew(page, wait=0.4):
            pass  # rows still coming: a second request now could put its rows before these
    return ActionResult(True, f"still_loading: the page went on after {loads} loads. Say in the answer that the list goes on.")


def _scroll(page, params) -> ActionResult:
    down = params.get("direction", "down") != "up"
    if params.get("id") is not None:
        loc = locate(page, params["id"])
        if loc.count() == 0:
            return ActionResult(False, "no_element_found")
        before = loc.bounding_box()
        loc.scroll_into_view_if_needed(timeout=2000)
        if loc.bounding_box() != before:
            return ActionResult(True, "")
        return ActionResult(True, "in_view: it is on the screen already")
    if params.get("direction") == "end":
        return _to_the_end(page)
    moved = page.evaluate(SCROLL_JS, down) or (down and _grew(page) and page.evaluate(SCROLL_JS, down))
    page.wait_for_timeout(100)
    end = "bottom" if down else "top"
    return ActionResult(True, "") if moved else ActionResult(False, f"at_the_{end}: nothing scrolls further here. What you see is all there is.")


def _key(page, params) -> ActionResult:
    return _judged(page, lambda: page.keyboard.press(key_name(params.get("key"))))


register_action("select", _select)
register_action("scroll", _scroll)
register_action("key", _key)
