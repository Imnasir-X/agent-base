"""A sandbox site with ready-made handoff tasks: one specialist starts, another finishes, and a check says if it worked.

  handoff_hr_plan  the browser specialist reads HR's email for the reopening date; the office specialist writes it
                   into B2 of plan.xlsx (a fresh copy before each run). Checked: the newest version holds the date,
                   and the original is unchanged.
The runner calls before(record, files_dir) as a task starts, prepare(page, record) when its browser opens, and
judge(record, answer, events) at the end.
"""
from pathlib import Path

from openpyxl import Workbook, load_workbook

from office.actions import newest

HR_PLAN = "According to HR's email, on what date does the office reopen? Then put it in cell B2 of plan.xlsx."


def write_plan(path: Path) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = "Plan"
    for row in (("Item", "Date"), ("Office reopens", None), ("Payroll", "2026-12-28"), ("Stock count", "2027-01-04")):
        sheet.append(row)
    sheet.column_dimensions["A"].width = 20
    book.save(path)


class HandoffDemo:
    def __init__(self, sandbox, files_dir):
        self.sandbox, self.files_dir = sandbox, Path(files_dir)

    def presets(self) -> list[dict]:
        return [{"id": "handoff_hr_plan", "app": "handoff", "task": HR_PLAN, "start_url": self.sandbox.server.url("/mail"),
                 "scripted": True, "split": "sandbox",
                 "note": "the browser specialist reads the date, then hands it to the office specialist for plan.xlsx"}]

    def _ours(self, record) -> bool:
        return record.task.strip() == HR_PLAN

    def before(self, record, files_dir) -> None:
        if not self._ours(record):
            return
        folder = Path(files_dir)
        for old in folder.glob("plan.v*.xlsx"):
            old.unlink()
        write_plan(folder / "plan.xlsx")

    def prepare(self, page, record) -> None:
        pass

    def judge(self, record, answer, events):
        if not self._ours(record):
            return None
        original = self.files_dir / "plan.xlsx"
        latest = newest(original)
        failures = []
        value = str(load_workbook(latest)["Plan"]["B2"].value or "")
        if "21 December" not in value:
            failures.append(f"B2 of {latest.name} is {value!r}, not the reopening date")
        if load_workbook(original)["Plan"]["B2"].value is not None:
            failures.append("the original plan.xlsx was changed")
        return not failures, failures
