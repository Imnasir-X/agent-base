"""Simulated people for proactive/simulate.py (the interface is described there).

Groups: "main" (Sam), "dev" (may be read and tuned on), "heldout" (for the final
measurement only: whoever improves the agent must not read them). Listing names
does not import any persona.
"""
import importlib
import pkgutil
from pathlib import Path

GROUPS = ("main", "dev", "heldout")


def names(group: str | None = None) -> list[str]:
    """Persona names in a group, or in all groups."""
    if group is None:
        return [name for each in GROUPS for name in names(each)]
    if group == "main":
        return ["sam"]
    return sorted(m.name for m in pkgutil.iter_modules([str(Path(__file__).parent / group)]))


def load(name: str):
    """The persona module of that name."""
    for group in GROUPS:
        if name in names(group):
            package = __name__ if group == "main" else f"{__name__}.{group}"
            return importlib.import_module(f"{package}.{name}")
    raise ValueError(f"unknown persona {name!r}; known: {', '.join(names())}")
