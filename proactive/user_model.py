"""Model: what the person tends to do, as propositions with confidence.

A proposition is "when <condition> holds for an item, the person does <action>",
for example: when an email from karim@supplier.example.com arrives, forward it to
accounts@example.com. It is learned only from the person's own actions (audit
entries with actor "user", or a suggestion they accepted), never from page text
and never from the agent's own actions. Conditions are in conditions.py.

Evidence is counted per situation: an item with fixed features (an email as it
arrived, an order while it is pending and a month old). A situation is one trial
for every condition it meets once the person has had a chance at it (they were
active while it was open, acted on it, or it sat for SETTLE_HOURS), and one
success for the action they take on it, however late. For a habit with a window
(Fridays, evenings) only chances inside the window count:

    confidence = (successes + 0.5) / (trials + 1)      (a Jeffreys prior: half a success in one trial)

Prediction backs off from narrow to broad, like an n-gram model: the sender,
then the domain, then a word alone; an order's status. The first base with
MIN_TRIALS situations decides. A refinement of it (sender and a body word,
status and total) replaces its estimate only when its own record differs
clearly (a log-likelihood gain of GAIN), in either direction: "invoices that
say urgent go to the partner" and "large orders are not shipped". So "HR mail
is never forwarded" beats "mail about 'week' is forwarded", while a new
supplier's first invoice falls back to what the person does with invoices.

That confidence is what the person is told. What the agent decides with is
stricter. It asks whether they do it at the first chance, not only in the end:
an action on an item they had already looked past is a success they made wait,
and it does not count for an item that is new to them (a habit with a window
accounts for its waiting already). And it takes the Wilson lower bound of that
record, so two of two is worth less than nine of nine. A condition of two
features needs CONJUNCTION_SUPPORT sightings, and two dismissals with no accept
in between pause a belief for PAUSE_DAYS.

Counts decay with a half-life, so a changed habit (invoices now go to finance@)
overtakes the old one within days: an action they have not repeated since they
began another one on the same condition no longer counts against the new one. Dismissals lower a proposition for a week;
"never" switches it and its refinements off for good. Everything is plain JSON,
so the person can read and edit what the agent believes about them: forget drops
a belief's evidence (it can be learned again), wrong switches it off like "never".

The person can also be asked (questions.py, which reads the record of recent items in
history). What they say is kept on the proposition: "always" makes it as sure as
TOLD seen times out of TOLD; "only X" limits it, and everything narrower, to items
with X, where it is that sure; "something else" means the same action needs DOUBT
to be suggested for any item that belief covers. Doing something else with a matching item takes a "told" back.
"""
import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from proactive.conditions import cond_key, conditions, groups, habit_window, in_window, meets, sentence
from proactive.features import part_of_day, weekday_of

HALF_LIFE_DAYS = 10.0
SETTLE_HOURS = 48
MIN_TRIALS = 2
MIN_SUPPORT = 2
CONJUNCTION_SUPPORT = 3  # two features can be fitted to chance more easily than one
CAUTION = 0.8  # z of the Wilson lower bound the agent decides with
PAUSE_DAYS = 7
GAIN = 1.0  # log-likelihood a refinement must add over its base to replace it
TOLD = 4  # "Always" is worth this many times out of this many
DOUBT = 0.7  # the lower bound needed on those items after "something else decides it"
HISTORY = 400  # recent items remembered, for questions
SEP = " -> "  # a proposition's key: its condition, SEP, its action


def _hours(later: str, earlier: str) -> float:
    return (datetime.fromisoformat(later) - datetime.fromisoformat(earlier)).total_seconds() / 3600


def _decay(value: float, since: str, now: str) -> float:
    return value * 0.5 ** (max(0.0, _hours(now, since)) / 24 / HALF_LIFE_DAYS)


def lower_bound(successes: float, trials: float, z: float = CAUTION) -> float:
    """Wilson score interval, lower end: how often this happens, allowing for how little was seen."""
    if trials <= 0:
        return 0.0
    p, z2 = successes / trials, z * z
    spread = z * math.sqrt(p * (1 - p) / trials + z2 / (4 * trials * trials))
    return max(0.0, (p + z2 / (2 * trials) - spread) / (1 + z2 / trials))


def action_key(verb: str, params: dict) -> str:
    return verb + "".join(f" {k}={v}" for k, v in sorted(params.items()))


def _plainness(confidence: float, prop: "Proposition") -> tuple:
    """Sorts beliefs for reading: about someone or an order's status before a word alone, then the fewest parts."""
    names = set(prop.condition)
    return (names <= {"word", "body"}, len(names), "domain" in names, -confidence, prop.key)


