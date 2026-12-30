"""TaskState: the episode's state, rebuilt from events by reducer.reduce.

Only the reducer produces a new TaskState. advance() is kept for callers and
tests that drive one turn by hand: it runs the same pure reducer step and
copies the result back into the object it was given.
"""
from dataclasses import dataclass, field, fields

from actions import Action, ActionResult


@dataclass
class TaskState:
    task: str
    subgoal: str
    step: int
    completed: list
    failures: list
    pending_approval: list | None
    model_name: str
    last_failure: dict | None
    hints: dict | None = None  # skills, memory and lessons offered to the policy (a "context" event)
    status: str = "created"  # episode.py: created | running | waiting_for_human | completed | stopped
    stop_reason: str | None = None
    proposed: list = field(default_factory=list)  # this turn's actions, from the last "intent" event
    plan: list = field(default_factory=list)  # plan steps as dicts (plan.py), from "plan" events
    replanned: bool = False
    step_index: int = 0  # which plan step is active
    step_turns: int = 0  # turns spent on the active step
    plan_version: int = 0
    plan_source: str = ""
    handoffs: dict = field(default_factory=dict)  # "blocker|page" -> {asks, reply}, from "handoff" events
    handoff_open: str = ""  # the handoff question waiting for its reply
    mandate: list = field(default_factory=list)  # dictated commits the person confirmed once (mandate.py)
    risky_turns: int = 0  # turns the safety layer saw as risky (approved, refused or mandated), for done_gate.py
    batch: bool = False  # the task changes every/all/each of something: run it item by item (worklist.py)
    worklist: list | None = None  # [{item, status: todo|done, at: the list's url}] once the policy listed the items
    visited: list = field(default_factory=list)  # the page url of the last turns (guard.looping)
    rules: list = field(default_factory=list)  # [{area, dial, rules}]: the owner's words for this work (areas.py)
    attachments: list = field(default_factory=list)  # [{name, kind, path, text}]: files the person attached
    notes: list = field(default_factory=list)  # [{page, note, list?}]: read on earlier pages; untrusted (notes.py)
    trail: list = field(default_factory=list)  # ["clicked 'Log in' (now on /home)"]: the last steps by name, from "targets" events
    heard: list = field(default_factory=list)  # messages pages showed so far, so that each is noted once (notes.heard)
    commits: list = field(default_factory=list)  # [{press, page, item}]: risky steps that ran, from "committed" events (once.py)

    @classmethod
    def new(cls, task: str, model_name: str = "") -> "TaskState":
        return cls(task, task, 0, [], [], None, model_name, None)


def copy_into(target: TaskState, source: TaskState) -> None:
    """Make target show source's values (a read model kept in sync with the reducer)."""
    for item in fields(source):
        setattr(target, item.name, getattr(source, item.name))


def advance(state: TaskState, actions: list[Action], results: list[ActionResult]) -> None:
    """Record one turn's results through the reducer, in place."""
    from reducer import apply_results
    proposed = [{"type": a.type, "params": dict(a.params)} for a in actions]
    copy_into(state, apply_results(state, proposed, list(results)))
