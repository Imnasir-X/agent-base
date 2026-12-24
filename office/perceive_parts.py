"""One view per format: each returns (problems, lines)."""
from office import soffice, textfit, verify
from office.files import load

CM = textfit.EMU_PER_CM


def _short(value, limit: int = 80) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def docx_view(path) -> tuple[list[str], list[str]]:
    doc = load(path)
    styles = sorted({p.style.name for p in doc.paragraphs})
    lines = [f"styles used: {', '.join(styles)}", "outline and text (index [style] text):"]
    for i, p in enumerate(doc.paragraphs):
        if p.text.strip():
            name = p.style.name
            indent = "  " * int(name.split()[-1]) if name.startswith("Heading ") else "      "
            lines.append(f"{indent}{i} [{name}] {_short(p.text)}")
    for i, table in enumerate(doc.tables):
        lines.append(f"table {i}: {len(table.rows)}x{len(table.columns)}")
        lines += ["  " + " | ".join(_short(c.text, 30) for c in row.cells) for row in table.rows[:4]]
    lines += [f"comment by {c.author}: {_short(c.text)}" for c in getattr(doc, "comments", [])]
    return verify.heading_problems(path), lines


def xlsx_view(path) -> tuple[list[str], list[str]]:
    book = load(path)
    computed = verify.values(path) if soffice.available() else load(path, data_only=True)
    problems, lines = [], [f"sheets: {', '.join(book.sheetnames)}"]
    for sheet in book.worksheets:
        lines.append(f"sheet {sheet.title!r} used {sheet.dimensions}, charts {len(sheet._charts)}")
        if sheet.merged_cells.ranges:
            lines.append(f"  merged: {', '.join(str(r) for r in sheet.merged_cells.ranges)}")
        for row in sheet.iter_rows():
            shown = []
            for cell in row:
                if cell.value is None:
                    continue
                value = computed[sheet.title][cell.coordinate].value
                if verify.is_error(value):
                    problems.append(f"error {sheet.title}!{cell.coordinate}: {value} from {_short(cell.value, 40)}")
                formula = cell.data_type == "f"
                shown.append(f"{cell.coordinate}={_short(cell.value, 40)}" + (f" -> {value}" if formula else ""))
            if shown:
                lines.append("  " + "; ".join(shown))
    return problems, lines


def pptx_view(path) -> tuple[list[str], list[str]]:
    prs = load(path)
    lines = [f"{len(prs.slides)} slides, {prs.slide_width / CM:.1f} x {prs.slide_height / CM:.1f} cm",
             f"layouts: {', '.join(x.name for x in prs.slide_layouts)}"]
    for number, slide in enumerate(prs.slides, 1):
        lines.append(f"slide {number} [{slide.slide_layout.name}]")
        for shape in slide.shapes:
            kind = "placeholder" if shape.is_placeholder else str(shape.shape_type).split()[0].lower()
            where = ""
            if None not in (shape.left, shape.top, shape.width, shape.height):
                where = " at {:.1f},{:.1f} size {:.1f}x{:.1f}".format(
                    *(v / CM for v in (shape.left, shape.top, shape.width, shape.height)))
            line = f"  {shape.name!r} {kind}{where}"
            if shape.has_text_frame and shape.text_frame.text.strip():
                pt = max(textfit.font_size(shape, p) for p in shape.text_frame.paragraphs)
                flag = f" OVERFLOW x{textfit.overflow(shape)}" if textfit.overflows(shape) else ""
                line += f" {pt:g}pt{flag}: {_short(shape.text_frame.text)}"
            elif shape.has_table:
                line += f" table {len(shape.table.rows)}x{len(shape.table.columns)}"
            lines.append(line)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            lines.append(f"  notes: {_short(slide.notes_slide.notes_text_frame.text, 200)}")
    return verify.slide_problems(path), lines
