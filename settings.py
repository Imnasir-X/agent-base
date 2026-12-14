"""Run settings, read once when an episode starts and then fixed for its life.

The loop never reads os.environ mid-turn: every switch it obeys is here, so a
run is described by one object that is logged in episode_start. from_env()
keeps the HARNESS_* variables working for the CLI, the eval and improve.py.
"""
import os
from dataclasses import asdict, dataclass


def _flag(name: str) -> bool:
    return os.environ.get(name, "0") == "1"


@dataclass(frozen=True)
class Settings:
    max_steps: int = 5  # this task's step budget
    ceiling: int = 8  # hard cap over any task (HARNESS_MAX_STEPS)
    recovery: bool = False  # back out of dead-end clicks (HARNESS_RECOVERY)
    lessons: bool = False  # hide avoided elements from the ModelView (HARNESS_LESSONS)
    replan: bool = False  # look again once before an unproven done (HARNESS_REPLAN)
    memory: bool = False  # write and read episodic memory (HARNESS_MEMORY)
    element_budget: int = 200  # most elements a ModelView carries (HARNESS_ELEMENT_BUDGET)

    @classmethod
    def from_env(cls, max_steps: int = 5) -> "Settings":
        return cls(
            max_steps=int(max_steps),
            ceiling=int(os.environ.get("HARNESS_MAX_STEPS", "8")),
            recovery=_flag("HARNESS_RECOVERY"),
            lessons=_flag("HARNESS_LESSONS"),
            replan=_flag("HARNESS_REPLAN"),
            memory=_flag("HARNESS_MEMORY"),
            element_budget=int(os.environ.get("HARNESS_ELEMENT_BUDGET", "200")),
        )

    def budget(self) -> int:
        return min(self.max_steps, self.ceiling)

    def as_dict(self) -> dict:
        return asdict(self)
