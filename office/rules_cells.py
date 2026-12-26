"""Put a given value into one named cell of a spreadsheet, the way a person dictates it.

  put "1,240.00" in cell B3 of budget.xlsx        write 5 in B2 on the Summary sheet
  enter "Monday, 21 December 2026" next to "Office reopens"

The value is quoted or a number; a quoted amount ("$1,240.00", "৳ 5,000") becomes a number. "next to" finds the one
cell whose text is the label and writes in the cell to its right. Anything unsure (no such sheet, a label found
twice or not at all) gives no call: the rules decline and a model, or the person, does it.
"""
import re

_VERB = r"(?:put|write|enter|add|record|set|note|fill in|insert)\s+(?:down\s+)?"
_VAL = r"(?P<value>\"[^\"]{1,80}\"|“[^”]{1,80}”|[-$৳€£]?\s?\d[\d,]*(?:\.\d+)?)"
_CELL = re.compile(_VERB + _VAL + r"\s+(?:in|into|to|at)\s+(?:cell\s+)?(?P<cell>[A-Z]{1,3}[1-9]\d{0,5})\b", re.I)
_NEXT = re.compile(_VERB + _VAL + r"\s+(?:next to|beside|to the right of)\s+(?P<label>\"[^\"]{1,60}\"|“[^”]{1,60}”|'[^']{1,60}')", re.I)
_SHEET = re.compile(r"\b(?:on|in|of)\s+(?:the\s+)?(?:sheet\s+[\"“]?(?P<a>[\w -]{1,31}?)[\"”]?|[\"“]?(?P<b>[\w -]{1,31}?)[\"”]?\s+sheet)\b", re.I)
_AMOUNT = re.compile(r"[-]?\s?[$৳€£]?\s?\d[\d,]*(?:\.\d+)?|[-]?\d[\d,]*(?:\.\d+)?\s?[$৳€£]?")


def _unquote(text: str) -> str:
    return text.strip()[1:-1].strip() if text.strip()[:1] in "\"“'" else text.strip()


def value_of(text: str):
    """A number when the text is only an amount (currency signs and thousands commas dropped), else the text."""
    raw = _unquote(text)
    if _AMOUNT.fullmatch(raw):
        digits = re.sub(r"[^\d.-]", "", raw)
        try:
            number = float(digits)
            return int(number) if number.is_integer() and "." not in digits else number
        except ValueError:
            pass
    return raw


def _sheet(instruction: str, book):
    match = _SHEET.search(instruction)
    if not match:
        return book.active
    name = (match.group("a") or match.group("b")).strip()
    return next((s for s in book.worksheets if s.title.lower() == name.lower()), None)


def cell_calls(instruction: str, book) -> list[tuple[str, dict]]:
    sheet = _sheet(instruction, book)
    if sheet is None:
        return []
    match = _CELL.search(instruction)
    if match:
        return [("set_value", {"sheet": sheet.title, "cell": match.group("cell").upper(), "value": value_of(match.group("value"))})]
    match = _NEXT.search(instruction)
    if not match:
        return []
    label = _unquote(match.group("label")).lower()
    found = [c for row in sheet.iter_rows() for c in row if str(c.value or "").strip().lower() == label]
    if len(found) != 1:
        return []
    right = sheet.cell(found[0].row, found[0].column + 1)
    return [("set_value", {"sheet": sheet.title, "cell": right.coordinate, "value": value_of(match.group("value"))})]
