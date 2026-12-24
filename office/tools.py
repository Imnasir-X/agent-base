"""The agent's hands on office files. Every tool takes a path (and writes a new version) or a loaded document."""
from office.docx_tools import add_table, apply_style, insert_paragraph, replace_text, set_cell, set_heading
from office.files import load, next_version, save
from office.pptx_tools import add_slide, fit_text, move_shape, set_notes, set_text
from office.xlsx_tools import add_chart, add_sheet, format_range, set_formula, set_value

TOOLS = {
    "docx": (set_heading, insert_paragraph, replace_text, apply_style, add_table, set_cell),
    "xlsx": (set_formula, set_value, add_sheet, add_chart, format_range),
    "pptx": (add_slide, set_text, fit_text, move_shape, set_notes),
}

__all__ = ["TOOLS", "load", "next_version", "save", *(t.__name__ for group in TOOLS.values() for t in group)]
