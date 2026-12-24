"""Model: what the person tends to do, as propositions with confidence.

A proposition is "when <condition> holds for an item, the person does <action>",
for example: when an email from karim@supplier.example.com arrives, forward it to
accounts@example.com. It is learned only from the person's own actions (audit
entries with actor "user", or a suggestion they accepted), never from page text
and never from the agent's own actions.

Evidence is counted per situation: an item with fixed features (an email as it
arrived, an order while it is pending and a month old). A situation is one trial
for every condition it meets as soon as it is seen (counting only settled ones
would favour items the person acted on quickly), and one success for the action
the person takes on it, if any:

    confidence = (successes + 0.5) / (trials + 1)      (a Jeffreys prior: half a success in one trial)

Prediction backs off from narrow to broad, like an n-gram model: sender and a
subject word, the sender, domain and word, the domain, then a subject word. The first
level with MIN_TRIALS of evidence decides. So "HR mail is never forwarded" (the
sender level) beats "mail about 'week' is forwarded" (a word level), while a
new supplier's first invoice, with no sender evidence yet, falls back to what
the person does with invoices.

Counts decay with a half-life, so a changed habit (invoices now go to finance@)
overtakes the old one within days. Dismissals lower a proposition for a week;
"never" switches it off for good. Everything is plain JSON, so the person can
read and edit what the agent believes about them: forget drops a proposition's
evidence (it can be learned again), wrong switches it off like "never".
"""
import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

HALF_LIFE_DAYS = 10.0
SETTLE_HOURS = 48
MIN_TRIALS = 2
MIN_SUPPORT = 2


def _hours(later: str, earlier: str) -> float:
    return (datetime.fromisoformat(later) - datetime.fromisoformat(earlier)).total_seconds() / 3600


def _decay(value: float, since: str, now: str) -> float:
    return value * 0.5 ** (max(0.0, _hours(now, since)) / 24 / HALF_LIFE_DAYS)


def levels(feats: dict) -> list[list[dict]]:
    """The conditions an item meets, grouped from narrow to broad."""
    if feats["app"] == "mail":
        words = feats["words"]
        return [[{"sender": feats["sender"], "word": w} for w in words], [{"sender": feats["sender"]}],
                [{"domain": feats["domain"], "word": w} for w in words], [{"domain": feats["domain"]}], [{"word": w} for w in words]]
    return [[{"status": feats["status"], "age": feats["age"]}], [{"status": feats["status"]}]]


def conditions(feats: dict) -> list[dict]:
    return [cond for level in levels(feats) for cond in level]


def cond_key(cond: dict) -> str:
    return json.dumps(cond, sort_keys=True)


def action_key(verb: str, params: dict) -> str:
    return verb + "".join(f" {k}={v}" for k, v in sorted(params.items()))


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

    @property
    def key(self) -> str:
        return cond_key(self.condition) + " -> " + action_key(self.verb, self.params)

    def text(self) -> str:
        c, ages = self.condition, {"new": "under a week old", "week+": "over a week old", "month+": "over a month old"}
        if "status" in c or "age" in c:  # "an order is paid and over a month old"
            when = "an order is " + " and ".join(x for x in (c.get("status"), ages.get(c.get("age"), c.get("age"))) if x)
        else:  # "an email from karim@... about 'invoice' arrives"
            sender = c.get("sender") or (c.get("domain") and "@" + c["domain"])
            when = "an email" + (f" from {sender}" if sender else "") + (f" about '{c['word']}'" if c.get("word") else "") + " arrives"
        act = {"forward": "forward it to {to}", "archive": "archive it", "delete": "delete it", "reply": "reply to it",
               "set_status": "mark it {to}"}[self.verb].format(**self.params)
        return f"When {when}, you {act}."


