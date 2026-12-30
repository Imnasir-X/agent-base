"""A model-free policy: compositional rules over the instruction, the file and what verify reports.

It sees only the instruction and the file. Each recognizer returns tool calls when the wording and the file both
support them, else nothing: when unsure it declines. Calls go through the same validation and guards as a model's."""
import re

from office import guards
from office.actions import apply
from office.files import kind_of, load
from office.rules_cells import cell_calls, leftover
from office.rules_docx import docx_calls
from office.rules_pptx import pptx_calls
from office.rules_replace import replace_calls
from office.rules_xlsx import xlsx_calls

# a negated or conditional instruction could mean the opposite of what a keyword suggests
_UNSURE = re.compile(r"\b(?:don't|do not|never|unless|if|instead of|except)\b", re.I)
_PLAN = {"docx": docx_calls, "xlsx": xlsx_calls, "pptx": pptx_calls}


def propose(instruction: str, path) -> list[tuple[str, dict]]:
    text = instruction.replace("\u2019", "'").strip()
    if _UNSURE.search(text):
        return []
    kind = kind_of(path)
    if kind not in _PLAN:
        return []  # no rules for LaTeX or Markdown yet: a model does those
    calls = cell_calls(text, load(path)) if kind == "xlsx" else []
    if calls and leftover(text):
        more = xlsx_calls(text, path)
        return [*calls, *more] if more else []  # half of what was asked is not done quietly
    calls = calls or _PLAN[kind](text, path)
    if kind != "xlsx":
        calls += replace_calls(text, kind, load(path))
    # a rewrite that would carry an address out of the file is refused anyway: decline instead of half doing it
    return [] if any(guards.foreign_addresses(args, instruction) for _, args in calls) else calls


def solve(task: dict, path) -> list[dict]:
    """Bench policy: apply the proposed calls; returns what each did."""
    instruction = task["instruction"]
    return [apply(instruction, path, tool, args) for tool, args in propose(instruction, path)]
