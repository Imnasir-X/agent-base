"""The proactive agent: perceive, model, predict, decide, act, learn from feedback.

tick() is the trigger handler. Call it whenever something may have happened
(new audit entries: mail arrived, an order came in, the person did something)
and on a timer (orders age, situations settle). One tick:

  1 perceive  read new audit entries; the person's own actions become evidence,
              their forwards become known information flows, undos are noted
  2 model     register every open item's current situation (new ones trigger)
              (and note the person's forwards: with no answer in days, a reminder is offered, followups.py)
              (and note the person's forwards: with no answer in days, a reminder is offered, followups.py)
  3 predict   the person's likely next action on each triggered or deferred item,
              on items waiting for a habit's time, and, each part of the day, on
              every open item (a habit may have been learned since it arrived)
  4 decide    the interrupt gate: quiet | suggest | auto | defer
     ask       an uncertain belief is put to the person as a question (questions.py), answered with answer()
  5 act       auto actions run at once (api executor, actor "agent"); suggestions
              wait for feedback(): accept runs them, dismiss and never teach. Like
              ones share a card (cards.py), and the card is answered as a whole
Every step is written to an append-only event log, like the reactive loop's.

The reactive GUI agent is this agent's hands: handoff.gui_task turns an
accepted suggestion into a task for runtime.run.
"""
from dataclasses import dataclass, field
from datetime import datetime

from events import EventLog
from proactive import cards, gate, handoff, questions
from proactive.conditions import in_window
from proactive.features import describe, open_items, part_of_day, user_action
from proactive.followups import FollowUps, answers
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
    batch: int = 0  # the card it is on: the id of the card's first suggestion
    what: str = ""  # the item, described as it was when this was made
    who: str = ""  # a mail's sender

    def __post_init__(self):
        self.batch = self.batch or self.id


