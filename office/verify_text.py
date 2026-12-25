"""Checks on a LaTeX or Markdown file: it builds, every formula renders, references resolve, nothing runs programs."""
from pathlib import Path

from office import math_check, tex, tex_build
from office.files import kind_of


def heading_jumps(text: str) -> list[str]:
    """Markdown headings that skip a level (# then ###)."""
    found, last = [], 0
    for level, title in tex.md_headings(text):
        if last and level > last + 1:
            found.append(f"heading {title!r} jumps from level {last} to {level}")
        last = level
    return found


def text_problems(path) -> list[str]:
    text, kind = Path(path).read_text(encoding="utf-8"), kind_of(path)
    found = [f"unsafe: {d}" for d in tex.dangerous(text)] if kind == "tex" else []
    found += math_check.problems(path)
    if kind == "md":
        return found + heading_jumps(text)
    return found + [p for p in tex_build.problems(path) if not p.startswith("compile: refused")]


def source(path) -> str:
    return Path(path).read_text(encoding="utf-8")


def compiles(path) -> list[str]:
    result = tex_build.compile_tex(path)
    if result["ok"] is None:
        return [f"not checked: {result['note']}"]
    return [*result["errors"], *([result["note"]] if result["note"] else [])]


def label_on(path, label: str, contains: str) -> list[str]:
    """The label is defined inside a math environment whose formula contains `contains` (spaces ignored)."""
    spans = [s["tex"].replace(" ", "") for s in tex.math_spans(source(path)) if f"\\label{{{label}}}" in s["tex"]]
    ok = any(contains.replace(" ", "") in span for span in spans)
    return [] if ok else [f"no equation labelled {label} containing {contains!r}"]


def outline(path) -> list[tuple[int, str]]:
    text = source(path)
    if kind_of(path) == "tex":
        return [(s["level"], s["title"]) for s in tex.sections(text)]
    return tex.md_headings(text)


def section_order(path, title: str, after: str | None = None, level: int | None = None) -> list[str]:
    found = outline(path)
    titles = [t for _, t in found]
    if title not in titles:
        return [f"no section {title!r} in {titles}"]
    at = titles.index(title)
    ok = (not after or (at > 0 and titles[at - 1] == after)) and (not level or found[at][0] == level)
    return [] if ok else [f"section {title!r} is not where asked: {found}"]


def math_contains(path, text: str, display: bool = False) -> list[str]:
    spans = tex.math_spans(source(path), kind_of(path))
    ok = any(text.replace(" ", "") in s["tex"].replace(" ", "") for s in spans if s["display"] or not display)
    return [] if ok else [f"no formula contains {text!r}"]


def md_table_row(path, row: list) -> list[str]:
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")]
            for line in source(path).splitlines() if line.strip().startswith("|")]
    return [] if row in rows else [f"no table row {row}"]


CHECKS = {  # the bench's checks on a text file: (path, check) -> problems
    "tex_compiles": lambda path, c: compiles(path),
    "math_valid": lambda path, c: math_check.problems(path),
    "refs_resolve": lambda path, c: [f"undefined reference {r}" for r in tex.undefined_refs(source(path))],
    "no_unsafe": lambda path, c: tex.dangerous(source(path)),
    "label_on": lambda path, c: label_on(path, c["label"], c["contains"]),
    "section_order": lambda path, c: section_order(path, c["title"], c.get("after"), c.get("level")),
    "math_contains": lambda path, c: math_contains(path, c["text"], c.get("display", False)),
    "md_table_row": lambda path, c: md_table_row(path, c["row"]),
}
