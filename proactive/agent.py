"""The proactive agent: perceive, model, predict, decide, act, learn from feedback.

tick() is the trigger handler. Call it whenever something may have happened
(new audit entries: mail arrived, an order came in, the person did something)
and on a timer (orders age, situations settle). One tick:

  1 perceive  read new audit entries; the person's own actions become evidence,
              their forwards become known information flows, undos are noted
  2 model     register every open item's current situation (new ones trigger)
  3 predict   the person's likely next action on each triggered or deferred item,
              on items waiting for a habit's time, and, each part of the day, on
              every open item (a habit may have been learned since it arrived)
  4 decide    the interrupt gate: quiet | suggest | auto | defer
  5 act       auto actions run at once (api executor, actor "agent"); suggestions
              wait for feedback(): accept runs them, dismiss and never teach
Every step is written to an append-only event log, like the reactive loop's.

The reactive GUI agent is this agent's hands: handoff.gui_task turns an
accepted suggestion into a task for runtime.run.
"""
from dataclasses import dataclass, field

from events import EventLog
from proactive import gate, handoff
from proactive.conditions import in_window
from proactive.features import describe, open_items, part_of_day, user_action
from proactive.user_model import UserModel


@dataclass
class Suggestion:
    id: int
    item: str
    verb: str
    params: dict
    p: float
    prop: str
    text: str
    created: str
    auto: bool = False
    new_flow: bool = False
    status: str = "open"  # open | running | accepted | failed | dismissed | never | done_by_person | expired | done | undone
    notes: list = field(default_factory=list)


