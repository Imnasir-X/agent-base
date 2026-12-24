"""Word edits. Paragraphs are named by a piece of their text (or a body index)."""
import copy

from office.files import tool


def find_paragraph(doc, match):
    """A paragraph by index, by exact text, else by the first one containing `match`."""
    paragraphs = doc.paragraphs
    if isinstance(match, int):
        return paragraphs[match]
    for test in (lambda p: p.text.strip() == match, lambda p: match in p.text):
        for paragraph in paragraphs:
            if test(paragraph):
                return paragraph
    raise ValueError(f"no paragraph contains {match!r}")


def all_paragraphs(doc):
    """Body, table cell, header and footer paragraphs."""
    yield from doc.paragraphs
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs
    for section in doc.sections:
        yield from section.header.paragraphs
        yield from section.footer.paragraphs


def _clear_formatting(paragraph) -> None:
    for run in paragraph.runs:
        if run._r.rPr is not None:
            run._r.remove(run._r.rPr)


def _style(doc, paragraph, style: str) -> dict:
    before = paragraph.style.name
    paragraph.style = doc.styles[style]
    if style.startswith("Heading") or style == "Title":
        _clear_formatting(paragraph)  # hand-made bold and sizes would make headings look different
    return {"changed": "style", "text": paragraph.text[:60], "from": before, "to": style}


@tool("docx")
def set_heading(doc, match, level: int = 1) -> dict:
    return _style(doc, find_paragraph(doc, match), f"Heading {level}")


@tool("docx")
def apply_style(doc, match, style: str) -> dict:
    return _style(doc, find_paragraph(doc, match), style)


@tool("docx")
def insert_paragraph(doc, text: str, after=None, before=None, style: str | None = None) -> dict:
    """Add a paragraph after or before a named one, else at the end."""
    paragraph = doc.add_paragraph(text, style=style)
    if after is not None:
        find_paragraph(doc, after)._p.addnext(paragraph._p)
    elif before is not None:
        find_paragraph(doc, before)._p.addprevious(paragraph._p)
    return {"changed": "paragraph added", "text": text[:60], "style": style or "Normal"}


def _replace_in(paragraph, old: str, new: str) -> int:
    """Replace in a paragraph, across runs, keeping the formatting of the run where each match starts."""
    count, start = 0, 0
    while True:
        runs = paragraph.runs
        text = "".join(run.text for run in runs)
        at = text.find(old, start)
        if at < 0:
            return count
        end, position = at + len(old), 0
        for run in runs:
            value = run.text
            low, high = position, position + len(value)
            position = high
            if high <= at or low >= end:
                continue
            head = value[:at - low] + new if low <= at else ""
            run.text = head + (value[end - low:] if high > end else "")
        count, start = count + 1, at + len(new)


@tool("docx")
def replace_text(doc, old: str, new: str) -> dict:
    if not old:
        raise ValueError("nothing to replace")
    return {"changed": "text replaced", "count": sum(_replace_in(p, old, new) for p in all_paragraphs(doc))}


@tool("docx")
def add_table(doc, rows: list, after=None, style: str = "Table Grid") -> dict:
    """A table from a list of rows; the first row is bold (header)."""
    table = doc.add_table(rows=len(rows), cols=max(len(r) for r in rows), style=style)
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            table.cell(i, j).text = str(value)
            if i == 0:
                for run in table.cell(i, j).paragraphs[0].runs:
                    run.bold = True
    if after is not None:
        find_paragraph(doc, after)._p.addnext(table._tbl)
    return {"changed": "table added", "rows": len(rows), "cols": len(table.columns)}


@tool("docx")
def set_cell(doc, table: int, row: int, col: int, text: str) -> dict:
    """Set one table cell (all indexes from 0); `row` equal to the row count appends a row."""
    grid = doc.tables[table]
    if row == len(grid.rows):
        grid._tbl.append(copy.deepcopy(grid.rows[-1]._tr))
        for cell in grid.rows[row].cells:
            cell.text = ""
    cell = grid.cell(row, col)
    before, runs = cell.text, cell.paragraphs[0].runs
    if runs and len(cell.paragraphs) == 1:
        runs[0].text = str(text)
        for run in runs[1:]:
            run.text = ""
    else:
        cell.text = str(text)
    return {"changed": "cell", "table": table, "row": row, "col": col, "from": before[:40], "to": str(text)[:40]}
