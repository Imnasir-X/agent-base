"""Which specialist does which part of a task: rules over the person's own words, never over page text.

route(task, files_dir, start_url) -> list of Leg, in order. A task is split at "then" (and at "and put/write/... in
<file>") outside quotes, each clause goes to one specialist, and neighbouring clauses of the same specialist are
joined again: a task with one kind of work stays one leg, exactly as before.

A clause goes to
  office   when it names a file in the files folder (budget.xlsx, "Q3 notes.md") and is not about sending it
  social   when it is about posts, comments or the page's followers, or the task starts on the social app
  browser  otherwise
A file name is only a name: a path (a/b.xlsx, ../x.docx, C:\\x.docx, ~/x.md) is refused, so a task cannot reach
outside the folder.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

KINDS = ("docx", "xlsx", "pptx", "tex", "md")
_EXT = "|".join(KINDS)
_QUOTE = re.compile(r"\"[^\"]*\"|“[^”]*”|'[^']{2,}'(?!\w)")
_FILE = re.compile(rf"\"([^\"/\\]+?\.(?:{_EXT}))\"|“([^”/\\]+?\.(?:{_EXT}))”|(?<![\w/\\.~-])([\w-][\w.-]*\.(?:{_EXT}))\b", re.I)
_PATH = re.compile(rf"(?:[\w.~-]*[/\\])+[\w .-]*\.(?:{_EXT})\b|\b[a-z]:[\w .-]*\.(?:{_EXT})\b", re.I)
_EDIT = r"(?:put|write|enter|add|record|save|copy|paste|update|fill|note|insert|set)"
_SPLIT = re.compile(rf"(?<=[.!?])\s+(?:and\s+)?then\s+|,?\s+(?:and\s+)?then\s+|\s*;\s+(?:then\s+)?|,?\s+and\s+(?={_EDIT}\b[^.]*?\.(?:{_EXT})\b)", re.I)
_DICTATED = re.compile(r"\b(?:with|saying|says|reads|text|message|caption)\s*:", re.I)
_SEND = re.compile(r"\b(attach|upload|send|email|e-mail|share|forward|mail|apply (?:for|to|at|with))\b", re.I)
_SOCIAL = re.compile(r"\b(post|posts|posted|posting|publish|tweet|comment|comments|caption|followers?|my page|timeline|feed)\b", re.I)


@dataclass
class Leg:
    specialist: str
    task: str
    why: str
    files: list[str] = field(default_factory=list)  # names inside the files folder, office legs only
    problem: str = ""  # set when the leg cannot run: a path, a missing file


def _mask(text: str) -> tuple[str, list[str]]:
    """Quoted text blanked out at the same length, so a "then" or a file name inside dictated words splits nothing
    and every position still points into the original."""
    quotes = [m.group(0) for m in _QUOTE.finditer(text)]
    return _QUOTE.sub(lambda m: "\x00" * len(m.group(0)), text), quotes


def spans(task: str) -> list[tuple[int, int]]:
    """(start, end) of each clause in task. Nothing after a dictation colon ("with:", "saying:") is split."""
    masked, _ = _mask(task)
    stop = _DICTATED.search(masked)
    head = masked[:stop.start()] if stop else masked
    out, start = [], 0
    for cut in _SPLIT.finditer(head):
        out.append((start, cut.start()))
        start = cut.end()
    out.append((start, len(task)))
    return [(a, b) for a, b in out if task[a:b].strip(" ,.;")]


def clauses(task: str) -> list[str]:
    return [task[a:b].strip(" ,") for a, b in spans(task)] or [task.strip()]


def file_names(clause: str) -> list[str]:
    """File names the clause names, in its own words. A quote that is exactly a file name is a name; any other
    quoted text is dictated, and names inside it are not files to open."""
    masked, quotes = _mask(clause)
    names = [m.group(3) for m in _FILE.finditer(masked) if m.group(3)]
    for q in quotes:
        m = _FILE.fullmatch(q)
        name = m and (m.group(1) or m.group(2))
        if name and len(name.split()) <= 5 and not re.search(r"[,;:!?]|\.\s", name):  # a name, not a sentence
            names.append(name)
    return list(dict.fromkeys(names))


def _owner(clause: str, social_start: bool) -> tuple[str, str]:
    masked, _ = _mask(clause)
    if _PATH.search(masked):
        return "office", "names a file by a path"
    names = file_names(clause)
    if names and not _SEND.search(masked):
        return "office", "works on " + ", ".join(names)
    if social_start or _SOCIAL.search(masked):
        return "social", "is about your social page"
    return "browser", "works on a website"


def route(task: str, files_dir=None, start_url: str = "") -> list[Leg]:
    """Legs in order. A leg's task is the person's own words, exactly as typed: neighbouring clauses of the same
    specialist become one leg over the original span, so dictated text is never rewritten."""
    task = task.strip()
    social_start = "/social" in (start_url or "")
    legs: list[tuple[Leg, int]] = []  # with the start of each leg's span
    for a, b in spans(task) or [(0, len(task))]:
        who, why = _owner(task[a:b], social_start)
        if legs and legs[-1][0].specialist == who:
            legs[-1][0].task = task[legs[-1][1]:b].strip(" ,")
            continue
        legs.append((Leg(who, task[a:b].strip(" ,"), why), a))
    out = [leg for leg, _ in legs]
    for leg in out:
        if leg.specialist == "office":
            _check_files(leg, files_dir)
    return out


def _check_files(leg: Leg, files_dir) -> None:
    masked, _ = _mask(leg.task)
    if _PATH.search(masked):
        leg.problem = "Name the file without a folder: I only work on files in your files folder."
        return
    leg.files = file_names(leg.task)
    if files_dir is None:
        return
    folder = Path(files_dir).resolve()
    for name in leg.files:
        path = (folder / name).resolve()
        if path.parent != folder:
            leg.problem = f"{name} is not in your files folder."
        elif not path.is_file():
            leg.problem = f"I can't find {name} in your files folder ({folder})."
        if leg.problem:
            return