class UserModel:
    def __init__(self):
        self.props: dict[str, Proposition] = {}
        self.trials: dict[str, list] = {}  # condition key -> [count, updated]
        self.open: dict[str, dict] = {}  # item key -> {"feats", "since"}: its current unsettled situation
        self.settled: dict[str, dict] = {}  # item key -> how it settled, so an undo can be retracted

    # perceive -------------------------------------------------------------
    def see(self, item: str, feats: dict, now: str) -> bool:
        """Register an item's current situation. True when it is new (a trigger)."""
        current = self.open.get(item)
        if current and current["feats"] == feats:
            return False
        self.open[item] = {"feats": feats, "since": now}  # a changed item is a new situation
        for cond in conditions(feats):
            ck = cond_key(cond)
            count, since = self.trials.get(ck, [0.0, now])
            self.trials[ck] = [_decay(count, since, now) + 1, now]
        return True

    def expire(self, now: str, still_open: set) -> None:
        for item, situation in list(self.open.items()):
            if item not in still_open:
                self.open.pop(item)  # gone without a recorded action (e.g. handled elsewhere): no evidence
            elif _hours(now, situation["since"]) >= SETTLE_HOURS:
                self.open.pop(item)  # it sat untouched: its trial stands with no success

    def settle(self, item: str, verb, params: dict, now: str) -> None:
        situation = self.open.pop(item, None)
        if not situation or not verb:
            return
        self.settled[item] = {"feats": situation["feats"], "verb": verb, "params": dict(params)}
        for cond in conditions(situation["feats"]):
            prop = self.props.setdefault(cond_key(cond) + " -> " + action_key(verb, params), Proposition(cond, verb, dict(params)))
            prop.support = _decay(prop.support, prop.updated or now, now) + 1
            prop.seen += 1
            prop.updated = now

    def retract(self, item: str, now: str) -> None:
        """Undo the success counted when an item settled (an automatic action the person reversed)."""
        done = self.settled.pop(item, None)
        if not done:
            return
        for cond in conditions(done["feats"]):
            prop = self.props.get(cond_key(cond) + " -> " + action_key(done["verb"], done["params"]))
            if prop:
                prop.support = max(0.0, _decay(prop.support, prop.updated or now, now) - 1)
                prop.seen = max(0, prop.seen - 1)
                prop.updated = now

    # predict --------------------------------------------------------------
    def _trials(self, cond: dict, now: str) -> float:
        count, since = self.trials.get(cond_key(cond), [0.0, now])
        return _decay(count, since, now)

    def confidence(self, prop: Proposition, now: str, pending: float = 0.0) -> float:
        """pending: trials still open for the item being judged (its own outcome is not known yet)."""
        trials = max(0.0, self._trials(prop.condition, now) - pending)
        support = _decay(prop.support, prop.updated or now, now)
        if prop.disabled or trials < MIN_TRIALS or prop.seen < MIN_SUPPORT:
            return 0.0
        recent = sum(1 for t in prop.dismissals if _hours(now, t) < 24 * 7)
        return min(1.0, (support + 0.5) / (trials + 1)) * 0.5 ** recent

    def predict(self, feats: dict, now: str, own: bool = True) -> tuple[float, Proposition | None]:
        """The person's most likely next action on an item: (probability, proposition).

        Per action, the narrowest level with enough trials decides its probability
        (an action never seen there gets 0 at that level, and broader levels are not asked).
        own: the item was already seen, so its own open trial is left out of the count."""
        actions = {action_key(p.verb, p.params) for p in self.props.values()}
        best, best_p = None, 0.0
        for act in sorted(actions):
            for level in levels(feats):
                known = [cond for cond in level if self._trials(cond, now) >= MIN_TRIALS]
                if not known:
                    continue
                found = [self.props.get(cond_key(cond) + " -> " + act) for cond in known]
                scored = [(self.confidence(prop, now, 1.0 if own else 0.0), prop) for prop in found if prop]
                if scored:
                    p, prop = max(scored, key=lambda pair: pair[0])
                    if p > best_p:
                        best, best_p = prop, p
                break  # this level has evidence: broader levels do not override it
        return best_p, best

    # feedback -------------------------------------------------------------
    def dismiss(self, prop: Proposition, now: str) -> None:
        prop.dismissals.append(now)

    def never(self, prop: Proposition) -> None:
        prop.disabled = True

    def beliefs(self, now: str, floor: float = 0.3, ids: bool = False) -> list:
        """What the agent believes, for the person to read: the most confident condition per action.

        (confidence, text) pairs; with ids, {"id", "confidence", "text"} dicts, the id being what forget and wrong take."""
        best: dict[str, tuple[float, str, str]] = {}
        for prop in self.props.values():
            c, act = self.confidence(prop, now), action_key(prop.verb, prop.params)
            if c >= floor and c > best.get(act, (0.0,))[0]:
                best[act] = (round(c, 2), prop.text(), belief_id(prop.key))
        ordered = sorted(best.values(), reverse=True)
        return [{"id": i, "confidence": c, "text": t} for c, t, i in ordered] if ids else [(c, t) for c, t, _ in ordered]

    # editing (by the person) --------------------------------------------------
    def _by_id(self, ident: str) -> Proposition | None:
        return next((p for p in self.props.values() if belief_id(p.key) == ident), None)

    def forget(self, ident: str) -> str | None:
        """Drop a belief's evidence; returns its proposition key, or None for an unknown id.

        The proposition stays, empty, because open suggestions refer to it. The condition's trial count goes too
        unless another belief with the same condition still rests on it."""
        prop = self._by_id(ident)
        if not prop:
            return None
        prop.support, prop.seen, prop.updated, prop.dismissals = 0.0, 0, "", []
        if not any(p.seen for p in self.props.values() if p.condition == prop.condition):
            self.trials.pop(cond_key(prop.condition), None)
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
        data = {"props": [asdict(p) for p in self.props.values()], "trials": self.trials, "open": self.open,
                "settled": self.settled}
        Path(path).write_text(json.dumps(data, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "UserModel":
        model = cls()
        if Path(path).exists():
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            for row in data["props"]:
                prop = Proposition(**row)
                model.props[prop.key] = prop
            model.trials, model.open, model.settled = data["trials"], data["open"], data.get("settled", {})
        return model
