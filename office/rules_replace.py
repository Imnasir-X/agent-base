"""Changing words or figures in a document or deck: renames, corrections, label and table-row updates."""
import re

from office.docx_tools import all_paragraphs
from office.pptx_tools import frames
from office.rules_words import QUOTE, has, slide_number
from office.rules_words import whole as _whole

_END = r"(?=[.,;।]?(?:\s|$))"
_PAIRS = (
    r"^(?P<old>[^.:,]+?) is now (?:called |named |known as )(?P<new>[^.]+?)\.",
    r"\b(?:rename|replace) (?P<old>.+?) (?:to|with|as) (?P<new>.+?)(?: everywhere\b.*)?[.]?$",
    r"\bchange (?:every |all )?(?P<old>['\"][^'\"]+['\"]|[\d%]+) to (?P<new>['\"][^'\"]+['\"]|[\d%]+)",
    r"(?P<old>\S*[\d০-৯]\S*) থেকে (?P<new>\S*[\d০-৯]\S*) করুন",
)


def _like(old: str) -> str:
    """A pattern for a value of the same shape: digits vary, month and day names vary, other words stay."""
    names = r"(?:January|February|March|April|May|June|July|August|September|October|November|December|" \
            r"Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
    parts = [r"\d[\d,.]*\d|\d" if w[0].isdigit() else names if re.fullmatch(names, w) else re.escape(w) for w in old.split()]
    return r"\s+".join(f"(?:{p})" for p in parts)


def pairs(instruction: str) -> list[tuple[str, str]]:
    """(old, new) the wording asks for."""
    found = []
    for pattern in _PAIRS:
        match = re.search(pattern, instruction, re.I)
        if match:
            found.append((match["old"].strip(" '\""), match["new"].strip(" '\"")))
    wrong = re.search(r",? not (?P<old>(?:Tk )?\d+(?:[,.]\d+)*(?: [A-Z][a-z]+)?)" + _END, instruction)
    if wrong:
        old = wrong["old"]
        same = [v for v in re.findall(_like(old), instruction[:wrong.start()]) if v != old]
        if len(same) == 1:
            found.append((old, same[0]))
    return found


def _lines(shape) -> list[str]:
    return [p.text for p in shape.text_frame.paragraphs]


def _shapes(prs, instruction: str):
    wanted = slide_number(instruction)
    for number, slide in enumerate(prs.slides, 1):
        if wanted in (None, number):
            yield from ((number, s) for s in slide.shapes if s.has_text_frame)


def _docx(instruction, doc) -> list:
    calls = []
    for old, new in pairs(instruction):
        texts = [p.text for p in all_paragraphs(doc)]
        count = sum(len(_whole(old).findall(t)) for t in texts)
        if count and not (old.isdigit() and count > 1):
            calls.append(("replace_text", {"old": old, "new": new}))
    return calls or _table_row(instruction, doc)


def _table_row(instruction, doc) -> list:
    """"X costs 150 now. Update the table.": the one number of the row the instruction names."""
    given = re.findall(r"(?<![\w.])\d[\d,]*(?![\w.])", instruction)
    if len(given) != 1 or not has(r"\b(update|change|now)\b", instruction):
        return []
    hits = []
    for t, table in enumerate(doc.tables):
        for r, row in enumerate(table.rows):
            label = row.cells[0].text.strip()
            values = [c for c, cell in enumerate(row.cells) if re.fullmatch(r"[\d,]+", cell.text.strip())]
            if label and r and _whole(label).search(instruction) and len(values) == 1:
                hits.append(("set_cell", {"table": t, "row": r, "col": values[0], "text": given[0]}))
    return hits if len(hits) == 1 else []


def _new_value(label: str, instruction: str) -> str:
    """The number written next to this label: "236 orders", "orders to 236", "orders: 236"."""
    word = re.escape(label.rstrip("s")) + r"s?"
    found = re.findall(rf"(?<![\w.])(\d[\d,]*) {word}\b|\b{word}(?: to| is now|:)? (\d[\d,]*)(?![\w.])", instruction, re.I)
    values = {a or b for a, b in found}
    return values.pop() if len(values) == 1 else ""


def _pptx(instruction, prs) -> list:
    title = re.search(r"\b(?:change|rename|set|update)\b.*\btitle\b.*?\bto ", instruction, re.I)
    quoted = QUOTE.findall(instruction)
    if title and len(quoted) == 1 and slide_number(instruction):
        return [("set_text", {"slide": slide_number(instruction), "shape": "title", "text": quoted[0]})]
    edits, wrong = {}, pairs(instruction)
    every = "\n".join(line for _, s in _shapes(prs, instruction) for line in _lines(s))
    inner = "\n".join(f.text for f in frames(prs, inner=True))  # tables and groups
    if slide_number(instruction) is None and any(_whole(old).search(inner) for old, _ in wrong):
        return [("replace_text", {"old": old, "new": new}) for old, new in wrong
                if not old.isdigit() or len(_whole(old).findall(every + "\n" + inner)) == 1]
    for number, shape in _shapes(prs, instruction):
        lines = _lines(shape)
        for old, new in wrong:
            if old.isdigit() and len(_whole(old).findall(every)) != 1:
                continue
            lines = [_whole(old).sub(lambda _: new, line) for line in lines]
        if not wrong and has(r"\b(update|change|set|now)\b", instruction):
            for i, line in enumerate(lines):
                labelled = re.fullmatch(r"([^\d:]+): (\d[\d,]*)", line)
                value = _new_value(labelled[1], instruction) if labelled else ""
                if value:
                    lines[i] = f"{labelled[1]}: {value}"
        if lines != _lines(shape):
            edits[number, shape.name] = lines
    return [("set_text", {"slide": n, "shape": name, "text": lines}) for (n, name), lines in edits.items()]


def replace_calls(instruction: str, kind: str, doc) -> list:
    return (_docx if kind == "docx" else _pptx)(instruction, doc)
