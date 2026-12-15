"""The plan: data, not code. A list of steps, each with what to do and how to tell it worked.

A planner (plan_rules.py, plan_model.py) returns a Plan; it is checked here like
any outside input (a model may produce it), then written as a "plan" event and
rebuilt into the state by the reducer as plain dicts. Nothing in a plan can run
by itself or approve anything: the policy still proposes every action and the
Safety Policy still decides. `risky` only warns early.

    {"steps": [{"goal": "Type 'Ada' into Name", "expect": {"field_value": ["Name", "Ada"]}},
               {"goal": "Type 'Dhaka' into City and submit", "expect": {"page_changes": true}, "risky": true}]}
"""
from dataclasses import asdict, dataclass

EXPECT_KINDS = ("field_value", "option_selected", "checked", "page_changes", "text_visible", "url_contains")
MAX_STEPS = 12
STATUS_MARK = {"todo": "[ ]", "active": "[>]", "done": "[x]", "failed": "[!]"}


class PlanError(ValueError):
    pass


@dataclass(frozen=True)
class Step:
    goal: str
    expect: dict
    max_turns: int = 2
    risky: bool = False
    status: str = "todo"  # todo | active | done | failed


@dataclass(frozen=True)
class Plan:
    steps: tuple
    source: str = "rules"  # rules | model
    version: int = 1
    note: str = ""  # why this version exists (first plan, a replan reason, a fallback)

    def to_event(self) -> dict:
        return {"steps": [asdict(step) for step in self.steps], "source": self.source,
                "version": self.version, "note": self.note}


def _expect(raw) -> dict:
    if not isinstance(raw, dict) or not raw:
        raise PlanError("expect must be a non-empty object")
    for name, value in raw.items():
        if name not in EXPECT_KINDS:
            raise PlanError(f"unknown expect {name!r}")
        if name == "field_value" and not (isinstance(value, list) and len(value) == 2 and all(isinstance(v, str) for v in value)):
            raise PlanError("field_value is [field, value]")
        if name == "page_changes" and value is not True:
            raise PlanError("page_changes must be true")
        if name not in ("field_value", "page_changes") and not (isinstance(value, str) and value.strip()):
            raise PlanError(f"{name} needs a non-empty string")
    return dict(raw)


def step_from(raw) -> Step:
    if not isinstance(raw, dict):
        raise PlanError("a step is an object")
    goal = str(raw.get("goal") or "").strip()
    if not goal or len(goal) > 200:
        raise PlanError("a step needs a goal of 1-200 characters")
    turns = int(raw.get("max_turns") or 2)
    if not 1 <= turns <= 5:
        raise PlanError("max_turns is 1-5")
    status = raw.get("status") or "todo"
    if status not in STATUS_MARK:
        raise PlanError(f"bad status {status!r}")
    return Step(goal, _expect(raw.get("expect")), turns, bool(raw.get("risky")), status)


def plan_from(raw, source: str = "rules", version: int = 1, note: str = "") -> Plan:
    """Validate a plan from a dict ({"steps": [...]}) or a bare list of steps."""
    items = raw.get("steps") if isinstance(raw, dict) else raw
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_STEPS:
        raise PlanError(f"a plan has 1-{MAX_STEPS} steps")
    return Plan(tuple(step_from(item) for item in items), source, version, note)


def current(state) -> dict | None:
    """The step being worked on, from the state's plan dicts, or None."""
    steps = state.plan or []
    return steps[state.step_index] if 0 <= state.step_index < len(steps) else None


def all_done(state) -> bool:
    return bool(state.plan) and all(step.get("status") == "done" for step in state.plan)


def checklist(steps: list[dict]) -> list[str]:
    """Readable lines for a prompt, a log viewer or a UI: '[x] Click Open'."""
    return [f"{STATUS_MARK.get(step.get('status'), '[ ]')} {step.get('goal')}" for step in steps or []]
