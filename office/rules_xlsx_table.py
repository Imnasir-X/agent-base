"""A sheet read as a table: headers in row 1, data down to the first blank or "Total" row."""
import re

from openpyxl.utils import get_column_letter


def _abbreviates(header: str, word: str) -> bool:
    """"qty" for "quantity", "amount" for "amounts": same first letter and the letters in order."""
    letters = iter(word)
    return header[:1] == word[:1] and len(header) >= 3 and all(ch in letters for ch in header)


class Table:
    def __init__(self, sheet):
        self.sheet, self.name = sheet, sheet.title
        self.headers = []
        for cell in sheet[1]:
            if cell.value is None:
                break
            self.headers.append(str(cell.value).strip())
        self.last, self.total = 1, None
        for row in range(2, sheet.max_row + 1):
            first = str(sheet.cell(row, 1).value or "").strip().lower()
            if first in ("total", "grand total"):
                self.total = row
                break
            if all(sheet.cell(row, c).value is None for c in range(1, len(self.headers) + 1)):
                break
            self.last = row

    def letters(self) -> list[str]:
        return [get_column_letter(i) for i in range(1, len(self.headers) + 1)]

    def header(self, letter: str) -> str:
        return self.headers[self.letters().index(letter)]

    def column(self, word: str) -> str:
        """The letter of the one column this word names, else ""."""
        word = word.lower().rstrip("s")
        for test in (lambda h: h.rstrip("s") == word, lambda h: _abbreviates(h, word)):
            found = [c for c in self.letters() if test(self.header(c).lower())]
            if len(found) == 1:
                return found[0]
        return ""

    def named(self, letter: str, text: str) -> bool:
        return bool(re.search(rf"\b{re.escape(self.header(letter).rstrip('s'))}s?\b", text, re.I))

    def values(self, letter: str) -> list:
        return [self.sheet[f"{letter}{r}"].value for r in range(2, self.last + 1)]

    def rows(self) -> list[list]:
        return [[self.sheet.cell(r, c).value for c in range(1, len(self.headers) + 1)] for r in range(2, self.last + 1)]

    def used(self, letter: str, row: int | None = None) -> bool:
        cells = [f"{letter}{row}"] if row else [f"{letter}{r}" for r in range(1, self.sheet.max_row + 1)]
        return any(self.sheet[c].value is not None for c in cells)


def pick_table(instruction: str, book) -> Table | None:
    """The only sheet, or the only one the instruction names."""
    sheets = book.worksheets
    named = [s for s in sheets if re.search(rf"\b{re.escape(s.title)}\b", instruction, re.I)]
    sheet = sheets[0] if len(sheets) == 1 else named[0] if len(named) == 1 else None
    table = Table(sheet) if sheet is not None else None
    return table if table and table.headers and table.last > 1 else None
