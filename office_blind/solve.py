"""Proof that every task is possible: write name.v2.ext next to each seed, using only the three libraries."""

from pathlib import Path

from docx import Document
from openpyxl import load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font, PatternFill
from pptx import Presentation
from pptx.util import Inches

FILES = Path(__file__).parent / "files"


def para(doc, start):
    return next(p for p in doc.paragraphs if p.text.startswith(start))


def swap(paragraphs, old, new):
    for p in paragraphs:
        for run in p.runs:
            run.text = run.text.replace(old, new)


def bx01(doc):
    for name in ("Before your visit", "Visiting hours", "Contact"):
        p = para(doc, name)
        p.style, p.runs[0].bold = doc.styles["Heading 1"], None


def bx02(doc):
    doc.add_heading("Refund Policy", level=1)
    doc.add_paragraph("Admission fees are not refundable after the first class.")


def bx03(doc):
    for cell, value in zip(doc.tables[0].add_row().cells, ("Firni", "200", "60")):
        cell.text = value


def bx04(doc):
    cells = [p for row in doc.tables[0].rows for cell in row.cells for p in cell.paragraphs]
    swap([*doc.paragraphs, *cells, *doc.sections[0].header.paragraphs], "01812-445566", "01700-123456")


def bx06(doc):
    for p in [p for p in doc.paragraphs if p.text.startswith("- ")]:
        p.text, p.style = p.text[2:], doc.styles["List Bullet"]


def bx07(doc):
    doc.paragraphs[0].style = doc.styles["Title"]
    para(doc, "Thank you").insert_paragraph_before("Please order at least two days in advance.")


def bx09(wb):
    ws = wb["Fees"]
    ws["D1"] = "Due"
    for r in range(2, 6):
        ws[f"D{r}"] = f"=B{r}-C{r}"


def bx11(wb):
    ws, chart = wb["Deliveries"], BarChart()
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=5), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=5))
    ws.add_chart(chart, "D2")


def bx12(wb):
    ws = wb["Charges"]
    for r in range(2, 6):
        ws[f"B{r}"].number_format = '"৳"#,##0'
    for cell in ws[1]:
        cell.font = Font(bold=True)


def bx13(wb):
    new = wb.create_sheet("Reorder")
    new.append(["Item", "Stock"])
    for item, stock in wb["Stock"].iter_rows(min_row=2, values_only=True):
        if stock < 10:
            new.append([item, stock])


def bx14(wb):
    for row in wb["Orders"].iter_rows(min_row=2, max_row=5, max_col=3):
        if row[2].value == "Unpaid":
            for cell in row:
                cell.fill = PatternFill("solid", fgColor="FFFF00")


def bx15(prs):
    first = prs.slides[0]
    first.shapes.title.text = "Cafe Aroma: Winter Offer 2026"
    first.placeholders[1].text = "Valid through January 2027"


def bx16(prs):
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Contact Us"
    slide.placeholders[1].text = "Call 01911-654321 to become a partner."


def bx17(prs):
    shape = prs.slides[1].shapes[1]
    shape.left, shape.top, shape.width, shape.height = Inches(0.5), Inches(1.8), Inches(9), Inches(5.2)


def bx18(prs):
    prs.slides[1].shapes[2].top = Inches(4.2)


def bx19(prs):
    prs.slides[1].notes_slide.notes_text_frame.text = "Thank the kitchen team before showing the numbers."


def bx20(prs):
    table = next(s for s in prs.slides[1].shapes if s.has_table).table
    swap(table.cell(2, 1).text_frame.paragraphs, "৮০০", "৯০০")


def formula(cell, text):
    return lambda wb: wb.worksheets[0].__setitem__(cell, text)


SOLUTIONS = [bx01, bx02, bx03, bx04, lambda doc: swap(doc.paragraphs, "within 7 days", "within 14 days"), bx06, bx07,
             formula("B7", "=SUM(B2:B6)"), bx09, formula("D3", "=IF(C3=0,0,B3/C3)"), bx11, bx12, bx13, bx14,
             bx15, bx16, bx17, bx18, bx19, bx20]
OPEN = {".docx": Document, ".xlsx": load_workbook, ".pptx": Presentation}



def solve_file(number: int, seed) -> None:
    """Write the solution of task bx<number> as seed's .v2 next to it."""
    opened = OPEN[seed.suffix](seed)
    SOLUTIONS[number - 1](opened)
    opened.save(seed.with_name(f"{seed.stem}.v2{seed.suffix}"))


if __name__ == "__main__":
    for number in range(1, len(SOLUTIONS) + 1):
        solve_file(number, next(p for p in FILES.glob(f"bx{number:02d}_*") if ".v" not in p.name))
