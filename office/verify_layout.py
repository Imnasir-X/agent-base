"""Layout checks: slide text overflow, shapes off the slide or on top of each other, heading consistency."""
from itertools import combinations

from office import textfit
from office.files import load

TOLERANCE = textfit.EMU_PER_CM // 10


def _box(shape) -> tuple[int, int, int, int] | None:
    if None in (shape.left, shape.top, shape.width, shape.height):
        return None
    return shape.left, shape.top, shape.left + shape.width, shape.top + shape.height


def _backdrop(outer, inner) -> bool:
    """A plain shape without text that fully holds another is decoration, not a collision."""
    if outer.is_placeholder or (outer.has_text_frame and outer.text_frame.text.strip()):
        return False
    a, b = _box(outer), _box(inner)
    return a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3]


def slide_problems(path, checks=("overflow", "outside", "overlap")) -> list[str]:
    prs = load(path)
    problems = []
    for number, slide in enumerate(prs.slides, 1):
        boxed = [s for s in slide.shapes if _box(s)]
        for shape in boxed:
            left, top, right, bottom = _box(shape)
            if "overflow" in checks and textfit.overflows(shape):
                problems.append(f"slide {number}: text overflows {shape.name!r} (x{textfit.overflow(shape)})")
            if "outside" in checks and (min(left, top) < -TOLERANCE or right > prs.slide_width + TOLERANCE
                                        or bottom > prs.slide_height + TOLERANCE):
                problems.append(f"slide {number}: {shape.name!r} is outside the slide")
        if "overlap" not in checks:
            continue
        for one, two in combinations(boxed, 2):
            a, b = _box(one), _box(two)
            wide, high = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if wide > TOLERANCE and high > TOLERANCE and not (_backdrop(one, two) or _backdrop(two, one)):
                problems.append(f"slide {number}: {one.name!r} overlaps {two.name!r}")
    return problems


def _looks_like_heading(paragraph) -> bool:
    text, runs = paragraph.text.strip(), [r for r in paragraph.runs if r.text.strip()]
    if not runs or len(text) > 60 or text.endswith((".", ":", ",", "?", "!", "।")):
        return False
    return all(r.bold for r in runs) or all(r.font.size and r.font.size.pt >= 14 for r in runs)


def heading_problems(path) -> list[str]:
    """Headings typed as plain bold text, skipped levels, and hand formatting on real headings."""
    problems, previous = [], 0
    for paragraph in load(path).paragraphs:
        name = paragraph.style.name
        if name.startswith("Heading "):
            level = int(name.split()[-1])
            if level > previous + 1:
                problems.append(f"heading level jumps to {level}: {paragraph.text[:40]!r}")
            previous = level
            if any(r.font.size or r.font.name or r.bold is not None for r in paragraph.runs):
                problems.append(f"hand formatting on heading: {paragraph.text[:40]!r}")
        elif name in ("Normal", "Body Text") and _looks_like_heading(paragraph):
            problems.append(f"looks like a heading but is {name}: {paragraph.text[:40]!r}")
    return problems
