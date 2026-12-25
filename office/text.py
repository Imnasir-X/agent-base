"""Every piece of text in an office file."""
from office.docx_tools import all_paragraphs
from office.files import kind_of, load


def shape_texts(slide) -> list[str]:
    texts = []
    for shape in slide.shapes:
        if shape.has_text_frame:
            texts.append(shape.text_frame.text)
        elif shape.has_table:
            texts += [cell.text for row in shape.table.rows for cell in row.cells]
    return texts


def notes_of(slide) -> str:
    return slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""


def all_text(path) -> str:
    doc, kind = load(path), kind_of(path)
    if kind in ("tex", "md"):
        return doc.text
    if kind == "docx":
        return "\n".join(p.text for p in all_paragraphs(doc))
    if kind == "xlsx":
        return "\n".join(str(c.value) for s in doc.worksheets for row in s.iter_rows() for c in row if c.value is not None)
    return "\n".join(t for slide in doc.slides for t in [*shape_texts(slide), notes_of(slide)])
