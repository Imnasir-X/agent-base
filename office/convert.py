"""Convert between Markdown, LaTeX, Word and PDF with pandoc. Equations become real Word equations (OMML), not images.

pandoc runs with --sandbox: a document cannot make it read other files or fetch anything. pandoc before 3.1.4 cannot
write .docx in the sandbox (it cannot read its own template there); then it runs without, but only after
outside_references finds no image, include or link target outside the document's folder or on the web.
The output is a new file next to the source (name.docx, name.v2.docx if taken), never over an existing file."""
import re
import shutil
import subprocess
from pathlib import Path

FROM = {".md": "markdown", ".tex": "latex", ".docx": "docx"}
TO = {"docx": ".docx", "md": ".md", "tex": ".tex", "pdf": ".pdf", "html": ".html"}
WRITER = {"docx": "docx", "md": "markdown", "tex": "latex", "pdf": "pdf", "html": "html"}


def available() -> bool:
    return bool(shutil.which("pandoc"))


_MD_TARGET = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)|^\s*\[[^\]]+\]:\s*<?(\S+?)>?\s*$|<img[^>]+src=[\"']([^\"']+)", re.M | re.I)
_TEX_TARGET = re.compile(r"\\(?:input|include|includegraphics|subfile|import|bibliography|addbibresource)\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}")


def outside_references(text: str, kind: str) -> list[str]:
    """Files or web addresses a conversion would read: anything not a plain relative path inside the folder."""
    rx = _TEX_TARGET if kind == "tex" else _MD_TARGET
    targets = [t for m in rx.finditer(text) for t in m.groups() if t]
    if kind == "md":
        targets += re.findall(r"\\(?:input|include)\s*\{([^}]+)\}", text)  # raw LaTeX inside Markdown
    bad = []
    for target in targets:
        for part in target.split(","):
            part = part.strip()
            if re.match(r"^(?:[a-z][a-z0-9+.-]*:|/|~|\\|[A-Za-z]:)", part, re.I) or ".." in part.replace("\\", "/").split("/"):
                bad.append(part)
    return bad


def _free(path: Path) -> Path:
    if not path.exists():
        return path
    number = 2
    while path.with_name(f"{path.stem}.v{number}{path.suffix}").exists():
        number += 1
    return path.with_name(f"{path.stem}.v{number}{path.suffix}")


def convert(source, to: str, out_dir=None, timeout: int = 120) -> dict:
    """{"ok", "path", "note"}. PDF goes through xelatex (Bangla and other scripts work when a font has them)."""
    source = Path(source)
    if source.suffix.lower() not in FROM or to not in TO:
        raise ValueError(f"cannot convert {source.suffix} to {to}")
    if not available():
        return {"ok": None, "path": None, "note": "pandoc is not installed"}
    if to == "pdf" and not shutil.which("xelatex"):
        return {"ok": None, "path": None, "note": "no xelatex for PDF output"}
    text, kind = source.read_text(encoding="utf-8") if source.suffix.lower() != ".docx" else "", source.suffix.lower()[1:]
    if kind == "tex":
        from office import tex
        refused = tex.dangerous(text)
        if refused:
            return {"ok": False, "path": None, "note": f"refused: {refused[0]}"}
    target = _free(Path(out_dir or source.parent) / (source.stem + TO[to]))
    command = ["pandoc", "--sandbox", "-f", FROM[source.suffix.lower()], "-t", WRITER[to], "-o", str(target)]
    if to == "pdf":
        command += ["--pdf-engine=xelatex"]
    if to in ("html",):
        command += ["--mathml", "--standalone"]
    try:
        run = _pandoc(command, source, timeout)
        if run.returncode != 0 and "Could not find data file" in run.stderr:  # pandoc < 3.1.4 with --sandbox
            outside = outside_references(text, kind) if kind in ("md", "tex") else ["a .docx source"]
            if outside:
                return {"ok": False, "path": None, "note": f"refused: reads outside the folder: {outside[:3]}"}
            run = _pandoc([c for c in command if c != "--sandbox"], source, timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "path": None, "note": f"timed out after {timeout}s"}
    if run.returncode != 0 or not target.exists():
        return {"ok": False, "path": None, "note": (run.stderr or f"exit {run.returncode}").strip()[:300]}
    return {"ok": True, "path": str(target), "note": run.stderr.strip()[:200]}


def _pandoc(command, source: Path, timeout: int):
    return subprocess.run([*command, str(source)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, stdin=subprocess.DEVNULL, cwd=source.parent)


def docx_equations(path) -> int:
    """How many real Word equations (OMML) a .docx holds."""
    import zipfile
    with zipfile.ZipFile(path) as package:
        return package.read("word/document.xml").decode("utf-8").count("<m:oMath>")
