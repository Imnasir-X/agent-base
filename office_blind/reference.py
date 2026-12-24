"""The blind writer's own solutions (solve.py), as office_bench's reference policy: proof that every blind task can be done.

They are not the agent's work: python office_bench.py --dir office_blind --policy reference
"""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("office_blind_solve", Path(__file__).with_name("solve.py"))
_solve = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_solve)


def solve(task: dict, path) -> None:
    _solve.solve_file(int(task["id"][2:]), Path(path))