def belief_id(prop_key: str) -> str:
    """A short id for a proposition, the same across restarts."""
    return hashlib.sha256(prop_key.encode("utf-8")).hexdigest()[:12]


@dataclass
class Proposition:
    condition: dict
    verb: str
    params: dict
    support: float = 0.0  # decayed count of times the person did it
    seen: int = 0  # raw count: a habit needs MIN_SUPPORT sightings before it is used at all
    updated: str = ""
    dismissals: list = field(default_factory=list)  # times the person dismissed it
    disabled: bool = False
    times: list = field(default_factory=list)  # when the person did it, for habit_window
    late: float = 0.0  # the part of support that came after they had looked past the item
    accepts: int = 0  # suggestions of this belief they accepted since the last undo
    undos: int = 0  # automatic actions of this belief they reversed
    accepted_at: str = ""
    told: str = ""  # what the person answered when asked: "always", or "only ..."
    only: dict = field(default_factory=dict)  # the feature they said decides it: without it, this is not suggested
    doubted: bool = False  # they said something else decides it
    asked: str = ""  # when they were last asked about it

    @property
    def needed(self) -> int:
        """Sightings before it is used at all."""
        return CONJUNCTION_SUPPORT if len(self.condition) > 1 else MIN_SUPPORT

    def paused(self, now: str) -> bool:
        since = [t for t in self.dismissals if t > self.accepted_at]
        return len(since) >= 2 and _hours(now, since[-1]) < 24 * PAUSE_DAYS

    @property
    def key(self) -> str:
        return cond_key(self.condition) + SEP + action_key(self.verb, self.params)

    @property
    def window(self) -> str | None:
        return habit_window(self.times)

    def refines(self, other: "Proposition") -> bool:
        """Same action, on a condition that includes the other's."""
        return (other.condition.items() <= self.condition.items()
                and action_key(self.verb, self.params) == action_key(other.verb, other.params))

    def text(self) -> str:
        act = {"forward": "forward it to {to}", "archive": "archive it", "delete": "delete it", "reply": "reply to it",
               "set_status": "mark it {to}"}[self.verb].format(**self.params)
        return sentence(self.condition, act, self.window)


