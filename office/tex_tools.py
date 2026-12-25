"""Edits to LaTeX and Markdown files. Every edit is a new version, never in place.

No edit may add a command that tex.dangerous refuses (shell escape, file access outside the folder, Lua)."""
import functools
import re
from pathlib import Path

from office import math_check, tex
from office.files import TEXT_KINDS, kind_of, load, save

_LEVEL_TEX = {1: "chapter", 2: "section", 3: "subsection", 4: "subsubsection"}
_SAFE_PACKAGES = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,40}$")


def _kind(doc) -> str:
    return "tex" if re.search(r"\\(?:documentclass|begin\{document\}|section)", doc.text) else "md"


def text_tool(func):
    """A text tool takes a loaded TextDoc, or a path: then it saves a new version and returns its "path"."""
    @functools.wraps(func)
    def run(target, *args, **kwargs):
        if not isinstance(target, (str, Path)):
            return _guarded(func, target, *args, **kwargs)
        if kind_of(target) not in TEXT_KINDS:
            raise ValueError(f"{func.__name__} needs a .tex or .md file, got {target}")
        doc = load(target)
        changed = _guarded(func, doc, *args, **kwargs)
        return {**changed, "path": str(save(doc, target))}
    return run


def _guarded(func, doc, *args, **kwargs) -> dict:
    before = len(tex.dangerous(doc.text))
    old = doc.text
    result = func(doc, *args, **kwargs)
    if len(tex.dangerous(doc.text)) > before:
        doc.text = old
        raise ValueError("refused: the edit adds a command that runs programs or reads files outside the folder")
    return result


def _unique(doc, match: str) -> int:
    if not isinstance(match, str) or not match:
        raise ValueError("give a piece of the file's text (a number does not name a place in a text file)")
    count = doc.text.count(match)
    if count != 1:
        raise ValueError(f"{match[:60]!r} is in the file {count} times; give a longer piece that occurs once")
    return doc.text.index(match)


def _after_line(doc, after: str) -> int:
    """Index just past the end of the line (LaTeX: paragraph line) that contains `after`."""
    at = _unique(doc, after) + len(after)
    end = doc.text.find("\n", at)
    return len(doc.text) if end < 0 else end + 1


def _insert(doc, at: int, block: str) -> None:
    doc.text = doc.text[:at] + "\n" + block.strip("\n") + "\n\n" + doc.text[at:].lstrip("\n")


@text_tool
def edit_text(doc, match: str, text: str) -> dict:
    """Replace one exact piece of the file (it must occur once) with new text. Use it to fix formulas and typos."""
    at = _unique(doc, match)
    doc.text = doc.text[:at] + text + doc.text[at + len(match):]
    return {"changed": "text", "from": match[:80], "to": text[:80]}


@text_tool
def insert_after(doc, after: str, text: str) -> dict:
    """Insert raw text as a new paragraph after the line containing `after`."""
    _insert(doc, _after_line(doc, after), text)
    return {"changed": "inserted", "after": after[:60]}


@text_tool
def add_section(doc, title: str, body: str = "", level: int = 2, after: str | None = None) -> dict:
    """A new section (LaTeX \\section / \\subsection by level; Markdown # by level), after `after` or at the end."""
    if _kind(doc) == "tex":
        head = f"\\{_LEVEL_TEX.get(level, 'subsubsection')}{{{title}}}"
        end = doc.text.find("\\end{document}")
        default = len(doc.text) if end < 0 else end
    else:
        head, default = "#" * min(level, 6) + " " + title, len(doc.text)
    body = "\n\n".join(body) if isinstance(body, list) else body
    if after:
        try:
            section = tex.find_section(doc.text, after) if _kind(doc) == "tex" else None
            at = section["end"] if section else _after_line(doc, after)
        except ValueError:
            at = _after_line(doc, after)
    else:
        at = default
    _insert(doc, at, head + ("\n" + body if body else ""))
    return {"changed": "section", "title": title, "level": level}


@text_tool
def add_equation(doc, formula: str, after: str, label: str | None = None, display: bool = True) -> dict:
    """A display equation after the line containing `after` (LaTeX: equation with \\label; Markdown: $$...$$)."""
    found = math_check.check_text(f"$${formula}$$", "md")["problems"]
    if found:
        raise ValueError(f"the formula does not parse: {found[0]['error']}")
    if _kind(doc) == "tex":
        env = "equation" if label or display else "equation*"
        tag = "\\label{" + label + "}" if label else ""
        block = f"\\begin{{{env}}}{tag}\n  {formula}\n\\end{{{env}}}"
    else:
        block = f"$$\n{formula}\n$$"
    _insert(doc, _after_line(doc, after), block)
    return {"changed": "equation", "label": label or ""}


@text_tool
def add_package(doc, name: str, options: str = "") -> dict:
    """\\usepackage[options]{name} in the preamble, once. Packages that run programs are refused."""
    if _kind(doc) != "tex" or not _SAFE_PACKAGES.match(name) or len(options) > 80 or re.search(r"[{}\\\]]", options):
        raise ValueError(f"cannot add package {name!r} here")
    if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b" + re.escape(name) + r"\b", doc.text):
        return {"changed": "nothing", "package": name}
    at = doc.text.find("\\begin{document}")
    if at < 0:
        raise ValueError("no \\begin{document}: not a full LaTeX document")
    line = f"\\usepackage{f'[{options}]' if options else ''}{{{name}}}\n"
    doc.text = doc.text[:at] + line + doc.text[at:]
    return {"changed": "package", "package": name}


@text_tool
def add_table(doc, rows: list, after: str, caption: str | None = None, label: str | None = None) -> dict:
    """A table after the line containing `after`: LaTeX tabular (first row is the header) or a Markdown pipe table."""
    cells = [[str(v if v is not None else "") for v in row] for row in rows]
    width = max(len(r) for r in cells)
    cells = [r + [""] * (width - len(r)) for r in cells]
    if _kind(doc) == "tex":
        def esc(value):
            return re.sub(r"([&%$#_{}])", r"\\\1", value)
        body = " \\\\\n".join(" & ".join(esc(v) for v in r) for r in cells)
        head, rest = body.split(" \\\\\n", 1) if len(cells) > 1 else (body, "")
        block = (f"\\begin{{table}}[h]\n\\centering\n\\begin{{tabular}}{{{'l' * width}}}\n\\hline\n{head} \\\\\n\\hline\n"
                 + (f"{rest} \\\\\n\\hline\n" if rest else "") + "\\end{tabular}\n"
                 + (f"\\caption{{{caption}}}\n" if caption else "") + (f"\\label{{{label}}}\n" if label else "")
                 + "\\end{table}")
    else:
        lines = ["| " + " | ".join(v.replace("|", "\\|") for v in r) + " |" for r in cells]
        block = "\n".join([lines[0], "|" + "---|" * width, *lines[1:]])
    _insert(doc, _after_line(doc, after), block)
    return {"changed": "table", "rows": len(cells)}
