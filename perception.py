"""Stages 1-2: observe the page into a Snapshot (screenshot, fresh element ids, SoM overlay, DOM hash). observe waits for
network idle, settles, re-stamps data-agent-id in every frame and open shadow root (scripts: perception_js.py) and saves shots.
Observation is the Snapshot: page truth for one turn, frozen; only context_builder derives a filtered view."""
import hashlib
import time
from contextlib import suppress
from dataclasses import dataclass, field
from io import BytesIO
from urllib.parse import urlparse

from PIL import Image, ImageDraw

import browser_tabs
import config
import guard
from perception_js import CLEAR_JS, COVERED_JS, FRAME_JS, HASH_JS, SECRETS_JS, STAMP_JS, STATE_JS, SUMMARY_JS, TEXT_JS

@dataclass(frozen=True)
class Observation:
    raw_screenshot_path: str
    som_screenshot_path: str
    elements: list[dict]
    url: str
    title: str
    dom_hash: str
    text: str = ""  # visible page text, read as data: it may hold instructions nobody gave
    state: dict = field(default_factory=dict)  # cookie_banner, modal, login, captcha, denied, loading, toast
    summary: str = ""  # headings, main text and tables, at most 4000 characters
    place: float = 0.0  # how far down the screen stands, 0 to 1
    said: tuple = ()  # the page's messages (alert, flash, toast)


def dom_hash(page) -> str:
    """Main page plus child frames on the page's own host or an allowed one: a third-party ad frame never counts as a change."""
    raw, hosts = page.evaluate(HASH_JS), {urlparse(page.url).hostname} | guard.allow_hosts()
    for frame in page.frames:
        if frame != page.main_frame and urlparse(frame.url).hostname in hosts:
            with suppress(Exception):  # detached or still loading
                raw += "\n" + frame.evaluate(HASH_JS)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def pixels_differ(before: bytes, after: bytes) -> bool:
    """True when sampled pixels differ. Not sufficient by itself to call an action done."""
    left = Image.open(BytesIO(before)).convert("RGB").tobytes()
    right = Image.open(BytesIO(after)).convert("RGB").tobytes()
    if len(left) != len(right):
        return True
    idxs = range(0, len(left), 48)
    ratio = sum(left[i] != right[i] for i in idxs) / max(len(idxs), 1)
    return ratio > config.PIXEL_DIFF_THRESHOLD


def _cover(path, boxes: list[dict]) -> None:
    """Black out secret fields on the saved raw shot. The page itself is unchanged."""
    if not boxes:
        return
    image = Image.open(path).convert("RGB")
    pen = ImageDraw.Draw(image)
    for box in boxes:
        pen.rectangle([box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]], fill=(0, 0, 0))
    image.save(path)


def _draw(raw_path, som_path, elements: list[dict]) -> None:
    image = Image.open(raw_path).convert("RGB")
    pen = ImageDraw.Draw(image)
    for el in elements:
        x, y, w, h = el["x"], el["y"], el["w"], el["h"]
        if el.get("masked"):
            pen.rectangle([x, y, x + w, y + h], fill=(0, 0, 0))
        pen.rectangle([x, y, x + w, y + h], outline=(255, 0, 0), width=3)
        pen.rectangle([x, max(0, y - 14), x + 22, max(0, y)], fill=(255, 0, 0))
        pen.text((x + 2, max(0, y - 13)), str(el["id"]), fill=(255, 255, 255))
    image.save(som_path)


def _frames(page) -> list[tuple]:
    """(frame, dx, dy, listed) for the main page and every child frame with a box. listed: a person can see it."""
    out, listed = [(page.main_frame, 0, 0, True)], {page.main_frame}
    for frame in page.frames:
        if frame == page.main_frame or frame.is_detached():
            continue
        try:
            holder = frame.frame_element()
            box, style = holder.bounding_box(), holder.evaluate(FRAME_JS)
            if not box or box["width"] < 2 or box["height"] < 2:
                continue
            shown = style["seen"] and frame.parent_frame in listed
            if shown:
                listed.add(frame)
            out.append((frame, box["x"] + style["left"], box["y"] + style["top"], shown))
        except Exception:
            continue
    return out


def _cover_frame(page, frame, found: list[dict]) -> None:
    """The main page may lie over an iframe: the hit test inside the frame cannot see that."""
    near = [el for el in found if el["in_view"]]
    if frame.parent_frame != page.main_frame or not near:
        return
    points = [[el["x"] + el["w"] / 2, el["y"] + el["h"] / 2] for el in near]
    for el, covered in zip(near, frame.frame_element().evaluate(COVERED_JS, points)):
        el["blocked"] = el["blocked"] or covered


def _scan(page) -> tuple[list[dict], list[dict], dict]:
    """Stamp every frame. Returns (elements, secret boxes, page state)."""
    for frame in page.frames:
        with suppress(Exception):  # detached
            frame.evaluate(CLEAR_JS)
    size = page.viewport_size or config.VIEWPORT
    elements, secrets, state, number = [], [], {}, 0
    for frame, dx, dy, listed in _frames(page):
        opts = {"start_id": len(elements) + 1, "dx": dx, "dy": dy, "vw": size["width"], "vh": size["height"]}
        try:
            secrets += frame.evaluate(SECRETS_JS, opts)
            if not listed:
                continue
            found = frame.evaluate(STAMP_JS, opts)
            _cover_frame(page, frame, found)
            for el in found:
                el.update(frame=number, frame_url=frame.url)
            elements += found
            for kind, on in frame.evaluate(STATE_JS).items():
                state[kind] = state.get(kind, False) or on
            number += 1
        except Exception:
            if frame == page.main_frame:
                raise
    return elements, secrets, state


def observe(page) -> Observation:
    with suppress(Exception):  # a page that keeps polling never goes idle
        page.wait_for_load_state("networkidle", timeout=5000)
    page.wait_for_timeout(config.SETTLE_MS)
    browser_tabs.adopt(page)  # a tab that opened or closed since the last action
    elements, secrets, state = _scan(page)
    config.RUN_DIR.mkdir(exist_ok=True)
    raw_path, som_path = (config.RUN_DIR / f"{stamp}_{kind}.png" for stamp in [time.time_ns()] for kind in ("raw", "som"))
    page.screenshot(path=str(raw_path))
    _cover(raw_path, secrets)
    _draw(raw_path, som_path, elements)
    text, place, said = page.evaluate(TEXT_JS)
    return Observation(*map(str, (raw_path, som_path)), elements, page.url, page.title(), dom_hash(page), text, state, page.evaluate(SUMMARY_JS), place, tuple(said))


Snapshot = Observation  # the architecture name: the page truth one turn acts on
