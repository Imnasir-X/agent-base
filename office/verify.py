"""Checks on a finished file. Each returns a list of problems; an empty list means it passed."""
import tempfile
from functools import lru_cache

import openpyxl

from office import soffice
from office.files import file_hash, load
from office.verify_layout import heading_problems, slide_problems  # noqa: F401  (part of this module's API)
from office.xlsx_tools import cells_of

ERRORS = ("#REF!", "#DIV/0!", "#NAME?", "#VALUE!", "#N/A", "#NUM!", "#NULL!", "Err:")


@lru_cache(maxsize=32)
def _values(path: str, digest: str):
    with tempfile.TemporaryDirectory() as tmp:
        return openpyxl.load_workbook(soffice.recalculated(path, tmp), data_only=True)


def values(path):
    """The workbook with values as LibreOffice computes them (cached per file content)."""
    return _values(str(path), file_hash(path))


def is_error(value) -> bool:
    return isinstance(value, str) and value.startswith(ERRORS)


def error_cells(path) -> list[str]:
    return [f"{sheet.title}!{cell.coordinate}: {cell.value}" for sheet in values(path).worksheets
            for row in sheet.iter_rows() for cell in row if is_error(cell.value)]


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def totals_match(path, sheet: str, ref: str, total_cell: str, tolerance: float = 0.01) -> list[str]:
    page = values(path)[sheet]
    parts, total = [c.value for c in cells_of(page, ref)], page[total_cell].value
    if any(is_error(v) for v in parts):
        return [f"{sheet}!{ref} contains errors"]
    expected = sum(v for v in parts if _number(v))
    if not _number(total) or abs(total - expected) > tolerance:
        return [f"{sheet}!{total_cell} is {total!r}, but {ref} adds up to {expected}"]
    return []


def chart_exists(path, sheet: str, kind: str | None = None) -> list[str]:
    charts = load(path)[sheet]._charts
    found = [c for c in charts if kind is None or type(c).__name__ == f"{kind.title()}Chart"]
    return [] if found else [f"no {kind or ''} chart on {sheet}"]


def sheets_exist(path, names: list[str]) -> list[str]:
    have = load(path).sheetnames
    return [f"missing sheet: {n}" for n in names if n not in have]


def sections_exist(path, headings: list[str]) -> list[str]:
    have = [p.text.strip().lower() for p in load(path).paragraphs if p.style.name.startswith(("Heading", "Title"))]
    return [f"missing section: {h}" for h in headings if not any(h.lower() in text for text in have)]


def slides_exist(path, count: int) -> list[str]:
    have = len(load(path).slides)
    return [] if have >= count else [f"{have} slides, expected at least {count}"]


def original_unchanged(path, digest: str) -> list[str]:
    return [] if file_hash(path) == digest else [f"original was changed: {path}"]
