"""Compile a .tex file safely, read its log, and draw its pages. TeX Live (latexmk) or tectonic; neither is required.

Safety: a document with a refused command (tex.dangerous) is never compiled. latexmk runs with -no-shell-escape,
openout_any/openin_any "p" (no writes or reads outside the work folder), a timeout, in a private temp folder that
holds a copy of the document's folder. The original folder is never written; the PDF is copied out on request."""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from office import tex

COPY = (".tex", ".bib", ".bst", ".cls", ".sty", ".png", ".jpg", ".jpeg", ".pdf", ".eps", ".svg")
MAX_COPY = 20_000_000
_ERROR = re.compile(r"^(?:\./)?([^:\n]+\.tex):(\d+): (.+)$|^! (.+)$", re.M)
_UNDEF_REF = re.compile(r"Reference `([^']+)' on page \d+ undefined")
_UNDEF_CITE = re.compile(r"Citation `([^']+)' on page \d+ undefined")
_PAGES = re.compile(r"Output written on .*?\((\d+) pages?")


def engine_for(text: str) -> str:
    """xelatex for fontspec, polyglossia or text outside Latin-1 (Bangla, for one); pdflatex otherwise."""
    if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*(?:fontspec|polyglossia|xeCJK|unicode-math)", text):
        return "xelatex"
    return "xelatex" if re.search(r"[^\x00-\xff]", tex.strip_comments(text)) else "pdflatex"


def available() -> str | None:
    """"latexmk", "tectonic" or None."""
    if shutil.which("latexmk") and shutil.which("pdflatex"):
        return "latexmk"
    return "tectonic" if shutil.which("tectonic") else None


def _copy_folder(source: Path, work: Path) -> None:
    total = 0
    for item in sorted(source.iterdir()):
        if item.is_file() and item.suffix.lower() in COPY and total + item.stat().st_size <= MAX_COPY:
            shutil.copy2(item, work / item.name)
            total += item.stat().st_size


def read_log(log: str) -> dict:
    errors = []
    for m in _ERROR.finditer(log):
        text = f"line {m.group(2)}: {m.group(3)}" if m.group(1) else m.group(4)
        if text not in errors:
            errors.append(text.strip())
    pages = _PAGES.findall(log)
    return {"errors": errors[:20], "undefined_refs": sorted(set(_UNDEF_REF.findall(log))),
            "undefined_cites": sorted(set(_UNDEF_CITE.findall(log))),
            "overfull": len(re.findall(r"^Overfull \\[hv]box", log, re.M)), "pages": int(pages[-1]) if pages else 0}


def _command(tool: str, engine: str, name: str) -> list[str]:
    if tool == "tectonic":
        return ["tectonic", "--keep-logs", "--outdir", "out", name]  # tectonic has no shell escape unless asked
    flag = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}[engine]
    return ["latexmk", flag, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error", "-no-shell-escape",
            "-outdir=out", name]


def compile_tex(path, timeout: int = 120, pdf_to: Path | None = None) -> dict:
    """{"ok", "engine", "errors", "undefined_refs", "undefined_cites", "overfull", "pages", "pdf", "note"}.
    ok None means it could not be checked (no TeX here, or a refused command)."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    base = {"ok": None, "engine": None, "errors": [], "undefined_refs": [], "undefined_cites": [], "overfull": 0,
            "pages": 0, "pdf": None, "note": ""}
    refused = tex.dangerous(text)
    if refused:
        return {**base, "ok": False, "errors": [f"refused, not compiled: {r}" for r in refused], "note": "refused"}
    tool = available()
    if not tool:
        return {**base, "note": "no TeX on this machine (install TeX Live or MiKTeX with latexmk, or tectonic)"}
    engine = engine_for(text)
    env = {**os.environ, "openout_any": "p", "openin_any": "p", "shell_escape": "f"}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        _copy_folder(path.parent, work)
        shutil.copy2(path, work / "main.tex")
        try:
            run = subprocess.run(_command(tool, engine, "main.tex"), cwd=work, env=env, capture_output=True,
                                 timeout=timeout, stdin=subprocess.DEVNULL)
            note = "" if run.returncode == 0 else f"exit {run.returncode}"
        except subprocess.TimeoutExpired:
            note = f"timed out after {timeout}s"
        logs = list((work / "out").glob("*.log")) if (work / "out").exists() else []
        found = read_log(logs[0].read_text(encoding="utf-8", errors="replace")) if logs else {}
        pdf = work / "out" / "main.pdf"
        ok = pdf.exists() and not note and not found.get("errors")
        result = {**base, **found, "ok": ok, "engine": engine if tool == "latexmk" else "tectonic", "note": note}
        if pdf.exists() and pdf_to is not None:
            pdf_to.mkdir(parents=True, exist_ok=True)
            result["pdf"] = str(shutil.copy2(pdf, pdf_to / (path.stem + ".pdf")))
        return result


def render(pdf, folder, dpi: int = 60, first: int = 1, last: int = 4) -> list[Path]:
    """PNG pages of a PDF with pdftoppm, for the agent (or the person) to look at."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if not shutil.which("pdftoppm"):
        return []
    prefix = folder / Path(pdf).stem
    subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-f", str(first), "-l", str(last), str(pdf), str(prefix)],
                   capture_output=True, timeout=60, check=False)
    return sorted(folder.glob(Path(pdf).stem + "*.png"))


def problems(path) -> list[str]:
    """Problems for verify: compile errors, undefined references and citations, structure, or why it was not checked."""
    text = Path(path).read_text(encoding="utf-8")
    found = [f"structure: {p}" for p in tex.environment_problems(text)]
    result = compile_tex(path)
    if result["ok"] is None:
        found += [f"not compiled: {result['note']}"] + [f"undefined reference: {r}" for r in tex.undefined_refs(text)]
        return found
    found += [f"compile: {e}" for e in result["errors"]] + ([f"compile: {result['note']}"] if result["note"] else [])
    found += [f"undefined reference: {r}" for r in result["undefined_refs"]]
    return found + [f"undefined citation: {c}" for c in result["undefined_cites"]]
