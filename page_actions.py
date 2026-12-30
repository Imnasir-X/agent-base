"""wait and hover: the two actions that change nothing themselves, only what there is to see.

wait  counts in milliseconds. Models write seconds, a bare {"type": "wait"} or "milliseconds": 5 for five seconds, so
      those are read as meant and a wait is never zero. It ends early when a page that showed "loading" stops.
hover points at an element or a point, for what appears only under the mouse (menus, captions). A CSS reveal leaves
      the DOM as it was, so the page text and the pixels are compared too.
"""
from contextlib import suppress
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from actions import ActionResult, _precheck, locate, register_action
from perception import _frames, dom_hash
from perception_js import STATE_JS

LIMIT_MS, DEFAULT_MS, POLL_MS, REVEAL_MS = 10000, 1000, 250, 300
AS_SECONDS = 30  # "milliseconds": 1..30 is a model counting in seconds


def _number(value) -> float | None:
    try:
        return float(str(value).strip().rstrip("s"))
    except ValueError:
        return None


def in_millis(params: dict) -> dict:
    """params with every way of saying how long as "milliseconds"; none at all when no time was given. An explicit
    number of milliseconds over the limit is left for the schema to refuse."""
    out = dict(params)
    spoken = [out.pop(name) for name in ("seconds", "duration") if name in out]
    given = _number(out.get("milliseconds"))
    if not given and spoken and (seconds := _number(spoken[0])) and seconds > 0:
        out["milliseconds"] = int(min(seconds * 1000, LIMIT_MS))
    elif given is not None and 1 <= given <= AS_SECONDS:
        out["milliseconds"] = int(min(given * 1000, LIMIT_MS))
    elif given == 0 or out.get("milliseconds") is None:
        out.pop("milliseconds", None)
    return out


class Wait(BaseModel):
    model_config = ConfigDict(extra="allow")
    type: Literal["wait"]
    kind: Literal["fixed", "network_idle", "text"] = "fixed"
    milliseconds: int = Field(default=0, ge=0, le=LIMIT_MS)
    text: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="before")
    @classmethod
    def _units(cls, data):
        return in_millis(data) if isinstance(data, dict) else data

    @model_validator(mode="after")
    def _needs_text(self):
        if self.kind == "text" and not self.text:
            raise ValueError("kind 'text' needs text")
        return self


class Hover(BaseModel):
    model_config = ConfigDict(extra="allow")
    type: Literal["hover"]
    id: int | None = Field(default=None, ge=1)
    x: float | None = Field(default=None, ge=0, le=10000)
    y: float | None = Field(default=None, ge=0, le=10000)

    @model_validator(mode="after")
    def _needs_target(self):
        if self.id is None and (self.x is None or self.y is None):
            raise ValueError("needs id, or x and y")
        return self


LATE_MS = 12000


def busy(page) -> bool:
    """True while a frame a person can see shows that it is loading."""
    with suppress(Exception):
        for frame, _, _, listed in _frames(page):
            with suppress(Exception):  # detached or navigating
                if listed and frame.evaluate(STATE_JS)["loading"]:
                    return True
    return False


def settle(page, ms: int = 5000) -> None:
    """Wait for loading to end, at most ms."""
    for _ in range(ms // POLL_MS):
        if not busy(page):
            return
        page.wait_for_timeout(POLL_MS)


def _pause(page, ms: int) -> None:
    was = busy(page)
    while ms > 0:
        page.wait_for_timeout(min(POLL_MS, ms))
        ms -= POLL_MS
        now = busy(page)
        if was and not now:
            return  # it was loading and is not any more: what was waited for is here
        was = was or now


def _wait(page, params) -> ActionResult:
    params = in_millis(params)
    kind, ms = params.get("kind"), int(params.get("milliseconds") or 0)
    if kind == "content":  # asked for by the harness (propose.patient): a page that fills itself late
        had = len(page.inner_text("body"))
        for _ in range(LATE_MS // POLL_MS):
            page.wait_for_timeout(POLL_MS)
            if len(page.inner_text("body")) > had + 40:
                page.wait_for_timeout(300)
                return ActionResult(True, "more_loaded: the page has shown more now. Look again.")
        return ActionResult(True, "nothing_more: the page showed nothing more in 12 seconds")
    if kind == "network_idle":
        page.wait_for_load_state("networkidle", timeout=5000)
    elif kind == "text":
        page.get_by_text(str(params.get("text") or "")).first.wait_for(timeout=ms or 5000)
    else:
        _pause(page, min(ms or DEFAULT_MS, LIMIT_MS))
    return ActionResult(True, "still_loading" if busy(page) else "")


def _seen(page) -> tuple:
    return dom_hash(page), page.evaluate("() => document.body ? document.body.innerText : ''"), page.screenshot(type="png")


def _hover(page, params) -> ActionResult:
    loc = None
    if params.get("id") is not None:
        loc = locate(page, params["id"])
        if err := _precheck(page, loc):
            return ActionResult(False, err)
        loc.scroll_into_view_if_needed(timeout=2000)  # before looking: scrolling alone reveals nothing
    before = _seen(page)
    if loc is None:
        page.mouse.move(float(params["x"]), float(params["y"]))
    else:
        loc.hover(timeout=3000)
    page.wait_for_timeout(REVEAL_MS)
    changed = _seen(page) != before
    return ActionResult(changed, "" if changed else "nothing_appeared")


register_action("wait", _wait)
register_action("hover", _hover)
