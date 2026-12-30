"""Small wording helpers shared by the rules."""
import re

QUOTE = re.compile(r"""(?<!\w)['"‘“](.+?)['"’”](?!\w)""")
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "প্রথম": 1, "দ্বিতীয়": 2, "তৃতীয়": 3, "চতুর্থ": 4}


def whole(value: str) -> re.Pattern:
    """This text standing by itself: "500" is not in "5000" or "1,500", nor "Art" in "Article"."""
    before = r"(?<!\w)(?<!\d[.,])" if value[:1].isdigit() else r"(?<!\w)"
    after = r"(?!\w)(?![.,]\d)" if value[-1:].isdigit() else r"(?!\w)"
    return re.compile(before + re.escape(value) + after)


def has(pattern: str, text: str) -> bool:
    return bool(re.search(pattern, text, re.I))


def slide_number(text: str) -> int | None:
    """The one slide the text names ("slide 2", "the second slide"), else None."""
    found = {int(n) for n in re.findall(r"\bslide (\d+)", text, re.I)}
    for word, number in _ORDINALS.items():
        if re.search(rf"{word}\s+(?:slide|স্লাইড)", text, re.I):
            found.add(number)
    return found.pop() if len(found) == 1 else None


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def said(text: str) -> str:
    """What follows ":" , "saying" or "that says", unquoted."""
    found = re.search(r"(?::\s+|\bsaying\b:?\s*|\bthat says\b:?\s*)(.+)$", text, re.I | re.S)
    if not found:
        return ""
    body = found[1].strip()
    quoted = re.fullmatch(r"""['"‘“](.*)['"’”][.!]?""", body, re.S)
    return quoted[1] if quoted else body


def numbers_of(sheet_or_values) -> list:
    return [v for v in sheet_or_values if isinstance(v, (int, float)) and not isinstance(v, bool)]
