"""Word recipes: heading styles, new sections and sentences, tables."""
import re

from office import verify
from office.files import load
from office.rules_words import QUOTE, capital, has, said

_ROLE = r"\s+(?:the |a |an )?(title|main heading|sub-?heading|heading (\d))"


def _headings(instruction, path, doc) -> list:
    roles = []
    for match in re.finditer(QUOTE.pattern + _ROLE, instruction, re.I):
        text, role = match[1], match[2].lower()
        if role == "title":
            roles.append(("apply_style", {"match": text, "style": "Title"}))
        else:
            level = int(match[3]) if match[3] else (2 if role.startswith("sub") else 1)
            roles.append(("set_heading", {"match": text, "level": level}))
    if roles:
        return roles
    asked = re.search(r"\bheading ?(\d)\b", instruction, re.I)
    level = int(asked[1]) if asked else 1
    named = [p.text.strip() for p in doc.paragraphs
             if p.text.strip() and len(p.text) <= 60 and p.text.strip() in instruction and p.style.name == "Normal"]
    if asked and len(named) == 1:
        return [("set_heading", {"match": named[0], "level": level})]
    wanted = has(r"\bheadings?\b", instruction) and has(r"\b(bold|proper|consistent|real|style[sd]?|fix|same)\b", instruction)
    if not wanted:
        return []
    fake = [p.split(": ", 1)[1] for p in verify.heading_problems(path) if p.startswith("looks like")]
    texts = [p.text for p in doc.paragraphs]
    return [("set_heading", {"match": i, "level": level}) for i, t in enumerate(texts)
            if repr(t[:40]) in fake and doc.paragraphs[i].style.name in ("Normal", "Body Text")]


def _section_end(doc, heading: str) -> int | None:
    """Index of the last paragraph of the section under this heading."""
    paragraphs = doc.paragraphs
    for i, p in enumerate(paragraphs):
        if p.style.name.startswith("Heading") and p.text.strip().lower() == heading.lower():
            end = i
            while end + 1 < len(paragraphs) and not paragraphs[end + 1].style.name.startswith("Heading"):
                end += 1
            return end
    return None


def _additions(instruction, doc) -> list:
    body = said(instruction)
    if not body or not has(r"\badd\b", instruction):
        return []
    section = re.search(r"\badd (?:a |an )?" + QUOTE.pattern + r" section\b", instruction, re.I)
    if section and not has(r"\b(before|after|under|start|beginning|top)\b", instruction[:section.end() + 20]):
        if _section_end(doc, section[1]) is not None:
            return []
        return [("insert_paragraph", {"text": section[1], "style": "Heading 1"}), ("insert_paragraph", {"text": body})]
    place = re.search(r"\b(after|before) the (.+?) (?:sentence|paragraph|line)\b", instruction, re.I)
    if place:
        hits = [p.text for p in doc.paragraphs if place[2].lower() in p.text.lower()]
        if len(hits) == 1:
            return [("insert_paragraph", {"text": body, place[1].lower(): hits[0]})]
    return []


def _listed_rows(instruction) -> list:
    """"a table of A and B: x 1, y 2" """
    found = re.search(r"\btable of (\w+) and (\w+): (.+?)\.?$", instruction, re.I)
    if not found:
        return []
    items = [re.fullmatch(r"\s*(.+?)\s+((?:Tk )?\d[\d.]*)\s*", part) for part in re.split(r"[,;] |\band\b", found[3])]
    return [[capital(found[1]), capital(found[2])], *([m[1], m[2]] for m in items)] if all(items) else []


def _action_rows(instruction, doc) -> list:
    """Columns who / task / due, filled from "<Name> will <task> by <when>." sentences."""
    found = re.search(r"\bcolumns? (\w+), (\w+),? and (\w+)", instruction, re.I)
    if not found or not (found[1].lower() in ("who", "owner", "name", "person")
                         and found[2].lower() in ("task", "action", "what")
                         and found[3].lower() in ("due", "when", "deadline", "date")):
        return []
    said_by = [re.fullmatch(r"([A-Z]\w+) will (.+) by ([^.]+)\.", p.text.strip()) for p in doc.paragraphs]
    rows = [[m[1], capital(m[2]), m[3]] for m in said_by if m]
    return [[found[1], found[2], found[3]], *rows] if rows else []


def _table(instruction, doc) -> list:
    if not (has(r"\btable\b", instruction) and has(r"\b(add|put|make|insert|create)\b", instruction)):
        return []
    rows = _listed_rows(instruction) or _action_rows(instruction, doc)
    if not rows:
        return []
    args = {"rows": rows}
    under = [p.text.strip() for p in doc.paragraphs if p.style.name.startswith("Heading") and p.text.strip()
             and re.search(rf"\bunder (?:the )?['\"]?{re.escape(p.text.strip())}\b", instruction, re.I)]
    if len(under) == 1:
        args["after"] = _section_end(doc, under[0])
    elif has(r"\bunder\b", instruction):
        return []
    return [("add_table", args)]


def docx_calls(instruction: str, path) -> list:
    doc = load(path)
    return _headings(instruction, path, doc) + _table(instruction, doc) + _additions(instruction, doc)
