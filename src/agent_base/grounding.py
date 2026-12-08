"""Snap a local VLM point to an observed control before it can become a click."""
from math import hypot


SNAP_RADIUS = 24


def _gap(x: float, y: float, element: dict) -> float:
    dx = max(element["x"] - x, 0, x - (element["x"] + element["w"]))
    dy = max(element["y"] - y, 0, y - (element["y"] + element["h"]))
    return hypot(dx, dy)


def snap(x: float, y: float, elements: list[dict], radius: float = SNAP_RADIUS) -> dict | None:
    boxes = [
        element for element in elements
        if all(key in element for key in ("x", "y", "w", "h", "id"))
    ]
    inside = [element for element in boxes if _gap(x, y, element) == 0]
    if inside:
        return min(inside, key=lambda element: element["w"] * element["h"])
    nearest = min(boxes, key=lambda element: _gap(x, y, element), default=None)
    if nearest is not None and _gap(x, y, nearest) <= radius:
        return nearest
    return None
