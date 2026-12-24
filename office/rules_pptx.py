"""Slide recipes: text that does not fit, boxes off the slide or on each other, new slides, speaker notes."""
import re

from office import textfit, verify
from office.files import load
from office.rules_words import QUOTE, capital, has, said, slide_number
from office.text import notes_of

CM = textfit.EMU_PER_CM
MARGIN = 0.5


def _problems(path, check: str, wanted: int | None) -> list[tuple[int, list[str]]]:
    """(slide, shape names) of one kind of layout problem."""
    found = []
    for problem in verify.slide_problems(path, (check,)):
        number = int(problem.split()[1].rstrip(":"))
        if wanted in (None, number):
            found.append((number, re.findall(r"'([^']*)'", problem)))
    return found


def _fit(instruction, path) -> list:
    if not has(r"spill|overflow|\bfits?\b|cut off|out of (its |the )?box|too much text|বাক্সের বাইরে", instruction):
        return []
    found = _problems(path, "overflow", slide_number(instruction))
    return [("fit_text", {"slide": n, "shape": names[0]}) for n, names in found]


def _inside(instruction, path, prs) -> list:
    if not has(r"off the (edge|slide|page)|hanging off|outside the slide|back (on|onto|into)\b", instruction):
        return []
    calls = []
    for number, names in _problems(path, "outside", slide_number(instruction)):
        shape = next(s for s in prs.slides[number - 1].shapes if s.name == names[0])
        args = {"slide": number, "shape": names[0]}
        for start, size, limit in (("left", "width", prs.slide_width), ("top", "height", prs.slide_height)):
            length = min(getattr(shape, size), limit - 2 * int(MARGIN * CM))
            at = min(max(getattr(shape, start), int(MARGIN * CM)), limit - length - int(MARGIN * CM))
            args[start], args[size] = round(at / CM, 2), round(length / CM, 2)
        calls.append(("move_shape", args))
    return calls


def _apart(instruction, path, prs) -> list:
    """Two colliding boxes go side by side (or one above the other, if that is asked)."""
    if not has(r"on top of (each other|one another)|overlap|collid", instruction):
        return []
    stacked = has(r"one (above|below|under)|stack", instruction)
    if not stacked and not has(r"side by side|overlap|on top of", instruction):
        return []
    found = _problems(path, "overlap", slide_number(instruction))
    if len(found) != 1:
        return []
    number, names = found[0]
    boxes = [next(s for s in prs.slides[number - 1].shapes if s.name == n) for n in names]
    boxes.sort(key=lambda s: (s.top, s.left) if stacked else (s.left, s.top))
    wide, high = prs.slide_width / CM, prs.slide_height / CM
    top = min(s.top for s in boxes) / CM
    calls = []
    for index, shape in enumerate(boxes):
        if stacked:
            height = min(shape.height / CM, (high - top - 3 * MARGIN) / 2)
            box = {"left": shape.left / CM, "top": top + index * (height + MARGIN), "width": shape.width / CM, "height": height}
        else:
            width = (wide - 3 * 2 * MARGIN) / 2
            box = {"left": 2 * MARGIN + index * (width + 2 * MARGIN), "top": top, "width": width,
                   "height": max(s.height for s in boxes) / CM}
        calls.append(("move_shape", {"slide": number, "shape": shape.name, **{k: round(v, 2) for k, v in box.items()}}))
    return calls


def _body(text: str) -> list[str]:
    return [capital(part.strip()) for part in text.split(";") if part.strip()]


def _slides(instruction, prs) -> list:
    if not has(r"\badd\b[^.:]*\bslides?\b", instruction):
        return []
    layout = next((x.name for x in prs.slide_layouts if x.name.lower() == "title and content"), None)
    listed = re.findall(QUOTE.pattern + r"\s*\(([^)]*)\)", instruction)
    if not listed:
        one = re.search(r"\bslide (?:titled|called) " + QUOTE.pattern + r"(?: (?:with|saying|that says)(?: our| the)?:? (.+?))?\.?$",
                        instruction, re.I)
        listed = [(one[1], one[2] or "")] if one else []
    if not layout or not listed:
        return []
    return [("add_slide", {"layout": layout, "title": title, **({"body": _body(body)} if body else {})})
            for title, body in listed]


def _notes(instruction, prs) -> list:
    if not has(r"\b(speaker )?notes?\b", instruction) or not has(r"\b(add|write|put)\b", instruction):
        return []
    number = slide_number(instruction)
    found = re.search(r"\bnotes?\b(?: (?:on|to|for) [^:]*?)?(?::\s*| that(?: says)?:? )(.+)$", instruction, re.I)
    text = found[1].strip() if found else said(instruction)
    if not number or number > len(prs.slides) or not text:
        return []
    old = notes_of(prs.slides[number - 1]).strip()
    text = capital(text.strip("'\""))
    return [("set_notes", {"slide": number, "text": f"{old}\n{text}" if old else text})]


def pptx_calls(instruction: str, path) -> list:
    prs = load(path)
    return (_fit(instruction, path) + _inside(instruction, path, prs) + _apart(instruction, path, prs)
            + _slides(instruction, prs) + _notes(instruction, prs))
