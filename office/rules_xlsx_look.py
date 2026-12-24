"""Excel recipes for charts, number formats, header styling and a summary sheet."""
import re

from openpyxl.utils import get_column_letter

from office.rules_words import capital, has, numbers_of
from office.rules_xlsx_table import Table

_COLOURS = {"yellow": "FFFF00", "green": "92D050", "blue": "9DC3E6", "grey": "D9D9D9", "gray": "D9D9D9",
            "orange": "F4B183", "red": "FF9999"}
_FUNCTIONS = {"total": "SUM", "sum": "SUM", "average": "AVERAGE", "highest": "MAX", "largest": "MAX", "lowest": "MIN",
              "smallest": "MIN"}


def _numeric(table: Table) -> list[str]:
    """Columns holding numbers or formulas."""
    return [c for c in table.letters()
            if all(numbers_of([v]) or str(v).startswith("=") for v in table.values(c))]


def _chart(instruction, table: Table) -> list:
    if not has(r"\b(chart|graph|plot)\b", instruction):
        return []
    line, bar = has(r"\bline\b", instruction), has(r"\b(bar|column) (chart|graph)\b", instruction)
    numeric = _numeric(table)
    named = [c for c in numeric if table.named(c, instruction)]
    data = named if len(named) == 1 else numeric if len(numeric) == 1 else []
    labels = [c for c in table.letters() if c not in numeric]
    if line == bar or not data or not labels:
        return []
    return [("add_chart", {"sheet": table.name, "data": f"{data[0]}1:{data[0]}{table.last}",
                           "categories": f"{labels[0]}2:{labels[0]}{table.last}", "kind": "line" if line else "bar",
                           "anchor": f"{get_column_letter(len(table.headers) + 2)}2",
                           "title": f"{table.header(data[0])} by {table.header(labels[0]).lower()}"})]


def _formats(instruction, table: Table) -> list:
    calls, end = [], table.total or table.last
    money = has(r"\btaka\b|৳|\btk\b", instruction)
    if money or has(r"\bthousands? separators?\b", instruction):
        pattern = '"৳" #,##0' if money else "#,##0"
        for c in _numeric(table):
            if table.named(c, instruction):
                calls.append(("format_range", {"sheet": table.name, "ref": f"{c}2:{c}{end}", "number_format": pattern}))
    header = re.search(r"\bheader(?: row)?\b(.*)", instruction, re.I)
    if header:
        style = {}
        if has(r"\bbold\b", instruction):
            style["bold"] = True
        colour = next((v for k, v in _COLOURS.items() if re.search(rf"\b{k}\b", header[1], re.I)), None)
        if colour:
            style["fill"] = colour
        if style:
            ref = f"A1:{get_column_letter(len(table.headers))}1"
            calls.append(("format_range", {"sheet": table.name, "ref": ref, **style}))
    return calls


def _source(table: Table, noun: str) -> str:
    """The column a summary is over: the one named, or the computed amount when the noun is the sheet itself."""
    column = table.column(noun)
    if column:
        return column
    computed = [c for c in table.letters() if all(str(v).startswith("=") for v in table.values(c))]
    same = noun.lower().rstrip("s") == table.name.lower().rstrip("s")
    return computed[0] if same and len(computed) == 1 else ""


def _summary(instruction, table: Table) -> list:
    sheet = re.search(r"\badd (?:a |an )?['\"]?(\w+)['\"]? sheet\b", instruction, re.I)
    wanted = re.findall(rf"\b({'|'.join(_FUNCTIONS)}) (\w+) in ([A-Z]\d+)\b", instruction, re.I)
    if not sheet or not wanted:
        return []
    rows = {}
    for word, noun, cell in wanted:
        column, spot = _source(table, noun), re.fullmatch(r"B(\d+)", cell.upper())
        if not column or not spot:
            return []
        formula = f"={_FUNCTIONS[word.lower()]}('{table.name}'!{column}2:{column}{table.last})"
        rows[int(spot[1])] = [capital(f"{word} {noun}".lower()), formula]
    return [("add_sheet", {"name": sheet[1], "rows": [rows.get(i, [None, None]) for i in range(1, max(rows) + 1)]})]


def look_calls(instruction: str, table: Table) -> list:
    return _chart(instruction, table) + _formats(instruction, table) + _summary(instruction, table)
