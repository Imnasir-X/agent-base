"""Write the seed files for the blind office tasks into files/."""

from pathlib import Path

from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches, Pt

OUT = Path(__file__).parent / "files"


def docx(name, blocks, header=None):
    """blocks: (kind, content); kind is title, h1, p, bold or table."""
    doc = Document()
    if header:
        doc.sections[0].header.paragraphs[0].text = header
    for kind, content in blocks:
        if kind == "table":
            table = doc.add_table(rows=len(content), cols=len(content[0]), style="Table Grid")
            for r, row in enumerate(content):
                for c, value in enumerate(row):
                    table.cell(r, c).text = value
        elif kind == "bold":
            doc.add_paragraph().add_run(content).bold = True
        else:
            doc.add_paragraph(content, style={"title": "Title", "h1": "Heading 1", "p": "Normal"}[kind])
    doc.save(OUT / name)


def xlsx(name, sheet, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for row in rows:
        ws.append(row)
    ws.column_dimensions["A"].width = 24
    wb.save(OUT / name)


def deck(slides):
    """slides: (title, bullet lines); the first is the title slide."""
    prs = Presentation()
    for i, (title, lines) in enumerate(slides):
        slide = prs.slides.add_slide(prs.slide_layouts[0 if i == 0 else 1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = "\n".join(lines)
    return prs


def titled(prs, title):
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = title
    return slide


def box(slide, left, top, width, height, text, size=18):
    frame = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height)).text_frame
    frame.word_wrap = True
    frame.text = text
    for para in frame.paragraphs:
        para.font.size = Pt(size)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    import seeds_docx
    import seeds_pptx
    import seeds_xlsx

    for module in (seeds_docx, seeds_xlsx, seeds_pptx):
        module.make()
