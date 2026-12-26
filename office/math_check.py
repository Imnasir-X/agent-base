"""Check every formula in a .tex or .md file. KaTeX (node) when it is installed, else a structural check.

KaTeX finds what a web page or a Markdown preview would fail to show. The structural check is weaker but always runs:
unbalanced braces, \\left without \\right, \\begin without \\end, an empty \\frac argument."""
import json
import re
import shutil
import subprocess
from pathlib import Path

from office import tex

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "katex" / "check.js"
_MACRO = re.compile(r"\\(?:newcommand|renewcommand|DeclareMathOperator)\*?\s*\{?\\([A-Za-z]+)\}?\s*(?:\[(\d)\])?\s*\{")
_TEXT_ONLY = ("\\label", "\\nonumber", "\\notag", "\\tag")


def katex_ready() -> bool:
    return bool(shutil.which("node")) and (SCRIPT.parent / "node_modules" / "katex").exists()


def macros(text: str) -> dict:
    """\\newcommand and \\DeclareMathOperator definitions, so KaTeX knows the document's own commands."""
    found = {}
    for m in _MACRO.finditer(tex.strip_comments(text)):
        close = tex._group(text, m.end() - 1)  # noqa: SLF001  (same package)
        body = text[m.end():close - 1]
        found["\\" + m.group(1)] = f"\\operatorname{{{body}}}" if "DeclareMathOperator" in m.group(0) else body
    return found


def structural(formula: str) -> str:
    """'' when it looks well formed, else what is wrong."""
    body = re.sub(r"\\[{}]|\\\\", "", formula)
    depth = 0
    for char in body:
        depth += {"{": 1, "}": -1}.get(char, 0)
        if depth < 0:
            return "a } closes nothing"
    if depth:
        return f"{depth} unclosed {{"
    lefts, rights = len(re.findall(r"\\left\b", body)), len(re.findall(r"\\right\b", body))
    if lefts != rights:
        return f"\\left and \\right do not pair ({lefts} vs {rights})"
    begins, ends = re.findall(r"\\begin\{([^}]+)\}", body), re.findall(r"\\end\{([^}]+)\}", body)
    if sorted(begins) != sorted(ends):
        return "\\begin and \\end do not pair"
    if re.search(r"\\[dt]?frac\s*\{\s*\}", body):
        return "\\frac with an empty argument"
    return ""


def _for_katex(span: dict) -> str:
    formula = span["tex"]
    for command in _TEXT_ONLY:  # KaTeX handles \tag; labels and \nonumber mean nothing to it
        if command != "\\tag":
            formula = re.sub(re.escape(command) + r"(\{[^}]*\})?", "", formula)
    return formula


def _katex(spans: list[dict], defined: dict) -> list[dict]:
    payload = json.dumps([{"tex": _for_katex(s), "display": s["display"], "macros": defined} for s in spans])
    run = subprocess.run(["node", str(SCRIPT)], input=payload, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=60, check=False)  # not the Windows code page: math is Unicode
    if run.returncode != 0:
        raise RuntimeError(run.stderr.strip()[:300] or "katex check failed")
    return json.loads(run.stdout)


def check_text(text: str, kind: str = "tex") -> dict:
    """{"checked_by", "formulas", "problems": [{"line", "tex", "error"}]}."""
    spans = tex.math_spans(text, kind)
    defined = macros(text) if kind == "tex" else {}
    by = "katex" if katex_ready() and spans else "structure"
    try:
        results = _katex(spans, defined) if by == "katex" else []
    except (RuntimeError, OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        by, results = "structure", []
    if by == "structure":
        results = [{"ok": not structural(s["tex"]), "error": structural(s["tex"])} for s in spans]
    problems = [{"line": s["line"], "tex": s["tex"][:120], "error": r["error"][:200]}
                for s, r in zip(spans, results) if not r["ok"]]
    return {"checked_by": by, "formulas": len(spans), "problems": problems}


def check_file(path) -> dict:
    path = Path(path)
    return check_text(path.read_text(encoding="utf-8"), "md" if path.suffix.lower() == ".md" else "tex")


def problems(path) -> list[str]:
    found = check_file(path)
    return [f"math line {p['line']}: {p['error']} in {p['tex']!r}" for p in found["problems"]]
