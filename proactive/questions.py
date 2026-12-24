"""Habit questions: when a belief is uncertain, ask the person instead of guessing.

"When an order is paid, do you mark it shipped?" Always | Never | Only sometimes | Not sure. After
"Only sometimes": "What decides it?", up to three features that best split the items seen
(UserModel.history), or "Something else". Asked only with MIN_ITEMS items they had a chance at and a
rate inside ZONE, or cards both accepted and dismissed; once a day at most, not while they are busy,
out of the day's card budget; never about replies or a habit that has a time.
"""
import math
from dataclasses import dataclass, field
from datetime import datetime

from proactive import gate
from proactive.conditions import meets, only_label
from proactive.user_model import UserModel, action_key, belief_id

MIN_ITEMS = 4
ZONE = (0.25, 0.85)  # share of the matching items they did it for
ASK_AGAIN_DAYS = 14  # about this belief, or one broader or narrower
GAP_DAYS = 1  # from one question to the next
OVERLAP = 0.6  # a belief is not asked about when this share of its items was covered by one already asked
OPTIONS = 3
FIRST = (("always", "Always"), ("never", "Never"), ("sometimes", "Only sometimes"), ("not_sure", "Not sure"))


@dataclass
class Question:
    id: int
    prop: str
    belief: str
    condition: dict
    verb: str
    params: dict
    text: str
    options: list  # [(id, label)]
    created: str
    features: dict = field(default_factory=dict)  # option id -> the {feature: value} it stands for
    status: str = "open"  # open | answered | expired


def index(model: UserModel) -> dict:
    """{(feature, value): the remembered items with it}, over the items the person had a chance at."""
    out: dict[tuple, set] = {}
    for key, h in model.history.items():
        if h["chance"]:
            for name, value in h["feats"].items():
                name = "word" if name == "words" else name
                for one in value if isinstance(value, list) else [value]:
                    out.setdefault((name, one), set()).add(key)
    return out


def covered(found: dict, condition: dict) -> set:
    return set.intersection(*(found.get(atom, set()) for atom in condition.items()))


def record(model: UserModel, verb: str, params: dict, items: set) -> list[tuple[dict, bool]]:
    """(features, did they) for each of these remembered items."""
    return [(model.history[k]["feats"], model.history[k]["did"] == action_key(verb, params)) for k in sorted(items)]


def splits(rows: list, condition: dict) -> list[dict]:
    """Up to OPTIONS features whose items they acted on clearly more often than the others, best first."""
    found: dict[tuple, list] = {}
    for feats, did in rows:
        pairs = [(k, v) for k, v in feats.items() if k not in ("app", "words", "body", "sender", "domain", "status")]
        pairs += [("word", w) for w in feats.get("words", [])] + [("body", w) for w in feats.get("body", [])]
        for pair in pairs:
            if pair[0] not in condition:
                tally = found.setdefault(pair, [0, 0])
                tally[0], tally[1] = tally[0] + did, tally[1] + 1
    total, done, ranked, out, seen = len(rows), sum(did for _, did in rows), [], [], []

    def fit(s, n):  # log-likelihood of s successes in n at their own rate
        return sum(x * math.log(x / n) for x in (s, n - s) if x)
    for (key, value), (s, n) in found.items():
        rest_s, rest_n = done - s, total - n
        if s >= 2 and rest_n and s / n - rest_s / rest_n > 0.3:
            ranked.append((-(fit(s, n) + fit(rest_s, rest_n)), -s, key in ("word", "body"), key, str(value), {key: value}))
    for *_, feature in sorted(ranked, key=lambda row: row[:5]):
        picked = frozenset(i for i, (feats, _) in enumerate(rows) if meets(feature, feats))
        if picked not in seen:  # two words that pick out the same items are one choice
            seen.append(picked)
            out.append(feature)
    return out[:OPTIONS]


def _days(now: str, then: str) -> float:
    return (datetime.fromisoformat(now) - datetime.fromisoformat(then)).total_seconds() / 86400


def choose(model: UserModel, ctx: gate.Context, permissions: dict, used: set):
    """The proposition to ask about now, or None. used: keys of the beliefs that have made cards."""
    asked = [p for p in model.props.values() if p.asked]
    if gate.busy(ctx) or ctx.shown_today >= gate.DAILY_BUDGET or any(_days(ctx.now[:10], p.asked[:10]) < GAP_DAYS for p in asked):
        return None
    recent, found = [p for p in asked if _days(ctx.now, p.asked) < ASK_AGAIN_DAYS], index(model)
    # beliefs whose answer (or a recent "not sure") still speaks for the items they cover
    settled = [(action_key(p.verb, p.params), covered(found, p.condition)) for p in asked
               if p in recent or p.told or p.doubted or p.disabled or p.only]
    best, best_rank = None, None
    for prop in model.props.values():
        if prop.verb == "reply" or permissions.get(prop.verb, "never") == "never" or prop.disabled or prop.told or prop.doubted:
            continue
        if prop.seen < prop.needed or len(items := covered(found, prop.condition)) < MIN_ITEMS or prop.window:
            continue
        rows = record(model, prop.verb, prop.params, items)
        share = sum(did for _, did in rows) / len(rows)
        mixed = prop.accepts > 0 and bool(prop.dismissals)
        if not mixed and not ZONE[0] <= share <= ZONE[1]:
            continue
        rank = (mixed, prop.key in used, -len(prop.condition), len(rows), prop.key)
        act = action_key(prop.verb, prop.params)
        if (best_rank is None or rank > best_rank) and not any(prop.refines(o) or o.refines(prop) for o in recent) and not any(
                same == act and len(items & theirs) >= OVERLAP * len(items) for same, theirs in settled):
            best, best_rank = prop, rank
    return best


def build(qid: int, prop, now: str) -> Question:
    head, _, act = prop.text().rpartition(", you ")  # "When ..., you X." -> "When ..., do you X?"
    return Question(qid, prop.key, belief_id(prop.key), dict(prop.condition), prop.verb, dict(prop.params),
                    f"{head}, do you {act[:-1]}?", list(FIRST), now)


def answer(model: UserModel, q: Question, option: str, now: str) -> bool:
    """Apply one answer; False for an unknown option. "sometimes" leaves it open, asking what decides it, if it can."""
    prop = model.props.get(q.prop)
    if q.status != "open" or not prop or option not in dict(q.options):
        return False
    if option == "sometimes":
        found = splits(record(model, q.verb, q.params, covered(index(model), q.condition)), q.condition)
        if found:
            q.features = {f"feature{i}": f for i, f in enumerate(found, 1)}
            q.options = [(i, only_label(f, q.condition)) for i, f in q.features.items()] + [("other", "Something else")]
            q.text = f"What decides it? {q.text}"
            return True
        option = "other"
    q.status = "answered"
    if option == "always":
        model.told_always(prop)
    elif option == "never":
        model.never(prop)
    elif option == "other":
        prop.doubted = True
    elif option in q.features:
        model.told_only(prop, q.features[option], only_label(q.features[option], q.condition), now)
    return True  # "not_sure" changes nothing: prop.asked keeps it from being asked again for a while
