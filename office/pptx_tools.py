"""PowerPoint edits. Slides count from 1; a shape is "title", "body" or its name."""
import copy

from pptx.util import Pt

from office import textfit
from office.files import tool
from office.replace import replaced

CM = textfit.EMU_PER_CM
_TITLES = ("TITLE", "CENTER_TITLE")


def _kind(shape) -> str:
    return str(shape.placeholder_format.type).split()[0] if shape.is_placeholder else ""


def find_shape(prs, slide: int, shape: str):
    if not 1 <= slide <= len(prs.slides):
        raise ValueError(f"no slide {slide}")
    shapes = list(prs.slides[slide - 1].shapes)
    for item in shapes:
        if item.name == shape:
            return item
    for item in shapes:
        if shape == "title" and _kind(item) in _TITLES:
            return item
        if shape == "body" and _kind(item) in ("BODY", "OBJECT", "SUBTITLE"):
            return item
    raise ValueError(f"no shape {shape!r} on slide {slide}: {[s.name for s in shapes]}")


def _all(shapes):
    for shape in shapes:
        yield shape
        if hasattr(shape, "shapes"):  # a group
            yield from _all(shape.shapes)


def frames(prs, inner: bool = False):
    """Every text frame of the deck, those in tables and groups too; inner: only those."""
    for slide in prs.slides:
        top = {s.shape_id for s in slide.shapes if s.has_text_frame}
        for shape in _all(slide.shapes):
            if getattr(shape, "has_text_frame", False) and not (inner and shape.shape_id in top):
                yield shape.text_frame
            if getattr(shape, "has_table", False):
                yield from (cell.text_frame for row in shape.table.rows for cell in row.cells if not cell.is_spanned)


@tool("pptx")
def replace_text(prs, old: str, new: str) -> dict:
    """Everywhere in the deck, tables and groups too, as a whole word or number."""
    return replaced([p for frame in frames(prs) for p in frame.paragraphs], old, new)


def _write(shape, text) -> None:
    """Set the text (a list gives one paragraph each), keeping the first run's formatting."""
    frame = shape.text_frame
    first = next((run for p in frame.paragraphs for run in p.runs), None)
    font = None if first is None else first._r.rPr
    frame.text = "\n".join(text) if isinstance(text, list) else text
    if font is not None:
        for paragraph in frame.paragraphs:
            for run in paragraph.runs:
                if run._r.rPr is not None:
                    run._r.remove(run._r.rPr)
                run._r.insert(0, copy.deepcopy(font))


@tool("pptx")
def add_slide(prs, layout: str, title: str | None = None, body=None) -> dict:
    """Append a slide using the layout with this name, optionally filling its title and body."""
    found = next((x for x in prs.slide_layouts if x.name.lower() == layout.lower()), None)
    if found is None:
        raise ValueError(f"no layout {layout!r}: {[x.name for x in prs.slide_layouts]}")
    prs.slides.add_slide(found)
    number = len(prs.slides)
    for name, text in (("title", title), ("body", body)):
        if text is not None:
            _write(find_shape(prs, number, name), text)
    return {"changed": "slide added", "slide": number, "layout": found.name}


@tool("pptx")
def set_text(prs, slide: int, shape: str, text) -> dict:
    target = find_shape(prs, slide, shape)
    before = target.text_frame.text
    _write(target, text)
    return {"changed": "text", "slide": slide, "shape": target.name, "from": before[:60],
            "overflows": textfit.overflows(target)}


@tool("pptx")
def fit_text(prs, slide: int, shape: str, min_size: int = 10) -> dict:
    """Shrink the font a point at a time until the estimate fits the box (never below `min_size`)."""
    target = find_shape(prs, slide, shape)
    paragraphs = target.text_frame.paragraphs
    size = int(max(textfit.font_size(target, p) for p in paragraphs))
    if textfit.overflows(target):
        while size > min_size and textfit.overflow(target, size) > 1.0:
            size -= 1
        for paragraph in paragraphs:
            paragraph.font.size = Pt(size)
            for run in paragraph.runs:
                run.font.size = Pt(size)
    return {"changed": "font size", "slide": slide, "shape": target.name, "size": size,
            "fits": not textfit.overflows(target)}


@tool("pptx")
def move_shape(prs, slide: int, shape: str, left: float | None = None, top: float | None = None,
               width: float | None = None, height: float | None = None) -> dict:
    """Move or resize (centimetres); values left out stay."""
    target = find_shape(prs, slide, shape)
    wanted = {"left": left, "top": top, "width": width, "height": height}
    # a placeholder inherits its box: set all four, or the others turn into zero
    box = {key: getattr(target, key) if value is None else int(value * CM) for key, value in wanted.items()}
    for key, value in box.items():
        setattr(target, key, value)
    return {"changed": "moved", "slide": slide, "shape": target.name,
            "cm": {key: round(value / CM, 2) for key, value in box.items()}}


@tool("pptx")
def set_notes(prs, slide: int, text: str) -> dict:
    prs.slides[slide - 1].notes_slide.notes_text_frame.text = text
    return {"changed": "notes", "slide": slide, "chars": len(text)}
