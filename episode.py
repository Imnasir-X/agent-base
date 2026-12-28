"""Episode lifecycle: a small state machine whose status changes only through events.

    CREATED -> RUNNING -> COMPLETED
                  |  ^
                  v  |  (answered / approved / rejected)
         WAITING_FOR_HUMAN
                  |
                  v
    RUNNING or WAITING_FOR_HUMAN -> STOPPED (always with a reason)

An Episode bundles everything one run owns: its state (rebuilt by the reducer),
its append-only event log, its settings, and the read models to keep in sync
(the caller's TaskState). Nothing about a run lives in a module global, so two
episodes can run side by side.
"""
import uuid
from dataclasses import dataclass, field, replace

from events import Event, EventLog
from reducer import reduce
from settings import Settings
from state import TaskState, copy_into

CREATED, RUNNING, WAITING, COMPLETED, STOPPED = "created", "running", "waiting_for_human", "completed", "stopped"
TRANSITIONS = {
    CREATED: {RUNNING, STOPPED},
    RUNNING: {WAITING, COMPLETED, STOPPED},
    WAITING: {RUNNING, STOPPED},
    COMPLETED: set(),
    STOPPED: set(),
}


class IllegalTransition(RuntimeError):
    pass


@dataclass
class Episode:
    state: TaskState
    log: EventLog
    settings: Settings
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    mirrors: list = field(default_factory=list)  # read models updated after every event
    stop_requested: bool = False  # set from outside (a Stop button); the loop stops before its next turn

    @property
    def status(self) -> str:
        return self.state.status

    def emit(self, kind: str, **data) -> Event:
        """Append one event, then fold it into the state. The only way state changes."""
        event = self.log.append(kind, **data)
        self.state = reduce(self.state, event)
        for mirror in self.mirrors:
            copy_into(mirror, self.state)
        return event

    def move(self, status: str, reason: str | None = None, **data) -> Event:
        if status not in TRANSITIONS[self.status]:
            raise IllegalTransition(f"{self.status} -> {status}")
        return self.emit("status", status=status, reason=reason, **data)

    @property
    def finished(self) -> bool:
        return self.status in (COMPLETED, STOPPED)


def start(state: TaskState, settings: Settings | None = None, log: EventLog | None = None,
          mirror: bool = True, mandate: list | None = None, rules: list | None = None,
          attachments: list | None = None) -> Episode:
    """A new episode from a caller's TaskState. With mirror, that object tracks the episode's state.
    mandate: dictated commits the person already confirmed (mandate.parse), bound to their exact text.
    rules: the owner's rules and dial for the task's areas (areas.brief), shown to the policy every turn.
    attachments: files the person attached (attachments.for_model): pictures and document excerpts for the policy."""
    begin = replace(state, status=CREATED, stop_reason=None, proposed=[])
    episode = Episode(begin, log or EventLog(), settings or Settings())
    if mirror:
        episode.mirrors.append(state)
        copy_into(state, episode.state)
    if mandate:
        episode.emit("mandate", items=mandate)
    if rules:
        episode.emit("rules", items=rules)
    if attachments:
        episode.emit("attachments", items=attachments)
    return episode


def rebuild(initial: TaskState, events: list[Event]) -> TaskState:
    """Replay events onto a starting state: the reducer's guarantee, usable from a log file."""
    current = replace(initial, status=CREATED)
    for event in events:
        current = reduce(current, event)
    return current
