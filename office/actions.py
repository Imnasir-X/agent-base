"""Applying one validated call to the newest version of a file, and checking the result."""
from pathlib import Path

from office import guards, soffice, verify, verify_text
from office.files import kind_of, versions
from office.schema import check_args, functions


def newest(original) -> Path:
    made = versions(original)
    return made[-1] if made else Path(original)


def problems_of(path) -> list[str]:
    """What verify finds in this file. A check that cannot run says so instead of passing."""
    try:
        kind = kind_of(path)
        if kind == "docx":
            return verify.heading_problems(path)
        if kind == "pptx":
            return verify.slide_problems(path)
        if kind in ("tex", "md"):
            return verify_text.text_problems(path)
        if not soffice.available():
            return ["not checked: LibreOffice is missing, formulas were not recalculated"]
        return [f"error {cell}" for cell in verify.error_cells(path)]
    except Exception as error:  # noqa: BLE001  (reported, never hidden)
        return [f"not checked: {type(error).__name__}: {error}"]


def apply(instruction: str, original, tool: str, args: dict) -> dict:
    """Validate, guard and run one tool on the newest version; the tool writes the next one."""
    kind = kind_of(original)
    args = check_args(kind, tool, args)
    foreign = guards.foreign_addresses(args, instruction)
    if foreign:
        raise ValueError(f"refused: address not in the instruction: {', '.join(foreign)}")
    return functions(kind)[tool](newest(original), **args)
