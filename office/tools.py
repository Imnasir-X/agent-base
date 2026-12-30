"""The agent's hands on office files. Every tool takes a path (and writes a new version) or a loaded document."""
from office.docx_tools import add_table, apply_style, insert_paragraph, replace_text, set_cell, set_heading
from office import tex_tools as _text
from office.files import load, next_version, save
from office.pptx_tools import add_slide, fit_text, move_shape, set_notes, set_text
from office.pptx_tools import replace_text as _replace_in_deck
from office.xlsx_tools import add_chart, add_sheet, format_range, set_formula, set_value

TOOLS = {
    "docx": (set_heading, insert_paragraph, replace_text, apply_style, add_table, set_cell),
    "xlsx": (set_formula, set_value, add_sheet, add_chart, format_range),
    "pptx": (add_slide, set_text, _replace_in_deck, fit_text, move_shape, set_notes),
    "tex": (_text.edit_text, _text.insert_after, _text.add_section, _text.add_equation, _text.add_package, _text.add_table),
    "md": (_text.edit_text, _text.insert_after, _text.add_section, _text.add_equation, _text.add_table),
}

__all__ = ["TOOLS", "load", "next_version", "save",
           *dict.fromkeys(t.__name__ for kind in ("docx", "xlsx", "pptx") for t in TOOLS[kind])]
