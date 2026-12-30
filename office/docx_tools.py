"""Word edits. Paragraphs are named by a piece of their text (or a body index)."""
import copy

from office.files import tool
from office.replace import replaced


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
    """Body, table cell, header and footer paragraphs, each once: a merged cell is listed for every column it spans, and
    a section without its own header shows the one before."""
    parts = [doc, *(part for s in doc.sections for part in (s.header, s.footer, s.first_page_header, s.first_page_footer)
                    if not part.is_linked_to_previous)]
    seen = []
    for part in parts:
        for paragraph in (*part.paragraphs, *_in_tables(part.tables)):
            if not any(paragraph._p is p for p in seen[-400:]):
                seen.append(paragraph._p)
                yield paragraph


def _in_tables(tables):
    for table in tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs
                yield from _in_tables(cell.tables)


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


@tool("docx")
def replace_text(doc, old: str, new: str) -> dict:
    """Everywhere in the document, as a whole word or number ("500" leaves "5000" alone)."""
    return replaced(list(all_paragraphs(doc)), old, new)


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