class UserModel:
    def __init__(self):
        self.props: dict[str, Proposition] = {}
        self.trials: dict[str, list] = {}  # condition key -> [situations seen, updated]
        self.judged: dict[str, dict] = {}  # condition key -> {"any" or window: [situations with a chance, updated]}
        self.open: dict[str, dict] = {}  # item key -> its current situation
        self.settled: dict[str, dict] = {}  # item key -> how it settled, so an undo can be retracted
        self.known_since = ""  # when the agent first watched this person
        self.acts: set[str] = set()  # every action the person has been seen to take
        self.history: dict[str, dict] = {}  # item (and order status) -> {"feats", "did", "chance"}, newest HISTORY

    # perceive -------------------------------------------------------------
    def _add(self, table: dict, key: str, now: str) -> None:
        count, since = table.get(key, [0.0, now])
        table[key] = [_decay(count, since, now) + 1, now]

    def see(self, item: str, feats: dict, now: str) -> bool:
        """Register an item's current situation. True when it is new (a trigger)."""
        current = self.open.get(item)
        if current and current["feats"] == feats:
            return False
        keys = [cond_key(c) for c in conditions(feats)]  # a changed item is a new situation
        past = item + ("/" + feats["status"] if "status" in feats else "")
        self.open[item] = {"feats": feats, "since": now, "keys": keys, "judged": [], "passed": [], "past": past}
        self.history[past] = {"did": "", "chance": False, **self.history.pop(past, {}), "feats": feats}
        while len(self.history) > HISTORY:
            self.history.pop(next(iter(self.history)))
        for key in keys:
            self._add(self.trials, key, now)
        return True

    def _judge(self, situation: dict, windows: list, now: str) -> None:
        self.history.get(situation.get("past"), {}).update(chance=True)
        for window in windows:
            if window in situation["judged"]:
                continue
            situation["judged"].append(window)
            for key in situation["keys"]:
                self._add(self.judged.setdefault(key, {}), window, now)

    def active(self, now: str) -> None:
        """The person is here: every item still open has had a chance, at this day and part of day."""
        session = [now[:10], weekday_of(now), part_of_day(now)]
        for situation in self.open.values():
            self._judge(situation, ["any", *session[1:]], now)
            if session not in situation["passed"]:
                situation["passed"] = [*situation["passed"], session][-40:]

    def passed_over(self, item: str) -> bool:
        return bool(self.open.get(item, {}).get("judged"))

    def expire(self, now: str, still_open: set) -> None:
        for item, situation in list(self.open.items()):
            if item not in still_open:
                self.open.pop(item)  # gone without a recorded action (e.g. handled elsewhere)
            elif _hours(now, situation["since"]) >= SETTLE_HOURS:
                self._judge(situation, ["any"], now)  # it sat untouched; a later action still counts

    def settle(self, item: str, verb, params: dict, now: str, auto: bool = False) -> None:
        """auto: the agent did it, so its time says nothing about when the person does it."""
        situation = self.open.pop(item, None)
        if not situation or not verb:
            return
        self._judge(situation, ["any", weekday_of(now), part_of_day(now)], now)
        self.settled[item] = {"feats": situation["feats"], "verb": verb, "params": dict(params), "auto": auto}
        self.history.get(situation.get("past"), {}).update(did=action_key(verb, params), feats=situation["feats"])
        self._contradict(situation["feats"], action_key(verb, params))
        here = (now[:10], part_of_day(now))
        passed = sorted({(day, part) for date, day, part in situation["passed"] if (date, part) != here})
        self.acts.add(action_key(verb, params))
        for cond in conditions(situation["feats"]):
            prop = self.props.setdefault(cond_key(cond) + SEP + action_key(verb, params), Proposition(cond, verb, dict(params)))
            prop.late = _decay(prop.late, prop.updated or now, now) + bool(passed and not auto)
            prop.support = _decay(prop.support, prop.updated or now, now) + 1
            prop.seen += 1
            prop.updated = now
            if not auto:
                prop.times = [*prop.times, [now[:10], weekday_of(now), part_of_day(now), [list(p) for p in passed]]][-8:]

    def retract(self, item: str, now: str) -> None:
        """Undo the success counted when an item settled (an automatic action the person reversed)."""
        done = self.settled.pop(item, None)
        if not done:
            return
        past = item + ("/" + done["feats"]["status"] if "status" in done["feats"] else "")
        self.history.get(past, {}).update(did="")
        for cond in conditions(done["feats"]):
            prop = self.props.get(cond_key(cond) + SEP + action_key(done["verb"], done["params"]))
            if prop:
                prop.late = _decay(prop.late, prop.updated or now, now)
                prop.support = max(0.0, _decay(prop.support, prop.updated or now, now) - 1)
                prop.seen = max(0, prop.seen - 1)
                prop.updated = now
                if not done.get("auto"):
                    prop.times = prop.times[:-1]

    # predict --------------------------------------------------------------
    def _count(self, table: dict, key: str, now: str) -> float:
        count, since = table.get(key, [0.0, now])
        return _decay(count, since, now)

    def _rate(self, key: str, prop: Proposition | None, window: str | None, now: str, own: int,
              prompt: bool = True) -> tuple[float, float, float]:
        """(estimate, successes, trials) of one condition and action, with chances counted in the window.

        prompt: for an item new to them, leave out the times they did it only after looking past the item."""
        replaced = self._replaced(key.removesuffix(SEP), prop, now) if prop and not window else 0.0
        trials = max(0.0, self._count(self.judged.get(key.removesuffix(SEP), {}), window or "any", now) - own - replaced)
        late = prop.late if prop and prompt and not own and not window else 0.0
        support = _decay(prop.support - late, prop.updated or now, now) if prop else 0.0
        return min(1.0, (support + 0.5) / (trials + 1)), min(support, trials), trials

    def _replaced(self, condition: str, prop: Proposition, now: str) -> float:
        """Times they did something else here and have not since they began doing this: a changed habit's old action."""
        since, gone = min((t[0] for t in prop.times), default=""), 0.0
        for act in self.acts:
            other = self.props.get(condition + SEP + act)
            if other and other is not prop and other.times and since > max(t[0] for t in other.times):
                gone += _decay(other.support, other.updated or now, now)
        return gone

    def _recent_dismissals(self, prop: Proposition, now: str) -> int:
        return sum(1 for t in prop.dismissals if _hours(now, t) < 24 * 7 and in_window(t, prop.window))

    def confidence(self, prop: Proposition, now: str) -> float:
        key = cond_key(prop.condition)
        if prop.told and not prop.disabled:
            return self._told(prop, now)
        if prop.disabled or prop.seen < prop.needed or self._count(self.trials, key, now) < MIN_TRIALS:
            return 0.0
        return self._rate(key, prop, prop.window, now, 0, prompt=False)[0] * 0.5 ** self._recent_dismissals(prop, now)

    def _refined(self, base: str, known: list, act: str, now: str, own: int) -> tuple[float, Proposition | None]:
        """The base's estimate, or that of the refinement whose record differs most from it."""
        prop = self.props.get(base + act)
        if not prop or prop.disabled or prop.seen < prop.needed:
            return 0.0, None
        p = self._rate(base, prop, prop.window, now, own)[0]
        prior, best, chosen = min(0.95, max(0.05, p)), GAIN, (p, prop)
        for key in known:
            other = self.props.get(key + act)
            if other and (other.disabled or other.seen < other.needed):
                continue
            q, s, n = self._rate(key, other, (other or prop).window, now, own)
            if n < MIN_TRIALS:
                continue
            q = min(q, 0.98)
            gain = s * math.log(q / prior) + (n - s) * math.log((1 - q) / (1 - prior))
            if gain > best:
                best, chosen = gain, (q, other) if other else (0.0, None)
        return chosen

    def _estimate(self, levels: list, act: str, now: str, own: int) -> tuple[float, Proposition | None]:
        for base, known in levels:
            if base:
                return self._refined(base, known, act, now, own)
            found = [(key, self.props.get(key + act)) for key in known]
            usable = [(self._rate(key, p, p.window, now, own)[0], p) for key, p in found
                      if p and not p.disabled and p.seen >= p.needed]
            if usable:
                return max(usable, key=lambda pair: pair[0])
        return 0.0, None

    def predict(self, feats: dict, now: str, own: bool = False) -> tuple[float, Proposition | None]:
        """The person's most likely next action on an item: (probability it can be relied on, proposition).

        own: this item was already passed over, and its own trial is left out (its outcome is not known yet)."""
        def known(cond):
            key = cond_key(cond)
            return key if self._count(self.trials, key, now) >= MIN_TRIALS else None

        levels, met = [], []  # per group: its base (if it has enough evidence) and the known conditions under it
        for base, more in groups(feats):
            top, rest = base and known(base), [k for k in map(known, more) if k]
            met += ([top] if top else []) + rest
            if not base or top:
                levels.append((top and top + SEP, [k + SEP for k in rest]))
        best, best_p = None, 0.0
        for act in sorted({key.rpartition(SEP)[2] for key, p in self.props.items() if p.seen >= MIN_SUPPORT}):
            prop = self._estimate(levels, act, now, int(own))[1]
            if not prop or prop.paused(now):
                continue
            rate = self._rate(cond_key(prop.condition) + SEP, prop, prop.window, now, int(own))
            p = lower_bound(rate[1], rate[2])
            if p > best_p and self.allowed(prop, feats, p):
                # a dismissal counts against the action wherever this item's prediction comes from
                related = (self.props.get(key + SEP + act) for key in met)
                p *= 0.5 ** sum(self._recent_dismissals(r, now) for r in related if r and r.dismissals)
                if p > best_p:
                    best, best_p = prop, p
        for prop in self.props.values():  # what the person said themselves
            if prop.told and not prop.disabled and not prop.paused(now) and meets(prop.condition, feats):
                p = self._told(prop, now)
                if p > best_p and self.allowed(prop, feats, p):
                    best, best_p = prop, p
        return best_p, best

    def _told(self, prop: Proposition, now: str) -> float:
        return lower_bound(TOLD, TOLD) * 0.5 ** self._recent_dismissals(prop, now)

    def allowed(self, prop: Proposition, feats: dict, p: float) -> bool:
        """No answer of the person's speaks against using this proposition on this item."""
        act = action_key(prop.verb, prop.params)
        for rule in self.props.values():
            if not (rule.only or rule.doubted) or action_key(rule.verb, rule.params) != act or not meets(rule.condition, feats):
                continue
            if rule.only and not meets(rule.only, feats):
                return False
            if rule.doubted and not prop.told and p < DOUBT:
                return False
        return True

    # answers to questions (questions.py) ----------------------------------------
    def told_always(self, prop: Proposition) -> None:
        prop.told, prop.dismissals = "always", []

    def told_only(self, prop: Proposition, feature: dict, label: str, now: str) -> None:
        """The narrower belief takes the broad one's place."""
        prop.only = dict(feature)
        cond = {**prop.condition, **feature}
        narrow = self.props.setdefault(cond_key(cond) + SEP + action_key(prop.verb, prop.params),
                                       Proposition(cond, prop.verb, dict(prop.params), updated=now))
        narrow.told, narrow.disabled, narrow.dismissals, narrow.asked = label, False, [], now

    def _contradict(self, feats: dict, act: str) -> None:
        """Habits change: a "told" belief is withdrawn when they do something else with an item it covers,
        and an "only X" limit when they do the limited action without X."""
        for prop in list(self.props.values()):
            if not meets(prop.condition, feats):
                continue
            same = action_key(prop.verb, prop.params) == act
            if prop.only and same and not meets(prop.only, feats):
                prop.only = {}
            if prop.told and not same:
                prop.told = ""
                for other in self.props.values():
                    if other.only and prop.refines(other) and {**other.condition, **other.only} == prop.condition:
                        other.only = {}

    # feedback -------------------------------------------------------------
    def dismiss(self, prop: Proposition, now: str) -> None:
        prop.dismissals.append(now)

    def accept(self, prop: Proposition, now: str) -> None:
        prop.accepts += 1
        prop.accepted_at = now

    def undone(self, prop: Proposition, now: str) -> None:
        """An automatic action was reversed: a dismissal, and the trust to act alone is earned again."""
        prop.accepts, prop.undos = 0, prop.undos + 1
        self.dismiss(prop, now)

    def never(self, prop: Proposition) -> None:
        for other in self.props.values():
            if other.refines(prop):
                other.disabled, other.told = True, ""

    def beliefs(self, now: str, floor: float = 0.3, ids: bool = False) -> list:
        """What the agent believes, for the person to read: one condition per action, the simplest of the surest.

        (confidence, text) pairs; with ids, {"id", "confidence", "text"} dicts, the id being what forget and wrong take."""
        found: dict[str, list] = {}
        for prop in self.props.values():
            c = self.confidence(prop, now)
            if c >= floor and not (prop.only or prop.doubted or prop.told):
                found.setdefault(action_key(prop.verb, prop.params), []).append((c, prop))
        best = []
        for rows in found.values():
            top = max(c for c, _ in rows)
            c, prop = min((r for r in rows if r[0] >= top - 0.05), key=lambda r: _plainness(*r))
            best.append((round(c, 2), prop.text(), belief_id(prop.key)))
        for prop in self.props.values():  # everything they answered, in their words
            said = "never" if prop.asked and prop.disabled else prop.told or (
                "only sometimes, something else decides it" if prop.doubted else "")
            if said and prop.asked and not prop.only:
                best.append((round(self.confidence(prop, now), 2), f"{prop.text()} You told me: {said}.", belief_id(prop.key)))
        ordered = sorted(best, reverse=True)
        return [{"id": i, "confidence": c, "text": t} for c, t, i in ordered] if ids else [(c, t) for c, t, _ in ordered]

    # editing (by the person) --------------------------------------------------
    def _by_id(self, ident: str) -> Proposition | None:
        return next((p for p in self.props.values() if belief_id(p.key) == ident), None)

    def forget(self, ident: str) -> str | None:
        """Drop a belief's evidence, and its refinements'; returns its proposition key, or None for an unknown id.

        The propositions stay, empty, because open suggestions refer to them. A condition's counts go too
        unless another belief with the same condition still rests on it."""
        prop = self._by_id(ident)
        if not prop:
            return None
        for other in [p for p in self.props.values() if p.refines(prop)]:
            other.support, other.seen, other.updated, other.dismissals, other.times = 0.0, 0, "", [], []
            other.late, other.accepts, other.accepted_at = 0.0, 0, ""
            other.told, other.only, other.doubted, other.asked = "", {}, False, ""
            if not any(p.seen for p in self.props.values() if p.condition == other.condition):
                self.trials.pop(cond_key(other.condition), None)
                self.judged.pop(cond_key(other.condition), None)
        return prop.key

    def wrong(self, ident: str) -> str | None:
        """Switch a belief off for good, like "never"; returns its proposition key, or None for an unknown id."""
        prop = self._by_id(ident)
        if not prop:
            return None
        self.never(prop)
        return prop.key

    # storage --------------------------------------------------------------
    def save(self, path: Path) -> None:
        data = {"props": [asdict(p) for p in self.props.values()], "trials": self.trials, "judged": self.judged,
                "open": self.open, "settled": self.settled, "known_since": self.known_since, "history": self.history}
        Path(path).write_text(json.dumps(data, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "UserModel":
        model = cls()
        if Path(path).exists():
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            for row in data["props"]:
                prop = Proposition(**row)
                model.props[prop.key] = prop
                model.acts.add(action_key(prop.verb, prop.params))
            model.trials, model.settled = data["trials"], data.get("settled", {})
            model.known_since = data.get("known_since", "")
            model.history = data.get("history", {})
            model.judged = data.get("judged") or {k: {"any": list(v)} for k, v in data["trials"].items()}
            model.open = {k: v for k, v in data["open"].items() if "keys" in v}  # older files: seen again next tick
        return model
