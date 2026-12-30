"""The files a clause names, in the person's own words.

A quote that is exactly a file name is a name; other quoted text is dictated, and names inside it are not files to open.
known: the names in the files folder. One that stands in the clause wins, with its spaces and brackets ("Q3 report.docx",
"plan (2).xlsx"), whatever capitals the person typed.
"""
import re

KINDS = ("docx", "xlsx", "pptx", "tex", "md")
EXT = "|".join(KINDS)
QUOTE = re.compile(r"\"[^\"]*\"|“[^”]*”|(?<!\w)'(?:[^']|(?<=\w)'(?=\w)){2,}'(?!\w)")
_FILE = re.compile(rf"\"([^\"/\\]+?\.(?:{EXT}))\"|“([^”/\\]+?\.(?:{EXT}))”|'([^'/\\]+?\.(?:{EXT}))'|"
                   rf"(?<![\w/\\.~-])([\w\u0980-\u09ff-][\w\u0980-\u09ff.-]*(?: ?\(\d+\))?\.(?:{EXT}))\b", re.I)
PATH = re.compile(rf"(?:[\w.~-]*[/\\])+[\w .-]*\.(?:{EXT})\b|\b[a-z]:[\w .-]*\.(?:{EXT})\b", re.I)
DICTATED = re.compile(r"\b(?:with|saying|says|reads|text|message|caption)\s*:", re.I)


def mask(text: str) -> tuple[str, list[str]]:
    """Quoted text blanked out at the same length, so a "then" or a file name inside dictated words splits nothing
    and every position still points into the original."""
    quotes = [m.group(0) for m in QUOTE.finditer(text)]
    return QUOTE.sub(lambda m: "\x00" * len(m.group(0)), text), quotes


def _named(quote: str) -> str:
    found = _FILE.fullmatch(quote)
    name = found and next((g for g in found.groups()[:3] if g), "")
    return name if name and len(name.split()) <= 5 and not re.search(r"[,;:!?]|\.\s", name) else ""  # a name, not a sentence


def file_names(clause: str, known=()) -> list[str]:
    masked, quotes = mask(clause)
    colon = DICTATED.search(masked)
    if colon and _FILE.search(masked[:colon.start()]):
        masked = masked[:colon.start()]  # "add to notes.md with: see plan.xlsx"
    elif colon and re.match(r"\s*(?:reply|send|tell|post|message|answer|comment|email)\b", masked, re.I):
        masked = masked[:colon.start()]
    names = []
    for name in sorted(known, key=len, reverse=True):
        at = re.search(rf"(?<![\w/\\.~-]){re.escape(name)}(?![\w])", masked, re.I)
        if at:
            names.append((at.start(), name))
            masked = masked[:at.start()] + "\x00" * len(name) + masked[at.end():]
    names += [(m.start(), m.group(4)) for m in _FILE.finditer(masked) if m.group(4)]
    real = {name.lower(): name for name in known}
    found = [name for _, name in sorted(names)] + [real.get(n.lower(), n) for q in quotes if (n := _named(q))]
    return list(dict.fromkeys(found))
