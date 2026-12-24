"""A rough text-size estimate: does the text of a slide shape fit its box? No fonts are loaded."""
import math
import unicodedata

from pptx.oxml.ns import qn

EMU_PER_PT = 12700
EMU_PER_CM = 360000
LINE_HEIGHT = 1.2
DEFAULT_PT = 18.0


def text_width(text: str, size: float) -> float:
    """Estimated width in points (average glyph widths; combining marks add nothing)."""
    ems = 0.0
    for char in text:
        if unicodedata.category(char) in ("Mn", "Cf"):
            continue
        if char == " ":
            ems += 0.28
        elif unicodedata.east_asian_width(char) in ("W", "F"):
            ems += 1.0
        elif "\u0980" <= char <= "\u09ff":
            ems += 0.6
        else:
            ems += 0.62 if char.isupper() else 0.5
    return ems * size


def wrapped_lines(text: str, size: float, width: float) -> int:
    lines = 0
    for hard in text.replace("\v", "\n").split("\n"):
        used, lines = 0.0, lines + 1
        for word in hard.split(" "):
            w = text_width(word, size)
            if used and used + text_width(" ", size) + w > width:
                lines, used = lines + 1, 0.0
            used += w + (text_width(" ", size) if used else 0)
            while used > width > 0:  # one word longer than the line breaks
                lines, used = lines + 1, used - width
    return lines


def _lst_size(element, level: int) -> float | None:
    if element is None:
        return None
    found = element.find(f".//{qn(f'a:lvl{level + 1}pPr')}/{qn('a:defRPr')}")
    return int(found.get("sz")) / 100 if found is not None and found.get("sz") else None


def inherited_size(shape, level: int = 0) -> float:
    """The font size a run without its own size gets: the shape, its layout and master placeholders, the master."""
    chain, current = [shape], shape
    while getattr(current, "is_placeholder", False):
        current = getattr(current, "_base_placeholder", None)
        if current is None:
            break
        chain.append(current)
    for item in chain:
        size = _lst_size(item._element.find(f".//{qn('a:lstStyle')}"), level)
        if size:
            return size
    if getattr(shape, "is_placeholder", False):
        master = shape.part.slide_layout.slide_master
        kind = str(shape.placeholder_format.type).split()[0]
        name = "p:titleStyle" if kind in ("TITLE", "CENTER_TITLE") else "p:bodyStyle"
        styles = master.element.find(qn("p:txStyles"))
        size = _lst_size(None if styles is None else styles.find(qn(name)), level)
        if size:
            return size
    return DEFAULT_PT


def font_size(shape, paragraph) -> float:
    sizes = [run.font.size.pt for run in paragraph.runs if run.font.size]
    if sizes:
        return max(sizes)
    return paragraph.font.size.pt if paragraph.font.size else inherited_size(shape, paragraph.level)


def overflow(shape, size: float | None = None) -> float:
    """Needed height divided by the box's inner height (> 1 overflows). `size` overrides every paragraph."""
    if not shape.has_text_frame or not shape.text_frame.text.strip():
        return 0.0
    frame = shape.text_frame
    width = max((shape.width - frame.margin_left - frame.margin_right) / EMU_PER_PT, 1)
    height = max((shape.height - frame.margin_top - frame.margin_bottom) / EMU_PER_PT, 1)
    needed = 0.0
    for paragraph in frame.paragraphs:
        pt = size or font_size(shape, paragraph)
        indent = 18 * paragraph.level
        needed += wrapped_lines(paragraph.text, pt, max(width - indent, 1)) * pt * LINE_HEIGHT
    return math.floor(needed / height * 100) / 100


def overflows(shape) -> bool:
    return overflow(shape) > 1.0
