"""Stage 8: ground a model's target onto the Snapshot (never the ModelView). Pure: no browser imports.

DOM first: a click_element whose id is on the page is used as is; a stale id
with a label is re-matched by text. VLM fallback: a click_xy point is snapped
to the smallest interactive element containing it, or the nearest one within
SNAP_RADIUS pixels. An unsnapped point stays click_xy, which the approver
treats as risky. An id the snapshot does not hold stays "dom_missing", and the
runtime refuses to execute it. The path taken is written to params["grounded_by"].
"""
from actions import Action

SNAP_RADIUS = 24


def _gap(x: float, y: float, el: dict) -> float:
    dx = max(el["x"] - x, 0, x - (el["x"] + el["w"]))
    dy = max(el["y"] - y, 0, y - (el["y"] + el["h"]))
    return (dx * dx + dy * dy) ** 0.5


def snap(x: float, y: float, elements, radius: float = SNAP_RADIUS) -> dict | None:
    boxes = [el for el in elements or []  # hover_only: a raw point must never become a click nobody is asked about
             if all(key in el for key in ("x", "y", "w", "h")) and not el.get("hover_only")]
    inside = [el for el in boxes if _gap(x, y, el) == 0]
    if inside:
        return min(inside, key=lambda el: el["w"] * el["h"])
    near = sorted(boxes, key=lambda el: _gap(x, y, el))
    if near and _gap(x, y, near[0]) <= radius:
        return near[0]
    return None


def _by_text(label: str, elements) -> dict | None:
    want = (label or "").strip().lower()
    if not want:
        return None
    exact = [el for el in elements if (el.get("text") or "").strip().lower() == want]
    return exact[0] if len(exact) == 1 else None


def ground(action: Action, elements) -> Action:
    params = dict(action.params or {})
    elements = list(elements or [])
    if action.type == "click_element" or (action.type == "hover" and params.get("id") is not None):
        if any(el.get("id") == params.get("id") for el in elements):
            return Action(action.type, {**params, "grounded_by": "dom"})
        match = _by_text(params.get("text", ""), [el for el in elements if action.type == "hover" or not el.get("hover_only")])
        if match:
            return Action(action.type, {**params, "id": match["id"], "grounded_by": "dom_text"})
        return Action(action.type, {**params, "grounded_by": "dom_missing"})
    if action.type == "click_xy":
        match = snap(float(params["x"]), float(params["y"]), elements)
        if match:
            return Action("click_element", {**params, "id": match["id"], "text": match.get("text", ""),
                                            "grounded_by": "vlm_snap"})
        return Action("click_xy", {**params, "grounded_by": "vlm_xy"})
    return action


def ground_all(actions, elements) -> list[Action]:
    return [ground(action, elements) for action in actions]


def boxes(elements, actions) -> dict:
    """The box, text and tag of each element the actions target, keyed by id: kept in the log for training data."""
    wanted = {action.params.get("id") for action in actions}
    return {str(el["id"]): {"box": [el["x"], el["y"], el["w"], el["h"]], "text": el.get("text", ""), "tag": el.get("tag", ""),
                          "label": el.get("label", "")}
            for el in elements or [] if el.get("id") in wanted and all(k in el for k in ("x", "y", "w", "h"))}