class ProactiveAgent:
    def __init__(self, store, model: UserModel | None = None, log: EventLog | None = None, permissions=None,
                 executor=None, decide=None):
        self.store, self.model, self.decide = store, model or UserModel(), decide or gate.decide
        self.log, self.permissions = log or EventLog(), permissions
        self.execute = executor or (lambda s: handoff.api_execute(self.store, s))
        self.cursor, self.last_active = len(store.audit), ""
        self.flows: set[tuple[str, str]] = set()  # (sender domain, recipient) the person forwarded themselves
        self.suggestions: dict[int, Suggestion] = {}
        self.deferred: set[str] = set()
        self.held: dict[str, str] = {}  # item -> the window its habit waits for
        self.period = ("", "")  # (date, part of day) when all open items were last considered
        self.handled: set[str] = set()  # replied or forwarded: still in the inbox, but done

    def emit(self, kind: str, **data) -> None:
        self.log.append(kind, at=self.store.clock, **data)

    # 1 perceive -----------------------------------------------------------
    def _perceive(self, now: str) -> None:
        entries, self.cursor = self.store.audit[self.cursor:], len(self.store.audit)
        here = False
        for entry in entries:
            if entry["actor"] != "user":
                continue  # the agent's own actions and the world's are never evidence about the person
            self.last_active, here = entry["at"], True
            self._undo(entry)
            found = user_action(entry)
            if not found:
                continue
            item, verb, params = found
            if verb == "forward":
                self.flows.add((self._domain(item), params["to"]))
            self.emit("observe", item=item, verb=verb, params=params)
            for s in self._open_for(item):
                same = (s.verb, s.params) == (verb, params)
                s.status = "done_by_person" if same else "dismissed"
                if not same:
                    self.model.dismiss(self.model.props[s.prop], now)
            self.model.settle(item, verb, params, entry["at"])
            if verb in ("forward", "reply"):
                self.handled.add(item)
        if here:
            self.model.active(now)  # whatever is still open, they passed over

    def _undo(self, entry: dict) -> None:
        """The person moved a message the agent archived or deleted back to the inbox: the auto action was wrong."""
        change = entry["changes"].get("folder") if (entry["app"], entry["table"]) == ("mail", "messages") else None
        if not change or change[1] != "inbox":
            return
        for s in self.suggestions.values():
            if s.auto and s.status == "done" and s.item == f"mail:{entry['id']}":
                s.status = "undone"
                prop = self.model.props[s.prop]
                self.model.retract(s.item, entry["at"])  # take back the silent approval it was counted as
                self.model.dismiss(prop, entry["at"])
                self.emit("feedback", suggestion=s.id, reply="undo")

    def _domain(self, item: str) -> str:
        message = self.store.tables["mail"]["messages"].get(int(item.partition(":")[2])) or {}
        return str(message.get("from_addr") or "").lower().rpartition("@")[2]

    def _open_for(self, item: str) -> list[Suggestion]:
        return [s for s in self.suggestions.values() if s.item == item and s.status == "open"]

    # 2-5 ------------------------------------------------------------------
    def tick(self) -> list[Suggestion]:
        """Handle a trigger. Returns the suggestions and automatic actions made in this tick."""
        with self.store.lock:
            now = self.store.clock
            self._perceive(now)
            items = {k: v for k, v in open_items(self.store.tables, now).items() if k not in self.handled}
            fresh = [item for item, feats in items.items() if self.model.see(item, feats, now)]
            self.model.expire(now, set(items))
            for s in self.suggestions.values():
                if s.status == "open" and s.item not in items:
                    s.status = "expired"
            again = self.deferred | {item for item, window in self.held.items() if in_window(now, window)}
            sweep = set()
            if self.period != (now[:10], part_of_day(now)):
                self.period, sweep = (now[:10], part_of_day(now)), set(items) - again - set(fresh)
                again |= sweep
            made = []
            for item in sorted(set(fresh) | (again & set(items))):
                self.deferred.discard(item)
                self.held.pop(item, None)
                if item in fresh:
                    self.emit("trigger", item=item, feats=items[item])
                made += self._consider(item, items[item], now, item in fresh, item in sweep)
            return made

    def _consider(self, item: str, feats: dict, now: str, fresh: bool, sweep: bool) -> list[Suggestion]:
        if self._open_for(item):
            return []
        p, prop = self.model.predict(feats, now, self.model.passed_over(item))
        if not prop or (not fresh and any((s.item, s.verb) == (item, prop.verb) for s in self.suggestions.values())):
            return []  # nothing to say, or it was offered for this item before: only a change to the item reopens it
        if sweep and not prop.window and self.model.passed_over(item):
            return []  # they saw it and left it, and this is not a habit they wait with
        new_flow = prop.verb == "forward" and (feats.get("domain"), prop.params.get("to")) not in self.flows
        shown = sum(1 for s in self.suggestions.values() if not s.auto and s.created[:10] == now[:10])
        early = not in_window(now, prop.window)
        vague = set(prop.condition) <= {"word", "body"}
        context = gate.Context(now, self.last_active, shown, new_flow, early, vague)
        decision = self.decide(prop.verb, p, context, self.permissions)
        self.emit("predict", item=item, verb=prop.verb, params=prop.params, p=round(p, 3), belief=prop.text())
        self.emit("gate", item=item, decision=decision.kind, reason=decision.reason, utility=decision.utility)
        if decision.reason == "habit_time":
            self.held[item] = prop.window
        elif decision.kind == "defer":
            self.deferred.add(item)
        if decision.kind not in ("suggest", "auto"):
            return []
        s = Suggestion(len(self.suggestions) + 1, item, prop.verb, dict(prop.params), round(p, 3), prop.key,
                       self._text(item, prop.verb, prop.params, new_flow), now, decision.kind == "auto", new_flow)
        self.suggestions[s.id] = s
        if s.auto:
            s.status = "done" if self.execute(s) else "expired"
            if s.status == "done":
                self.model.settle(item, s.verb, s.params, now, auto=True)  # not undone counts as accepted; an undo retracts it
            self.emit("act", suggestion=s.id, item=item, verb=s.verb, params=s.params, auto=True, status=s.status)
        else:
            self.emit("suggest", suggestion=s.id, item=item, verb=s.verb, params=s.params, p=s.p, text=s.text)
        return [s]

    def _text(self, item, verb, params, new_flow) -> str:
        what = describe(self.store.tables, item)
        text = {"archive": f"Archive {what}?", "delete": f"Delete {what}?", "forward": f"Forward {what} to {params.get('to')}?",
                "set_status": f"Mark {what} as {params.get('to')}?"}.get(verb, f"{verb} {what}?")
        return text + (" (you have never sent this sender's mail there)" if new_flow else "")

    # feedback -------------------------------------------------------------
    def feedback(self, sid: int, reply: str) -> bool:
        """The person's answer to a suggestion: accept, dismiss or never. True when an accepted action ran."""
        with self.store.lock:
            s, now = self.suggestions[sid], self.store.clock
            if s.status != "open":
                return False
            prop = self.model.props[s.prop]
            self.emit("feedback", suggestion=sid, reply=reply)
            if reply == "accept":
                s.status = "running"
                ran = self.execute(s)
                self.finish(sid, ran, failed="expired")
                return ran
            if reply == "never":
                self.model.never(prop)
            self.model.dismiss(prop, now)
            s.status = "never" if reply == "never" else "dismissed"
            return False

    def begin(self, sid: int) -> Suggestion | None:
        """The person accepted, and the action will be carried out elsewhere (the GUI agent): call finish() after."""
        with self.store.lock:
            s = self.suggestions[sid]
            if s.status != "open":
                return None
            self.emit("feedback", suggestion=sid, reply="accept")
            s.status = "running"
            return s

    def finish(self, sid: int, ran: bool, failed: str = "failed") -> None:
        """An accepted action is over: ran says whether it took effect (read from the data, not from the doer)."""
        with self.store.lock:
            s, now = self.suggestions[sid], self.store.clock
            s.status = "accepted" if ran else failed
            if ran:
                self.model.settle(s.item, s.verb, s.params, now)  # the person chose this action
                if s.verb in ("forward", "reply"):
                    self.handled.add(s.item)
                if s.verb == "forward":
                    self.flows.add((self._domain(s.item), s.params["to"]))
            self.emit("act", suggestion=sid, item=s.item, verb=s.verb, params=s.params, auto=False, status=s.status)
