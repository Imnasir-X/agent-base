"""Loading, versioned saving and macro removal. The original file is never written; macros are dropped, never run."""
import functools
import hashlib
import io
import re
import zipfile
from pathlib import Path

import docx
import openpyxl
import pptx

KINDS = {".docx": "docx", ".docm": "docx", ".xlsx": "xlsx", ".xlsm": "xlsx", ".pptx": "pptx", ".pptm": "pptx",
         ".tex": "tex", ".md": "md"}
TEXT_KINDS = ("tex", "md")


class TextDoc:
    """A LaTeX or Markdown file held as text; saved like the others (a new version, never in place)."""

    def __init__(self, text: str):
        self.text = text

    def save(self, handle) -> None:
        handle.write(self.text.encode("utf-8"))
_VERSION = re.compile(r"\.v(\d+)$")
_MACRO_PART = re.compile(r"(^|/)(vbaProject[^/]*\.bin|vbaData\.xml|vbaProjectSignature[^/]*\.bin)$|(^|/)activeX/", re.I)


def kind_of(path) -> str:
    suffix = Path(path).suffix.lower()
    if suffix not in KINDS:
        raise ValueError(f"not an office file this tool handles: {path}")
    return KINDS[suffix]


def _split(path) -> tuple[Path, str, int, str]:
    """(folder, stem without .vN, N or 1, macro-free suffix)."""
    path = Path(path)
    found = _VERSION.search(path.stem)
    stem = path.stem[:found.start()] if found else path.stem
    return path.parent, stem, int(found.group(1)) if found else 1, "." + kind_of(path)


def versions(path) -> list[Path]:
    """Existing versions (v2 and up) of this file, oldest first."""
    folder, stem, _, suffix = _split(path)
    found = []
    for other in folder.iterdir():
        match = _VERSION.search(other.stem)
        if match and other.suffix.lower() == suffix and other.stem[:match.start()] == stem:
            found.append((int(match.group(1)), other))
    return [p for _, p in sorted(found)]


def next_version(path) -> Path:
    """name.docx -> name.v2.docx, name.v2.docx -> name.v3.docx; always a path that does not exist yet."""
    folder, stem, number, suffix = _split(path)
    taken = [int(_VERSION.search(p.stem).group(1)) for p in versions(path)]
    return folder / f"{stem}.v{max([number, *taken]) + 1}{suffix}"


def file_hash(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def without_macros(path) -> io.BytesIO:
    """The package bytes with every VBA/ActiveX part removed and the main content type made macro-free."""
    out = io.BytesIO()
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            if _MACRO_PART.search(info.filename):
                continue
            data = src.read(info)
            if info.filename == "[Content_Types].xml" or info.filename.endswith(".rels"):
                data = _clean_xml(data.decode("utf-8")).encode("utf-8")
            dst.writestr(info, data)
    out.seek(0)
    return out


def _clean_xml(text: str) -> str:
    text = re.sub(r"<(Override|Relationship)\b[^>]*(vbaProject|vbaData|activeX)[^>]*/>", "", text)
    text = text.replace("application/vnd.ms-word.document.macroEnabled.main+xml",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml")
    text = text.replace("application/vnd.ms-excel.sheet.macroEnabled.main+xml",
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml")
    return text.replace("application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml",
                        "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml")


def load(path, data_only: bool = False):
    """A python-docx Document, openpyxl Workbook or python-pptx Presentation, with macros left out."""
    kind = kind_of(path)
    if kind in TEXT_KINDS:
        return TextDoc(Path(path).read_text(encoding="utf-8"))
    clean = without_macros(path)
    if kind == "docx":
        return docx.Document(clean)
    if kind == "pptx":
        return pptx.Presentation(clean)
    return openpyxl.load_workbook(clean, keep_vba=False, data_only=data_only, keep_links=False)


def save(doc, original) -> Path:
    """Write the loaded document as the next version of `original`."""
    target = next_version(original)
    with open(target, "xb") as handle:  # "x": never replace a file
        doc.save(handle)
    return target


def tool(kind: str):
    """A tool works on a loaded document, or on a path: then it saves a new version and returns its "path"."""
    def wrap(func):
        @functools.wraps(func)
        def run(target, *args, **kwargs):
            if not isinstance(target, (str, Path)):
                return func(target, *args, **kwargs)
            if kind_of(target) != kind:
                raise ValueError(f"{func.__name__} needs a {kind} file, got {target}")
            doc = load(target)
            changed = func(doc, *args, **kwargs)
            return {**changed, "path": str(save(doc, target))}
        return run
    return wrap
