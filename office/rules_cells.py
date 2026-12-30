"""Put a given value into named cells of a spreadsheet, the way a person dictates it.

  put "1,240.00" in cell B3 of budget.xlsx        write 5 in B2 on the Summary sheet        put 5 in Feb!B2 and 6 in Feb!B3
  enter "Monday, 21 December 2026" next to "Office reopens"        add 500 to B2 (a cell with a number: 500 more)

The value is quoted or a number; a quoted amount ("$1,240.00", "৳ 5,000") becomes a number, a phone number ("01712345678")
stays text. "next to" finds the one cell whose text is the label and writes in the cell to its right. Anything unsure (no
such sheet, a label found twice or not at all, adding to a formula) gives no call: a model, or the person, does it.
"""
import re

_VERB = r"(?:(?P<verb>put|write|enter|add|record|set|note|fill in|insert)\s+(?:down\s+)?)"
_VAL = r"(?P<value>\"[^\"]{1,80}\"|“[^”]{1,80}”|(?<![\w.])[-$৳€£]?\s?\d[\d,]*(?:\.\d+)?)"
_CELL = re.compile(rf"{_VERB}?{_VAL}\s+(?P<how>in|into|to|at)\s+(?:the\s+)?(?:cell\s+)?(?:(?P<sheet>'[^'!]+'|[\w-]+)!)?(?P<cell>[A-Z]{{1,3}}[1-9]\d{{0,5}})\b", re.I)
_NEXT = re.compile(rf"{_VERB}{_VAL}\s+(?:next to|beside|to the right of)\s+(?P<label>\"[^\"]{{1,60}}\"|“[^”]{{1,60}}”|'[^']{{1,60}}')", re.I)
_FILE = re.compile(r"\"[^\"]*\.xlsx\"|“[^”]*\.xlsx”|'[^']*\.xlsx'|(?:(?-i:[A-Z])\w*\s+){0,3}\S+\.xlsx", re.I)
_SAID = re.compile(r"\bsheet\s+[\"“']?([\w-]+)|([\w-]+)[\"”']?\s+sheet\b", re.I)
_PLAIN = ("the", "this", "that", "my", "our", "a", "same", "active", "current", "excel", "of", "on", "in", "and", "to", "then")
_AMOUNT = re.compile(r"[-]?\s?[$৳€£]?\s?\d[\d,]*(?:\.\d+)?|[-]?\d[\d,]*(?:\.\d+)?\s?[$৳€£]?")
_MORE = re.compile(r"\b(?:make|bold|italic|highlight|colou?r|sort|delete|remove|rename|chart|graph|format|fix|clean|copy|change|replace|"
                   r"insert|multiply|calculate|sum)\b|\b(?:put|write|enter|add|set)\b|(?-i:\b[A-Z]{1,2}[1-9]\d{0,4}\b)", re.I)


def _unquote(text: str) -> str:
    return text.strip()[1:-1].strip() if text.strip()[:1] in "\"“'" else text.strip()


def value_of(text: str):
    """A number when the text is only an amount (currency signs and thousands commas dropped), else the text."""
    raw = _unquote(text)
    if _AMOUNT.fullmatch(raw) and not re.match(r"0\d", raw):
        digits = re.sub(r"[^\d.-]", "", raw)
        try:
            number = float(digits)
            return int(number) if number.is_integer() and "." not in digits else number
        except ValueError:
            pass
    return raw


def _rest(instruction: str) -> str:
    """The instruction without what the cell rules read from it and without file names."""
    text = _FILE.sub(" ", instruction)
    return _NEXT.sub(" ", _CELL.sub(" ", text))


def leftover(instruction: str) -> bool:
    """Is more asked than the cells written here ("... and make the header bold")?"""
    return bool(_MORE.search(_rest(instruction)))


def _sheet(instruction: str, book):
    """The sheet the words name, the active one when they name none, None when they name one that is not there."""
    rest = _rest(instruction)
    named = [s for s in book.worksheets if re.search(rf"(?<!\w){re.escape(s.title)}(?!\w)", rest, re.I)]
    if len(named) > 1:
        named = [s for s in named if s.title.lower() != "sheet" and not any(
            s is not other and s.title.lower() in other.title.lower() for other in named)]
    if named:
        return named[0] if len(named) == 1 and not (named[0].title.lower() == "sheet" and _asked(rest)) else None
    if _asked(rest) or (len(book.worksheets) > 1 and re.search(r"\b(?:of|on)\s+(?-i:[A-Z])\w+", rest)):
        return None
    return book.active


def _asked(rest: str) -> str:
    return next((word for m in _SAID.finditer(rest) if (word := (m.group(1) or m.group(2)).lower()) not in _PLAIN), "")


def _call(sheet, cell: str, match, verb: str) -> list[tuple[str, dict]]:
    value, now = value_of(match.group("value")), sheet[cell].value
    if verb == "add" and match.groupdict().get("how", "").lower() == "to" and now is not None:
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in (value, now)):
            return []  # adding to words or to a formula: not for a rule
        value = round(now + value, 10)
    return [("set_value", {"sheet": sheet.title, "cell": cell, "value": value})]


def cell_calls(instruction: str, book) -> list[tuple[str, dict]]:
    if len(set(re.findall(r"[\w.-]+\.xlsx", instruction.lower()))) > 1:
        return []
    sheet, calls, verb = _sheet(instruction, book), [], ""
    for match in _CELL.finditer(instruction):
        verb = (match.group("verb") or verb).lower()
        name = (match.group("sheet") or "").strip("'").lower()
        where = next((s for s in book.worksheets if s.title.lower() == name), None) if name else sheet
        call = _call(where, match.group("cell").upper(), match, verb) if verb and where is not None else []
        if not call:
            return []  # one part unsure: none of it is done by a rule
        calls += call
    match = None if calls else _NEXT.search(instruction)
    if not match or sheet is None:
        return calls
    label = _unquote(match.group("label")).lower()
    found = [c for row in sheet.iter_rows() for c in row if str(c.value or "").strip().lower() == label]
    if len(found) != 1:
        return []
    return _call(sheet, sheet.cell(found[0].row, found[0].column + 1).coordinate, match, "")