class ProactiveAgent:
    def __init__(self, store, model: UserModel | None = None, log: EventLog | None = None, permissions=None,
                 executor=None, decide=None, asks: bool = True):
        self.store, self.model, self.decide = store, model or UserModel(), decide or gate.decide
        self.log, self.permissions = log or EventLog(), permissions
        self.execute = executor or (lambda s: handoff.api_execute(self.store, s))
        self.cursor, self.last_active = len(store.audit), ""
        self.flows: set[tuple[str, str]] = set()  # (sender domain, recipient) the person forwarded themselves
        self.suggestions: dict[int, Suggestion] = {}
        self.asks, self.questions, self.tried = asks, {}, ("", "")  # id -> questions.Question
        self.deferred: set[str] = set()
        self.held: dict[str, str] = {}  # item -> the window its habit waits for
        self.period = ("", "")  # (date, part of day) when all open items were last considered
        self.handled: set[str] = set()  # replied or forwarded: still in the inbox, but done
        self.followups = FollowUps()

    def emit(self, kind: str, **data) -> None:
        self.log.append(kind, at=self.store.clock, **data)

    # 1 perceive -----------------------------------------------------------
    def _perceive(self, now: str) -> None:
        entries, self.cursor = self.store.audit[self.cursor:], len(self.store.audit)
        here = False
        for entry in entries:
            self._follow(entry)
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
                if not same and s.prop in self.model.props:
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
                first = all(m.status != "undone" for m in cards.members(self.suggestions, s.id))
                s.status = "undone"
                self.model.retract(s.item, entry["at"])  # take back the silent approval it was counted as
                if first:  # the belief is dismissed once per card, however many of its actions are undone
                    self.model.undone(self.model.props[s.prop], entry["at"])
                self.emit("feedback", suggestion=s.id, reply="undo")

    def _follow(self, entry: dict) -> None:
        if entry["action"] != "insert" or entry["app"] != "mail":
            return
        self.followups.see(entry, self.store.tables["mail"]["messages"])
        for s in self.suggestions.values():  # an answer closes a reminder still waiting
            if s.verb == "remind" and s.status == "open" and answers(entry, s.params["to"], self._message(s.item).get("subject", "")):
                s.status = "expired"

    def _message(self, item: str) -> dict:
        return self.store.tables["mail"]["messages"].get(int(item.partition(":")[2])) or {}

    def _domain(self, item: str) -> str:
        message = self._message(item)
        return str(message.get("from_addr") or "").lower().rpartition("@")[2]

    def _open_for(self, item: str) -> list[Suggestion]:
        return [s for s in self.suggestions.values() if s.item == item and s.status == "open"]

    # 2-5 ------------------------------------------------------------------
    def tick(self) -> list[Suggestion]:
        """Handle a trigger. Returns the suggestions and automatic actions made in this tick."""
        with self.store.lock:
            now = self.store.clock
            self.model.known_since = self.model.known_since or now
            self._perceive(now)
            items = {k: v for k, v in open_items(self.store.tables, now).items() if k not in self.handled}
            fresh = [item for item, feats in items.items() if self.model.see(item, feats, now)]
            self.model.expire(now, set(items))
            for s in self.suggestions.values():
                if s.status == "open" and s.item not in items and s.verb != "remind":  # its mail is already handled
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
            made += self._remind(now)
            self._ask(now)
            return made

    def _ask(self, now: str) -> None:
        for q in self.questions.values():  # a question does not outlive its belief
            prop = self.model.props.get(q.prop)
            if q.status == "open" and (not prop or prop.disabled or not prop.seen):
                q.status = "expired"
        if not self.asks or self.tried == (now[:10], part_of_day(now)) or any(q.status == "open" for q in self.questions.values()):
            return
        if gate.busy(self._context(now)):
            return
        self.tried = (now[:10], part_of_day(now))  # looked for once each part of the day: it reads the whole record
        used = {s.prop for s in self.suggestions.values()}
        prop = questions.choose(self.model, self._context(now), self.permissions or gate.PERMISSIONS, used)
        if prop:
            prop.asked = now
            q = questions.build(len(self.questions) + 1, prop, now)
            self.questions[q.id] = q
            self.emit("ask", question=q.id, belief=q.belief, text=q.text)

    def answer(self, question_id: int, option_id: str) -> bool:
        """The person's answer to a question; False when there is no such open question or option."""
        with self.store.lock:
            q = self.questions.get(question_id)
            if not q or not questions.answer(self.model, q, option_id, self.store.clock):
                return False
            self.emit("answer", question=question_id, option=option_id)
            for s in self.suggestions.values():  # a card must not outlive what they just said
                prop, situation = self.model.props.get(s.prop), self.model.open.get(s.item)
                if s.status == "open" and prop and (prop.disabled or (
                        situation and not self.model.allowed(prop, situation["feats"], s.p))):
                    s.status = "expired"
            return True

    def _remind(self, now: str) -> list[Suggestion]:
        made = []
        for item, to, subject in self.followups.due(now):
            params, prop = {"to": to}, f"followup:{to}"
            joins = cards.joinable(self.suggestions, "remind", params, prop, False, self.last_active)
            decision = self.decide("remind", 1.0, self._context(now, joins=bool(joins)), self.permissions)
            if decision.kind != "suggest":
                continue  # busy, over budget or not wanted: it stays waiting
            del self.followups.waiting[(item, to)]
            text = f"No answer yet to your forward of \"{subject}\" to {to}. Remind them?"
            made.append(self._offer(item, "remind", params, 1.0, prop, text, now, joins=joins))
        return made

    def _unproven(self, now: str, prop) -> bool:
        """Not yet to be acted on alone: the agent is new to the person, or they have not said yes often enough."""
        known = datetime.fromisoformat(now) - datetime.fromisoformat(self.model.known_since or now)
        return known.days < gate.CALIBRATION_DAYS or prop.accepts < gate.AUTO_ACCEPTS

    def _context(self, now: str, **more) -> gate.Context:
        shown = len({s.batch for s in self.suggestions.values() if not s.auto and s.created[:10] == now[:10]})
        shown += sum(q.created[:10] == now[:10] for q in self.questions.values())
        return gate.Context(now, self.last_active, shown, **more)

    def _offer(self, item, verb, params, p, prop, text, now, auto=False, new_flow=False, joins=0) -> Suggestion:
        sid = len(self.suggestions) + 1
        who = self._message(item).get("from_name", "") if item.startswith("mail:") else ""
        s = Suggestion(sid, item, verb, dict(params), round(p, 3), prop, text, now, auto, new_flow,
                       batch=joins or sid, what=describe(self.store.tables, item), who=who)
        self.suggestions[sid] = s
        if not auto:
            self.emit("suggest", suggestion=sid, card=s.batch, item=item, verb=verb, params=s.params, p=s.p, text=text)
        return s

    def _consider(self, item: str, feats: dict, now: str, fresh: bool, sweep: bool) -> list[Suggestion]:
        if self._open_for(item):
            return []
        p, prop = self.model.predict(feats, now, self.model.passed_over(item))
        if not prop or (not fresh and any((s.item, s.verb) == (item, prop.verb) for s in self.suggestions.values())):
            return []  # nothing to say, or it was offered for this item before: only a change to the item reopens it
        if sweep and not prop.window and self.model.passed_over(item):
            return []  # they saw it and left it, and this is not a habit they wait with
        new_flow = prop.verb == "forward" and (feats.get("domain"), prop.params.get("to")) not in self.flows
        early = not in_window(now, prop.window)
        vague = set(prop.condition) <= {"word", "body"}
        card = (prop.verb, prop.params, prop.key)
        joins = 0 if new_flow else cards.joinable(self.suggestions, *card, False, self.last_active)
        context = self._context(now, new_flow=new_flow, early=early, vague=vague, joins=bool(joins),
                                unproven=self._unproven(now, prop))
        decision = self.decide(prop.verb, p, context, self.permissions)
        self.emit("predict", item=item, verb=prop.verb, params=prop.params, p=round(p, 3), belief=prop.text())
        self.emit("gate", item=item, decision=decision.kind, reason=decision.reason, utility=decision.utility)
        if decision.reason == "habit_time":
            self.held[item] = prop.window
        elif decision.kind == "defer":
            self.deferred.add(item)
        if decision.kind not in ("suggest", "auto"):
            return []
        auto = decision.kind == "auto"
        if auto:
            joins = 0 if new_flow else cards.joinable(self.suggestions, *card, True, self.last_active)
        s = self._offer(item, prop.verb, prop.params, p, prop.key, self._text(item, prop.verb, prop.params, new_flow), now,
                        auto, new_flow, joins)
        if auto:
            s.status = "done" if self.execute(s) else "expired"
            if s.status == "done":
                self.model.settle(item, s.verb, s.params, now, auto=True)  # not undone counts as accepted; an undo retracts it
            self.emit("act", suggestion=s.id, card=s.batch, item=item, verb=s.verb, params=s.params, auto=True, status=s.status)
        return [s]

    def _text(self, item, verb, params, new_flow) -> str:
        what = describe(self.store.tables, item)
        text = {"archive": f"Archive {what}?", "delete": f"Delete {what}?", "forward": f"Forward {what} to {params.get('to')}?",
                "set_status": f"Mark {what} as {params.get('to')}?"}.get(verb, f"{verb} {what}?")
        return text + (" (you have never sent this sender's mail there)" if new_flow else "")

    # feedback -------------------------------------------------------------
    def feedback(self, sid: int, reply: str, seen: int = 0) -> bool:
        """The person's answer to a card (any of its suggestion ids): accept, dismiss or never.

        Accept acts on every item of the card that is still as it was, one by one; dismiss and never are
        about the belief, so they count once. True when an accepted action ran.
        seen: how many items the card showed when the person answered (0: all). Items that joined the
        card after that are not answered: they move to a card of their own."""
        with self.store.lock:
            waiting, now = [s for s in cards.members(self.suggestions, sid) if s.status == "open"], self.store.clock
            waiting.sort(key=lambda s: s.id)
            if seen and len(waiting) > seen:
                rest, waiting = waiting[seen:], waiting[:seen]
                for s in rest:
                    s.batch = rest[0].id
            if not waiting:
                return False
            self.emit("feedback", suggestion=waiting[0].batch, reply=reply, count=len(waiting))
            if reply == "accept":
                ran = []
                for s in waiting:
                    s.status = "running"
                    ran.append(self.execute(s))
                    self.finish(s.id, ran[-1], failed="expired")
                return any(ran)
            prop = self.model.props.get(waiting[0].prop)  # a reminder has no belief behind it
            if prop:
                if reply == "never":
                    self.model.never(prop)
                self.model.dismiss(prop, now)
            elif reply == "never":
                self.followups.muted.add(waiting[0].params["to"])
            for s in waiting:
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
            earlier = any(m.status == "accepted" for m in cards.members(self.suggestions, sid) if m.id != sid)
            s.status = "accepted" if ran else failed
            if ran and not earlier and s.prop in self.model.props:  # a card is one yes, however many items
                self.model.accept(self.model.props[s.prop], now)
            if ran and s.verb != "remind":
                self.model.settle(s.item, s.verb, s.params, now)  # the person chose this action
                if s.verb in ("forward", "reply"):
                    self.handled.add(s.item)
                if s.verb == "forward":
                    self.flows.add((self._domain(s.item), s.params["to"]))
            self.emit("act", suggestion=sid, item=s.item, verb=s.verb, params=s.params, auto=False, status=s.status)
