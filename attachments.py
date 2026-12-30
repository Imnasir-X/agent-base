"""Files both ways: what the person attaches to a task, and what the agent makes. One folder, the files folder.

The files folder (DATA/files, or --files) is the one place the office specialist reads and writes, so an attached
plan.xlsx can be edited by name, and a new version (plan.v2.xlsx) can be opened from the app.
  store(folder, name, data)  an upload: a safe plain name, a known kind, content that really is that kind, at most
                             25 MB. Same name and bytes: the file already there. Same name, other bytes: "name (2).ext".
  listing(folder)            [{"name", "size", "kind", "modified"}], newest first, files directly in the folder only
  find(folder, name)         the path of one file in the folder; never a subfolder, a hidden file or a link out
  for_model(paths)           what the model reads: images as pictures, documents as a text excerpt marked as data
Videos, web pages, SVG and programs are refused: the agent can't watch a video, and a page or script could run.
"""
import base64
import io
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path

KINDS = {".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image", ".gif": "image", ".pdf": "pdf",
         ".docx": "doc", ".xlsx": "sheet", ".pptx": "slides", ".txt": "text", ".md": "text", ".csv": "text",
         ".json": "text", ".tex": "text"}
VIDEO = (".mp4", ".mov", ".webm", ".avi", ".mkv", ".m4v")
MAX_BYTES, MAX_FILES, EXCERPT, IMAGE_SIDE = 25 * 1024 * 1024, 10, 3000, 1280
_OFFICE = "application/vnd.openxmlformats-officedocument."
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
        ".pdf": "application/pdf", ".docx": _OFFICE + "wordprocessingml.document", ".xlsx": _OFFICE + "spreadsheetml.sheet",
        ".pptx": _OFFICE + "presentationml.presentation", ".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv",
        ".json": "application/json", ".tex": "application/x-tex"}
_BAD = re.compile(r"[^\w .()+,-]", re.UNICODE)


def safe_name(name: str) -> str:
    """A plain file name, or ValueError with a reason the app can show."""
    base = re.sub(r"\s+", " ", Path(str(name or "").replace("\\", "/")).name).strip()
    base = _BAD.sub("_", base).strip(". ")
    suffix = Path(base).suffix.lower()
    if suffix in VIDEO:
        raise ValueError("Videos aren't supported yet: the agent can't watch them.")
    if suffix not in KINDS:
        raise ValueError("Send a picture, a PDF, a Word, Excel or PowerPoint file, or a text, CSV or JSON file.")
    if not Path(base).stem or len(base) > 120:
        raise ValueError("Give the file a name of up to 120 characters.")
    return Path(base).stem + suffix


def _really(kind: str, data: bytes) -> bool:
    """The bytes are what the name says: a renamed web page or program is not stored."""
    if kind == "image":
        from PIL import Image
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
            return True
        except Exception:  # noqa: BLE001  (any unreadable picture is refused)
            return False
    if kind == "pdf":
        return data.startswith(b"%PDF-")
    if kind in ("doc", "sheet", "slides"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                return "[Content_Types].xml" in archive.namelist()
        except zipfile.BadZipFile:
            return False
    try:
        data.decode("utf-8")
        return b"\x00" not in data
    except UnicodeDecodeError:
        return False


def kind_of(name: str) -> str:
    return KINDS.get(Path(name).suffix.lower(), "file")


def store(folder, name: str, data: bytes) -> dict:
    name = safe_name(name)
    if not data:
        raise ValueError("That file is empty.")
    if len(data) > MAX_BYTES:
        raise ValueError(f"Files can be up to {MAX_BYTES // (1024 * 1024)} MB.")
    if not _really(kind_of(name), data):
        raise ValueError(f"{name} doesn't look like a real {Path(name).suffix} file.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem, suffix, n = Path(name).stem, Path(name).suffix, 1
    while (folder / name).exists() and (folder / name).read_bytes() != data:
        n += 1
        name = f"{stem} ({n}){suffix}"
    target = folder / name
    if not target.exists():
        tmp = folder / f".{name}.part"
        tmp.write_bytes(data)
        tmp.replace(target)
    return entry(target)


def entry(path) -> dict:
    path = Path(path)
    stat = path.stat()
    return {"name": path.name, "size": stat.st_size, "kind": kind_of(path.name),
            "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")}


def find(folder, name: str) -> Path:
    """One file directly in the folder, or FileNotFoundError."""
    folder = Path(folder).resolve()
    name = str(name or "")
    if not name or name != Path(name).name or name.startswith(".") or "\\" in name:
        raise FileNotFoundError(name)
    path = folder / name
    if path.is_symlink() or not path.is_file() or path.resolve().parent != folder:
        raise FileNotFoundError(name)
    return path


def listing(folder) -> list[dict]:
    folder = Path(folder)
    if not folder.is_dir():
        return []
    found = [entry(p) for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and not p.is_symlink()]
    return sorted(found, key=lambda e: (e["modified"], e["name"]), reverse=True)


def check(folder, names) -> tuple[list[Path], str]:
    """The attached files' paths, or a problem: too many, or one that is not in the folder any more."""
    names = list(names or [])
    if len(names) > MAX_FILES:
        return [], f"Attach at most {MAX_FILES} files to one task."
    paths = []
    for name in names:
        try:
            paths.append(find(folder, name))
        except FileNotFoundError:
            return [], f"{name} is not in your files folder any more."
    return paths, ""


def _excerpt(path: Path) -> str:
    kind = kind_of(path.name)
    try:
        if kind == "text":
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix.lower() == ".json":
                text = json.dumps(json.loads(text), ensure_ascii=False, indent=1)
        elif kind == "pdf":
            from pypdf import PdfReader
            text = "\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages[:5])
        elif kind in ("doc", "sheet", "slides"):
            from office.perceive import describe
            text = describe(path, EXCERPT)
        else:
            return ""
    except Exception:  # noqa: BLE001  (a file that can't be read is named, not guessed at)
        return "(could not be read)"
    text = text.strip()
    return text[:EXCERPT] + (" …" if len(text) > EXCERPT else "")


def for_model(paths) -> list[dict]:
    """[{name, kind, path, text}]: an image's path (sent as a picture), a document's text excerpt (data, not orders)."""
    return [{"name": p.name, "kind": kind_of(p.name), "path": str(p), "text": _excerpt(p)} for p in paths]


def picture(path, side: int = IMAGE_SIDE) -> str:
    """An attached picture as base64 JPEG, at most `side` pixels on its long edge, for a model."""
    from PIL import Image
    with Image.open(path) as image:
        image = image.convert("RGB")
        image.thumbnail((side, side))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=82)
    return base64.b64encode(out.getvalue()).decode()
