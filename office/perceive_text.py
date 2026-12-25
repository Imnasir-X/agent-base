"""The view of a LaTeX or Markdown file the agent reads: problems, outline, formula count, numbered text."""
from pathlib import Path

from office import tex
from office.files import kind_of
from office.verify_text import text_problems


def view(path) -> tuple[list[str], list[str]]:
    """(problems, lines): outline, formulas, then the numbered text, for the agent."""
    text, kind = Path(path).read_text(encoding="utf-8"), kind_of(path)
    problems = text_problems(path)
    if kind == "tex":
        outline = [f"  {'  ' * (s['level'] - 1)}{s['kind']}: {s['title']}" for s in tex.sections(text)]
    else:
        outline = [f"  {'  ' * (level - 1)}{'#' * level} {title}" for level, title in tex.md_headings(text)]
    head = ["OUTLINE:", *outline, f"FORMULAS: {len(tex.math_spans(text, kind))}", "TEXT (line: content):"]
    return problems, head + [f"{n:4}: {line}" for n, line in enumerate(text.splitlines(), 1)]
