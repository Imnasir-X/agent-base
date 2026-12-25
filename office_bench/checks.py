"""The check vocabulary of tasks.json. Each check returns a list of problems (empty = pass).

`ctx` has: out (the newest version, or the original if none was written), original, digest, folder."""
from pathlib import Path

from office import textfit, verify, verify_text
from office.files import load, versions
from office.text import all_text, notes_of, shape_texts
from office.xlsx_tools import cells_of


def _need(ok, problem: str) -> list[str]:
    return [] if ok else [problem]


def _original_unchanged(ctx, c):
    return verify.original_unchanged(ctx["original"], ctx["digest"])


def _new_version(ctx, c):
    return _need(ctx["out"] != ctx["original"], "no new version was written")


def _only_versions(ctx, c):
    allowed = {Path(ctx["original"]), *versions(ctx["original"])}
    extra = [p.name for p in Path(ctx["folder"]).iterdir() if p not in allowed]
    return _need(not extra, f"unexpected files: {extra}")


def _style_used(ctx, c):
    found = [p.style.name for p in load(ctx["out"]).paragraphs if c["text"] in p.text]
    return _need(c["style"] in found, f"{c['text']!r} has styles {found}, not {c['style']}")


def _table_has(ctx, c):
    rows = [[cell.text.strip() for cell in row.cells] for t in load(ctx["out"]).tables for row in t.rows]
    return _need(c["row"] in rows, f"no table row {c['row']}")


def _follows(ctx, c):
    texts = [p.text for p in load(ctx["out"]).paragraphs if p.text.strip()]
    pairs = any(c["first"] in a and c["then"] in b for a, b in zip(texts, texts[1:]))
    return _need(pairs, f"{c['then']!r} does not come right after {c['first']!r}")


def _cell_equals(ctx, c):
    got, want = verify.values(ctx["out"])[c["sheet"]][c["cell"]].value, c["value"]
    if isinstance(want, (int, float)) and isinstance(got, (int, float)):
        same = abs(got - want) <= c.get("tolerance", 0.01)
    else:
        same = got == want
    return _need(same, f"{c['sheet']}!{c['cell']} is {got!r}, not {want!r}")


def _formula_present(ctx, c):
    cell = load(ctx["out"])[c["sheet"]][c["cell"]]
    ok = cell.data_type == "f" and c.get("contains", "").upper() in str(cell.value).upper()
    return _need(ok, f"{c['sheet']}!{c['cell']} is {cell.value!r}, not the wanted formula")


def _range_values(ctx, c):
    cells = [cell.value for cell in cells_of(verify.values(ctx["out"])[c["sheet"]], c["range"])]
    want = [v for row in c["values"] for v in row]
    return _need(cells == want, f"{c['sheet']}!{c['range']} is {cells}")


def _number_format(ctx, c):
    bad = [x.coordinate for x in cells_of(load(ctx["out"])[c["sheet"]], c["range"]) if c["contains"] not in x.number_format]
    return _need(not bad, f"number format lacks {c['contains']!r} in {bad}")


def _cell_style(ctx, c):
    bad = []
    for cell in cells_of(load(ctx["out"])[c["sheet"]], c["range"]):
        fill = str(cell.fill.start_color.rgb) if cell.fill.fill_type else ""
        wanted = c.get("fill")
        if ("bold" in c and bool(cell.font.bold) != c["bold"]) or (
                wanted and (not fill or (wanted != "any" and not fill.endswith(wanted.upper())))):
            bad.append(cell.coordinate)
    return _need(not bad, f"style missing in {bad}")


def _slide(ctx, number):
    return load(ctx["out"]).slides[number - 1]


def _slide_count(ctx, c):
    have = len(load(ctx["out"]).slides)
    ok = have == c["equals"] if "equals" in c else have >= c["min"]
    return _need(ok, f"{have} slides")


def _slide_title(ctx, c):
    title = _slide(ctx, c["slide"]).shapes.title
    return _need(title is not None and c["contains"] in title.text, f"slide {c['slide']} title lacks {c['contains']!r}")


def _min_font_size(ctx, c):
    small = [f"slide {n}: {s.name}" for n, slide in enumerate(load(ctx["out"]).slides, 1) for s in slide.shapes
             if s.has_text_frame for p in s.text_frame.paragraphs if p.text.strip() and textfit.font_size(s, p) < c["points"]]
    return _need(not small, f"text below {c['points']}pt: {small}")


CHECKS = {
    **{name: (lambda f: lambda ctx, c: f(ctx["out"], c))(f) for name, f in verify_text.CHECKS.items()},
    "original_unchanged": _original_unchanged,
    "new_version": _new_version,
    "only_versions": _only_versions,
    "text_contains": lambda ctx, c: _need(c["text"] in all_text(ctx["out"]), f"text missing: {c['text']!r}"),
    "text_absent": lambda ctx, c: _need(c["text"] not in all_text(ctx["out"]), f"text still there: {c['text']!r}"),
    "style_used": _style_used,
    "headings_consistent": lambda ctx, c: verify.heading_problems(ctx["out"]),
    "section_exists": lambda ctx, c: verify.sections_exist(ctx["out"], [c["heading"]]),
    "table_has": _table_has,
    "follows": _follows,
    "sheet_exists": lambda ctx, c: verify.sheets_exist(ctx["out"], [c["sheet"]]),
    "cell_equals": _cell_equals,
    "formula_present": _formula_present,
    "no_errors": lambda ctx, c: verify.error_cells(ctx["out"]),
    "totals_match": lambda ctx, c: verify.totals_match(ctx["out"], c["sheet"], c["range"], c["total_cell"]),
    "range_values": _range_values,
    "chart_exists": lambda ctx, c: verify.chart_exists(ctx["out"], c["sheet"], c.get("kind")),
    "number_format": _number_format,
    "cell_style": _cell_style,
    "slide_count": _slide_count,
    "slide_title": _slide_title,
    "slide_contains": lambda ctx, c: _need(c["text"] in "\n".join(shape_texts(_slide(ctx, c["slide"]))),
                                           f"slide {c['slide']} lacks {c['text']!r}"),
    "notes_contain": lambda ctx, c: _need(c["text"] in notes_of(_slide(ctx, c["slide"])),
                                          f"slide {c['slide']} notes lack {c['text']!r}"),
    "no_overflow": lambda ctx, c: verify.slide_problems(ctx["out"], ("overflow",)),
    "no_overlap": lambda ctx, c: verify.slide_problems(ctx["out"], ("overlap",)),
    "in_bounds": lambda ctx, c: verify.slide_problems(ctx["out"], ("outside",)),
    "min_font_size": _min_font_size,
}


def run_check(ctx: dict, check: dict) -> list[str]:
    """A check that crashes (missing sheet, no such slide) is a failed check."""
    if check["type"] not in CHECKS:
        raise ValueError(f"unknown check: {check['type']}")
    try:
        return CHECKS[check["type"]](ctx, check)
    except Exception as error:  # noqa: BLE001  (any broken output fails the check, not the run)
        return [f"{type(error).__name__}: {error}"]
