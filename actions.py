"""Action list in, result list out. Clicks use [data-agent-id]; click_xy (page.mouse) runs only when grounding.py could
not snap the point. COMPOSITES is the one mutable global; register_composite and skills.install write it, a turn reads it."""
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Callable
import browser_tabs
import config
import outcome
@dataclass
class Action:
    type: str
    params: dict[str, Any]
@dataclass
class ActionResult:
    success: bool
    reason: str = ""
COMPOSITES: dict[str, Callable] = {}
def register_composite(name: str):
    def decorator(fn):
        COMPOSITES[name] = fn
        return fn
    return decorator
def execute_turn(page, actions: list[Action]) -> list[ActionResult]:
    return [_safe(page, action) for action in actions]
def _safe(page, action: Action) -> ActionResult:
    try:
        result = _RUN[action.type](page, action.params or {})
    except Exception as exc:
        result = ActionResult(False, outcome.why(exc))
    return browser_tabs.after(page, result)  # the step may have opened or closed a tab
def frame_of(page, eid):
    """The frame holding stamped element eid (main first), else the main frame. CSS locators pierce open shadow roots."""
    for frame in (page.main_frame, *(f for f in page.frames if f != page.main_frame)):
        with suppress(Exception):  # a detached frame
            if frame.locator(f'[data-agent-id="{int(eid)}"]').count() > 0:
                return frame
    return page.main_frame
def locate(page, eid):
    return frame_of(page, eid).locator(f'[data-agent-id="{int(eid)}"]')
def _precheck(page, loc) -> str | None:
    if loc.count() == 0:
        return "no_element_found"
    box = loc.bounding_box()
    if not box or box["width"] < 2 or box["height"] < 2:
        try:
            loc.scroll_into_view_if_needed(timeout=2000)
        except Exception:
            return "element_not_visible"
        box = loc.bounding_box()
        if not box or box["width"] < 2 or box["height"] < 2:
            return "element_not_visible"
    sx, sy = (int(float(loc.get_attribute(f"data-agent-{axis}") or 0)) for axis in "xy")
    vp = page.viewport_size or config.VIEWPORT
    on_screen = 0 <= sx < vp["width"] and 0 <= sy < vp["height"]
    if on_screen and max(abs(box["x"] - sx), abs(box["y"] - sy)) > config.POS_TOLERANCE:
        return "element_at_wrong_position"
    return None
def _judged(page, do) -> ActionResult:
    """Run one press and say whether the page took it (outcome.py)."""
    before = outcome.Look(page)
    try:
        do()
    except Exception:
        before.close()
        raise
    return ActionResult(*outcome.judge(page, before))
def _click(page, params):
    loc = locate(page, params["id"])
    err = _precheck(page, loc)
    return ActionResult(False, err) if err else _judged(page, lambda: loc.click(timeout=3000))
def _type(page, params):
    loc, text = locate(page, params["id"]), str(params.get("text", ""))
    err = _precheck(page, loc)
    if err:
        return ActionResult(False, err)
    if params.get("submit"):
        loc.fill(text, timeout=3000)
        judged = _judged(page, lambda: loc.press("Enter"))
        if judged.success:
            return judged
    else:
        loc.fill(text, timeout=3000)
        page.wait_for_timeout(100)
    with suppress(Exception):
        if (loc.input_value() if loc.evaluate("el => el.value !== undefined") else loc.inner_text()).strip() == text.strip():
            return ActionResult(True, "")
        return ActionResult(True, "the field shows something else than you typed: look at it")
    return ActionResult(True, "")  # the field went away as it was filled: the page took it
def _other(page, kind, params):
    if kind in ("done", "approval_needed"):
        return ActionResult(kind == "done", "" if kind == "done" else "exception")
    if kind == "click_xy":
        return _judged(page, lambda: page.mouse.click(float(params["x"]), float(params["y"])))
    before = page.url
    nav = page.go_back if kind == "back" else (lambda **kw: page.goto(str(params.get("url", "")), **kw))
    nav(wait_until="domcontentloaded", timeout=5000)
    ok = page.url != before
    return ActionResult(ok, "" if ok else "no_url_change")
def _composite(page, params):
    if not COMPOSITES.get("submit_with_approval"):  # the skill library was never installed in this process
        __import__("skills").install()
    fn = COMPOSITES.get(str(params.get("name", "")))
    if fn is None:
        return ActionResult(False, "unknown_skill")
    inner = execute_turn(page, list(fn(page, params.get("params") or {})))
    failed = next((item for item in inner if not item.success), None)
    return failed or ActionResult(bool(inner), "" if inner else "exception")
_RUN = {"click_element": _click, "type": _type, "composite": _composite}
_RUN.update({kind: (lambda page, params, _k=kind: _other(page, _k, params))
             for kind in ("click_xy", "goto", "back", "done", "approval_needed")})  # select, scroll, key: page_moves.py
def register_action(kind, fn):
    _RUN[kind] = fn
__import__("page_moves")  # registers its three, whoever imports the actions first
__import__("vault").install()  # fill_secret: the app's server never called this, so a saved password could not be filled there
