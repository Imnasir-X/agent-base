"""Action list in, result list out. Clicks use [data-agent-id]; click_xy (page.mouse) runs only when grounding.py could
not snap the point. COMPOSITES is the one mutable global; register_composite and skills.install write it, a turn reads it."""
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Callable
import config
from perception import dom_hash, pixels_differ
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
        return _RUN[action.type](page, action.params or {})
    except Exception as exc:
        reason = "timeout" if "Timeout" in type(exc).__name__ else "exception"
        return ActionResult(False, reason)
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
def _snap(page):
    return page.url, dom_hash(page), page.screenshot(type="png")
def _judge(page, before) -> ActionResult:
    url, digest, png = before
    if page.url != url or dom_hash(page) != digest:
        return ActionResult(True, "")
    return ActionResult(False, "no_dom_change" if pixels_differ(png, page.screenshot(type="png")) else "no_screen_change")
def _ready(page, params):
    loc = locate(page, params["id"])
    err = _precheck(page, loc)
    return loc, err, None if err else _snap(page)
def _click(page, params):
    loc, err, before = _ready(page, params)
    if err:
        return ActionResult(False, err)
    loc.click(timeout=3000)
    page.wait_for_timeout(100)
    return _judge(page, before)
def _type(page, params):
    loc, err, before = _ready(page, params)
    if err:
        return ActionResult(False, err)
    text = str(params.get("text", ""))
    loc.fill(text, timeout=3000)
    if params.get("submit"):
        loc.press("Enter")
        page.wait_for_timeout(150)
    judged = _judge(page, before)
    if judged.success:
        return judged
    with suppress(Exception):
        if loc.input_value() == text:
            return ActionResult(True, "")
    return judged
def _select(page, params):
    loc, err, before = _ready(page, params)
    if err:
        return ActionResult(False, err)
    option = str(params.get("option", ""))
    try:
        loc.select_option(value=option, timeout=2000)
    except Exception:
        loc.select_option(label=option, timeout=2000)
    judged = _judge(page, before)
    if judged.success or loc.input_value() == option:
        return ActionResult(True, "")
    return judged
def _other(page, kind, params):
    if kind in ("done", "approval_needed"):
        return ActionResult(kind == "done", "" if kind == "done" else "exception")
    if kind == "wait":
        if params.get("kind") == "network_idle":
            page.wait_for_load_state("networkidle", timeout=5000)
        elif params.get("kind") == "text":
            page.get_by_text(str(params.get("text") or "")).first.wait_for(timeout=int(params.get("milliseconds") or 5000))
        else:
            page.wait_for_timeout(int(params.get("milliseconds") or 0))
        return ActionResult(True, "")
    if kind in ("goto", "back"):
        before = page.url
        nav = page.go_back if kind == "back" else (lambda **kw: page.goto(str(params.get("url", "")), **kw))
        nav(wait_until="domcontentloaded", timeout=5000)
        ok = page.url != before
        return ActionResult(ok, "" if ok else "no_url_change")
    if kind in ("click_xy", "key"):
        before = _snap(page)
        page.mouse.click(float(params["x"]), float(params["y"])) if kind == "click_xy" else page.keyboard.press(str(params.get("key", "Enter")))
        page.wait_for_timeout(100)
        return _judge(page, before)
    y = page.evaluate("() => window.scrollY")
    eid = params.get("id")
    if eid is None:
        page.mouse.wheel(0, 500 if params.get("direction", "down") == "down" else -500)
    elif (loc := locate(page, eid)).count() == 0:
        return ActionResult(False, "no_element_found")
    else:
        loc.scroll_into_view_if_needed(timeout=2000)
    page.wait_for_timeout(100)
    moved = page.evaluate("() => window.scrollY") != y
    return ActionResult(moved, "" if moved else "no_screen_change")
def _composite(page, params):
    if not COMPOSITES.get("submit_with_approval"):  # the skill library was never installed in this process
        __import__("skills").install()
    fn = COMPOSITES.get(str(params.get("name", "")))
    if fn is None:
        return ActionResult(False, "unknown_skill")
    inner = execute_turn(page, list(fn(page, params.get("params") or {})))
    failed = next((item for item in inner if not item.success), None)
    return failed or ActionResult(bool(inner), "" if inner else "exception")
_RUN = {"click_element": _click, "type": _type, "select": _select, "composite": _composite}
_RUN.update({kind: (lambda page, params, _k=kind: _other(page, _k, params))
             for kind in ("key", "click_xy", "scroll", "goto", "back", "wait", "done", "approval_needed")})
def register_action(kind, fn):
    _RUN[kind] = fn
