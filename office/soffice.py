"""LibreOffice headless: recalculation and page images. Each run gets its own profile (parallel safe),
with macros off, links never updated and formulas always recalculated."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from office.files import kind_of, without_macros

TIMEOUT = 90
_ITEM = '<item oor:path="/org.openoffice.Office.{path}"><prop oor:name="{name}" oor:op="fuse"><value>{value}</value></prop></item>'
_SETTINGS = [
    ("Calc/Formula/Load", "OOXMLRecalcMode", 0),
    ("Calc/Formula/Load", "ODFRecalcMode", 0),
    ("Calc/Content/Update", "Link", 1),
    ("Common/Security/Scripting", "MacroSecurityLevel", 3),
    ("Common/Security/Scripting", "DisableMacrosExecution", "true"),
    ("Common/Security/Scripting", "BlockUntrustedRefererLinks", "true"),
]


# LibreOffice's installer does not put soffice on PATH on Windows or macOS: look where it installs too
_PLACES = (r"C:\Program Files\LibreOffice\program\soffice.exe", r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
           "/Applications/LibreOffice.app/Contents/MacOS/soffice")


def binary() -> str | None:
    return shutil.which("soffice") or next((place for place in _PLACES if Path(place).is_file()), None)


def available() -> bool:
    return binary() is not None


def _convert(path, target: str, work: Path) -> Path:
    """Convert a macro-free copy of `path` inside `work`; returns the produced file."""
    if not available():
        raise RuntimeError("LibreOffice (soffice) is not installed")
    profile = work / "profile" / "user"
    profile.mkdir(parents=True)
    items = "".join(_ITEM.format(path=p, name=n, value=v) for p, n, v in _SETTINGS)
    (profile / "registrymodifications.xcu").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><oor:items xmlns:oor="http://openoffice.org/2001/registry">'
        f"{items}</oor:items>", encoding="utf-8")
    source = work / f"input.{kind_of(path)}"
    source.write_bytes(without_macros(path).getvalue())
    out = work / "out"
    subprocess.run([binary(), f"-env:UserInstallation={(work / 'profile').as_uri()}", "--headless", "--norestore",
                    "--convert-to", target, "--outdir", str(out), str(source)],
                   check=True, capture_output=True, timeout=TIMEOUT)
    result = out / f"input.{target}"
    if not result.exists():
        raise RuntimeError(f"soffice could not convert {path} to {target}")
    return result


def recalculated(path, out_dir) -> Path:
    """A copy of the workbook with every formula's value computed, written into `out_dir`."""
    with tempfile.TemporaryDirectory() as tmp:
        return Path(shutil.copy(_convert(path, "xlsx", Path(tmp)), Path(out_dir) / "recalculated.xlsx"))


def render(path, out_dir, dpi: int = 60) -> list[Path]:
    """Page images of the file: PDF through soffice, then pdftoppm (without it, only the first page)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(path).stem
    for old in out_dir.glob(f"{stem}-*.png"):
        old.unlink()
    with tempfile.TemporaryDirectory() as tmp:
        if shutil.which("pdftoppm"):
            pdf = _convert(path, "pdf", Path(tmp))
            subprocess.run(["pdftoppm", "-png", "-r", str(dpi), str(pdf), str(out_dir / stem)],
                           check=True, capture_output=True, timeout=TIMEOUT)
        else:
            shutil.copy(_convert(path, "png", Path(tmp)), out_dir / f"{stem}-1.png")
    return sorted(out_dir.glob(f"{stem}-*.png"))
