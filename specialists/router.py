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

from specialists.names import DICTATED, EXT, KINDS, PATH, file_names, mask  # noqa: F401

_EDIT = r"(?:put|write|enter|add|record|save|copy|paste|update|fill|note|insert|set)"
_GIVE = r"(?:e-?mail|mail|send|share|upload|attach|forward|post|publish)"
_THING = r"(?!\s+(?:address|marketing|list|template|campaign|price|office|column|header|heading|section|name|id|cost)\b(?!\.\w))"
_SPLIT = re.compile(rf"(?<=[.!?])\s+(?:and\s+)?then\s+|,?\s+(?:and\s+)?(?:then|after that|afterwards)\s+|\s*;\s+(?:then\s+)?|"
                    rf",?\s+and\s+(?={_EDIT}\b[^.]*?\.(?:{EXT})\b)|(?:,?\s+and|(?<=[.!?]))\s+(?={_GIVE}\b{_THING})|"
                    rf"\s*(?:\u09a4\u09be\u09b0\s?\u09aa\u09b0|\u098f\u09b0\s?\u09aa\u09b0)\s*", re.I)
_SEND = re.compile(rf"(?:^|\b(?:and|then|to|please|you|now|,)\s+)(?:please\s+)?(?:attach|upload|send|e-?mail|share|forward|mail|apply (?:for|to|at|with))\b{_THING}|\u09aa\u09be\u09a0\u09be", re.I)
_WORK = re.compile(r"^(?:please\s+)?(?:make|fix|format|change|correct|rename|replace|delete|remove|sort|highlight|summari[sz]e|convert|translate|" + _EDIT[3:-1] + r")\b", re.I)
_CARRY = re.compile(rf"^(?:put|add|insert|copy|paste)\s+(?:the\s+|my\s+)?\S+\.(?:{EXT})\s+(?:in|into|to|on)\b", re.I)  # a file goes to a site
_PART = re.compile(r"\b(?:bold|italic|header|heading|sheet|column|row|cell|chart|slide|paragraph|table|font|formula|totals?|title|typos?|[A-Z]{1,2}\d{1,4})\b")
_WEB = re.compile(r"\b(?:on|in|from|of .{1,40} on)\s+(?:the\s+)?(?:github|gitlab|google|web|internet|website)\b", re.I)
_SOCIAL = re.compile(r"\b(?:(?:post|posts|posting|publish|tweet)(?!\s*(?:office|code|graduate|box))|comments?|caption|followers?|my page|timeline|feed)\b|"
                     r"\u09aa\u09c7\u099c\u09c7|\u09aa\u09cb\u09b8\u09cd\u099f \u0995\u09b0", re.I)
_JOB_POST = re.compile(r"\bjob post(?:s|ing|ings)?\b|\bchicken feed\b", re.I)


@dataclass
class Leg:
    specialist: str
    task: str
    why: str
    files: list[str] = field(default_factory=list)  # names inside the files folder, office legs only
    problem: str = ""  # set when the leg cannot run: a path, a missing file


def spans(task: str) -> list[tuple[int, int]]:
    """(start, end) of each clause in task. Nothing after a dictation colon ("with:", "saying:") is split."""
    masked, _ = mask(task)
    stop = DICTATED.search(masked)
    head = masked[:stop.start()] if stop else masked
    out, start = [], 0
    for cut in _SPLIT.finditer(head):
        out.append((start, cut.start()))
        start = cut.end()
    out.append((start, len(task)))
    return [(a, b) for a, b in out if task[a:b].strip(" ,.;")]


def clauses(task: str) -> list[str]:
    return [task[a:b].strip(" ,") for a, b in spans(task)] or [task.strip()]


def _owner(clause: str, social_start: bool, known=(), before: str = "") -> tuple[str, str]:
    """before: who did the part before this one. "... then make the header bold" stays with the file's specialist."""
    masked, _ = mask(clause)
    clause_start = masked.strip()
    if PATH.search(masked) and not _WEB.search(masked) and "://" not in masked:
        return "office", "names a file by a path"
    names, works = file_names(clause, known), bool(_WORK.match(clause_start)) and not _CARRY.match(clause_start)
    if names and "://" not in masked and (works or not (_SEND.search(clause_start) or _WEB.search(masked))):
        return "office", "works on " + ", ".join(names)
    if before == "office" and works and _PART.search(masked) and not _WEB.search(masked):
        return "office", "goes on with the file"
    if social_start or _SOCIAL.search(_JOB_POST.sub(" ", masked)) or (before == "social" and re.match(r"(?:reply|answer)\b", clause_start, re.I)):
        return "social", "is about your social page"
    return "browser", "works on a website"


def route(task: str, files_dir=None, start_url: str = "") -> list[Leg]:
    """Legs in order. A leg's task is the person's own words, exactly as typed: neighbouring clauses of the same
    specialist become one leg over the original span, so dictated text is never rewritten."""
    task = task.strip()
    social_start = "/social" in (start_url or "")
    known = [p.name for p in Path(files_dir).iterdir() if p.suffix[1:].lower() in KINDS] if files_dir and Path(files_dir).is_dir() else []
    legs: list[tuple[Leg, int]] = []  # with the start of each leg's span
    for a, b in spans(task) or [(0, len(task))]:
        who, why = _owner(task[a:b], social_start, known, legs[-1][0].specialist if legs else "")
        if legs and legs[-1][0].specialist == who:
            legs[-1][0].task = task[legs[-1][1]:b].strip(" ,")
            continue
        legs.append((Leg(who, task[a:b].strip(" ,"), why), a))
    out = [leg for leg, _ in legs]
    for leg in out:
        if leg.specialist == "office":
            _check_files(leg, files_dir, known)
    return out


def _check_files(leg: Leg, files_dir, known=()) -> None:
    masked, _ = mask(leg.task)
    if PATH.search(masked):
        leg.problem = "Name the file without a folder: I only work on files in your files folder."
        return
    leg.files = file_names(leg.task, known)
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
