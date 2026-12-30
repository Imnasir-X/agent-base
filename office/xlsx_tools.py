"""Excel edits. Text given as a value stays text; formulas that reach outside the file are refused."""
import re

from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Font, PatternFill
from openpyxl.utils.cell import range_boundaries

from office.files import tool

_UNSAFE = re.compile(r"(WEBSERVICE|FILTERXML|HYPERLINK|IMPORTDATA|DDE|CALL|REGISTER\.ID|RTD)\s*\(|\||https?:|file:", re.I)


def cells_of(sheet, ref: str) -> list:
    """The cells of "B2" or "B2:D9" as one flat list, row by row."""
    low_col, low_row, high_col, high_row = range_boundaries(ref)
    return [sheet.cell(row, col) for row in range(low_row, high_row + 1) for col in range(low_col, high_col + 1)]


def _cell(sheet, name: str):
    """The cell, or the first one of the merged block it lies in: only that one holds a value."""
    block = next((r for r in sheet.merged_cells.ranges if name.upper() in r), None)
    return sheet.cell(block.min_row, block.min_col) if block else sheet[name]


@tool("xlsx")
def set_value(book, sheet: str, cell: str, value) -> dict:
    target = _cell(book[sheet], cell)
    before = target.value
    target.value = value
    if isinstance(value, str):
        target.data_type = "s"  # "=..." coming from data must not become a formula
    return {"changed": "value", "sheet": sheet, "cell": cell, "from": before, "to": value}


@tool("xlsx")
def set_formula(book, sheet: str, cell: str, formula: str) -> dict:
    formula = formula if formula.startswith("=") else "=" + formula
    if _UNSAFE.search(formula):
        raise ValueError(f"refused: formula reaches outside the workbook: {formula}")
    target = _cell(book[sheet], cell)
    before = target.value
    target.value = formula
    return {"changed": "formula", "sheet": sheet, "cell": cell, "from": before, "to": formula}


@tool("xlsx")
def add_sheet(book, name: str, rows: list | None = None) -> dict:
    if name in book.sheetnames:
        raise ValueError(f"sheet already exists: {name}")
    sheet = book.create_sheet(name)
    for i, row in enumerate(rows or [], 1):
        for j, value in enumerate(row, 1):
            sheet.cell(i, j, value)
            if isinstance(value, str) and value.startswith("="):
                set_formula(book, name, sheet.cell(i, j).coordinate, value)
    return {"changed": "sheet added", "sheet": name, "rows": len(rows or [])}


def _reference(sheet, ref: str) -> Reference:
    low_col, low_row, high_col, high_row = range_boundaries(ref)
    return Reference(sheet, min_col=low_col, min_row=low_row, max_col=high_col, max_row=high_row)


@tool("xlsx")
def add_chart(book, sheet: str, data: str, categories: str | None = None, kind: str = "bar", anchor: str = "H2",
              title: str = "") -> dict:
    """A bar or line chart. `data` includes its header cell (the series name); `categories` does not."""
    if kind not in ("bar", "line"):
        raise ValueError(f"unknown chart kind: {kind}")
    page = book[sheet]
    chart = BarChart() if kind == "bar" else LineChart()
    chart.title = title or None
    chart.add_data(_reference(page, data), titles_from_data=True)
    if categories:
        chart.set_categories(_reference(page, categories))
    chart.x_axis.delete = chart.y_axis.delete = False
    page.add_chart(chart, anchor)
    return {"changed": "chart added", "sheet": sheet, "kind": kind, "data": data, "anchor": anchor}


@tool("xlsx")
def format_range(book, sheet: str, ref: str, number_format: str | None = None, bold: bool | None = None,
                 fill: str | None = None) -> dict:
    """Number format, bold and fill ("FFFF00") for a cell or range."""
    cells = cells_of(book[sheet], ref)
    for cell in cells:
        if number_format is not None:
            cell.number_format = number_format
        if bold is not None:
            font = cell.font
            cell.font = Font(name=font.name, size=font.size, color=font.color, italic=font.italic, bold=bold)
        if fill is not None:
            cell.fill = PatternFill("solid", start_color=fill, end_color=fill)
    return {"changed": "format", "sheet": sheet, "range": ref, "cells": len(cells)}
