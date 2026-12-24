"""Excel recipes: broken formulas, totals, computed columns, cleaning. Charts and formats are in rules_xlsx_look."""
import re

from openpyxl.utils import get_column_letter

from office import soffice, verify
from office.files import load
from office.rules_words import has, numbers_of
from office.rules_xlsx_look import look_calls
from office.rules_xlsx_table import Table, pick_table

_OPERATORS = {"times": "*", "multiplied by": "*", "plus": "+", "minus": "-", "divided by": "/"}


def _errors(instruction, path, table: Table) -> list:
    if not has(r"#(REF!|DIV/0!|NAME\?|VALUE!)|\berrors?\b|\bbroken\b", instruction) or not soffice.available():
        return []
    values = verify.values(path)[table.name]
    bad = [c for row in table.sheet.iter_rows() for c in row if verify.is_error(values[c.coordinate].value)]
    share = re.search(r"(\d+(?:\.\d+)?)% of (?:each |the )?(\w+)", instruction, re.I)
    if share:
        source = table.column(share[2])
        return [("set_formula", {"sheet": table.name, "cell": c.coordinate,
                                 "formula": f"={source}{c.row}*{float(share[1]) / 100:g}"}) for c in bad] if source else []
    if has(r"\b(show|display|use|give) (?:a )?(0|zero)\b", instruction):
        return [("set_formula", {"sheet": table.name, "cell": c.coordinate, "formula": f"=IFERROR({str(c.value)[1:]},0)"})
                for c in bad if c.data_type == "f"]
    return []


def _clean(instruction, table: Table) -> list:
    spaces, numbers = has(r"\b(extra|stray|trailing) spaces\b|\btrim\b", instruction), \
        has(r"\b(prices?|amounts?|values?|them) (?:into |to |real )*numbers\b|\bas numbers\b", instruction)
    repeats = has(r"\b(repeated|duplicate[sd]?)\b", instruction) and has(r"\b(drop|remove|delete)\b", instruction)
    if not (spaces or numbers or repeats):
        return []
    rows, seen, kept = table.rows(), set(), []
    for row in rows:
        new = []
        for value in row:
            if isinstance(value, str) and not value.startswith("="):
                if spaces:
                    value = " ".join(value.split())
                if numbers and re.fullmatch(r"\s*\d+(\.\d+)?\s*", value):
                    value = float(value) if "." in value else int(value)
            new.append(value)
        key = tuple(str(v).strip().lower() for v in new)
        if not (repeats and key in seen):
            kept.append(new)
        seen.add(key)
    if len(kept) != len(rows) and any(str(v).startswith("=") for row in rows for v in row):
        return []  # moving formula rows would break their references
    kept += [[None] * len(table.headers)] * (len(rows) - len(kept))
    return [("set_value", {"sheet": table.name, "cell": f"{get_column_letter(c)}{r}", "value": new})
            for r, (old, row) in enumerate(zip(rows, kept), 2) for c, (was, new) in enumerate(zip(old, row), 1)
            if was != new or type(was) is not type(new)]


def _computed(instruction, table: Table) -> list:
    """"Add an X column in D (a times b)" and "a total in D6"."""
    found = re.search(r"\badd (?:a |an )?(.+?) column(?: in (?:column )?([A-Z]))?\s*\((\w+) "
                      r"(times|multiplied by|plus|minus|divided by) (\w+)\)", instruction, re.I)
    if not found:
        return []
    left, right = table.column(found[3]), table.column(found[5])
    letter = (found[2] or get_column_letter(len(table.headers) + 1)).upper()
    if not (left and right) or table.used(letter):
        return []
    op = _OPERATORS[found[4].lower()]
    calls = [("set_value", {"sheet": table.name, "cell": f"{letter}1", "value": found[1]})]
    calls += [("set_formula", {"sheet": table.name, "cell": f"{letter}{r}", "formula": f"={left}{r}{op}{right}{r}"})
              for r in range(2, table.last + 1)]
    total = re.search(rf"\btotal (?:in|at) ({letter}\d+)\b", instruction, re.I)
    if total:
        row = int(total[1][len(letter):])
        if row <= table.last:
            return []
        if not table.used("A", row):
            calls.append(("set_value", {"sheet": table.name, "cell": f"A{row}", "value": "Total"}))
        calls.append(("set_formula", {"sheet": table.name, "cell": total[1].upper(),
                                      "formula": f"=SUM({letter}2:{letter}{table.last})"}))
    return calls


def _totals(instruction, path, table: Table) -> list:
    if not has(r"\btotals?\b", instruction) or has(r"\bcolumn\b|\bsheet with\b", instruction):
        return []
    fix = has(r"\b(fix|wrong|small|big|off|incorrect|correct|check|miss\w*)\b", instruction)
    if table.total and fix:
        calls = []
        for cell in table.sheet[table.total]:
            if cell.data_type == "f" and str(cell.value).upper().startswith("=SUM("):
                wanted = f"=SUM({cell.column_letter}2:{cell.column_letter}{table.last})"
                if str(cell.value).upper() != wanted:
                    calls.append(("set_formula", {"sheet": table.name, "cell": cell.coordinate, "formula": wanted}))
        return calls
    if table.total or not has(r"\b(add|put|insert)\b.*\btotals?\b", instruction):
        return []
    numeric = [c for c in table.letters() if len(numbers_of(table.values(c))) == table.last - 1]
    named = [c for c in numeric if table.named(c, instruction)]
    chosen = named or (numeric if len(numeric) == 1 else [])
    if not chosen or "A" in chosen:
        return []
    row = table.last + 1
    return [("set_value", {"sheet": table.name, "cell": f"A{row}", "value": "Total"}),
            *(("set_formula", {"sheet": table.name, "cell": f"{c}{row}", "formula": f"=SUM({c}2:{c}{table.last})"})
              for c in chosen)]


def xlsx_calls(instruction: str, path) -> list:
    table = pick_table(instruction, load(path))
    if table is None:
        return []
    return (_errors(instruction, path, table) + _clean(instruction, table) + _computed(instruction, table)
            + _totals(instruction, path, table) + look_calls(instruction, table))
