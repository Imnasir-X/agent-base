"""The weekly look-back for a social account: what went out, where the lines were crossed, what the advice was and
what the person chose, and (only when the account's own numbers allow it) what busy days did to reach.

weekly(limits, overrides_path, rules, now, posts=()) -> dict, or {} when nothing happened this week.
  limits         social.limits.Limits: every post and reply the agent sent, with its time
  overrides_path the advice log (social/advice.log_override): "anyway", "took advice", "shown on the mandate card"
  posts          the account's published posts with their reach, when known ([{"published_at", "reach"}]): a post
                 with no reach yet (0) is not counted. Reach is compared only with at least 2 posts on each side.
Honest by construction: every sentence is a count from these records, and a comparison the data cannot carry says so.
No praise, no blame, no number from anywhere else.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

MIN_EACH_SIDE = 2


def _day(at: str) -> str:
    return str(at)[:10]


def _since(now: str, days: int) -> str:
    return (datetime.fromisoformat(now) - timedelta(days=days)).strftime("%Y-%m-%d")


def _choices(path, start: str) -> dict:
    out = {"anyway": 0, "took advice": 0, "shown on the mandate card": 0}
    path = Path(path)
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if _day(row.get("at", "")) >= start and row.get("choice") in out:
            out[row["choice"]] += 1
    return out


def _reach(posts, line: int, start: str) -> dict | None:
    """Average reach on days within the line and on days past it, from the account's own measured posts."""
    measured = [p for p in posts if p.get("published_at") and int(p.get("reach") or 0) > 0 and _day(p["published_at"]) >= start]
    per_day: dict[str, int] = {}
    for p in measured:
        per_day[_day(p["published_at"])] = per_day.get(_day(p["published_at"]), 0) + 1
    calm = [int(p["reach"]) for p in measured if per_day[_day(p["published_at"])] <= line]
    busy = [int(p["reach"]) for p in measured if per_day[_day(p["published_at"])] > line]
    if len(calm) < MIN_EACH_SIDE or len(busy) < MIN_EACH_SIDE:
        return None
    return {"calm": round(sum(calm) / len(calm)), "busy": round(sum(busy) / len(busy)), "calm_posts": len(calm), "busy_posts": len(busy)}


def weekly(limits, overrides_path, rules: dict, now: str, posts=()) -> dict:
    start, line = _since(now, 6), int(rules["posts_per_day"])
    events = [e for e in limits.events if _day(e["at"]) >= start and _day(e["at"]) <= _day(now)]
    sent = [e for e in events if e["kind"] == "post"]
    replies = [e for e in events if e["kind"] != "post"]
    choices = _choices(overrides_path, start)
    if not sent and not replies and not any(choices.values()):
        return {}
    days: dict[str, int] = {}
    for e in sent:
        days[_day(e["at"])] = days.get(_day(e["at"]), 0) + 1
    past = sorted(d for d, n in days.items() if n > line)
    reach = _reach(posts, line, _since(now, 27))
    lines = [f"{len(sent)} post{'s' if len(sent) != 1 else ''} on {len(days)} day{'s' if len(days) != 1 else ''}"
             + (f", {len(replies)} repl{'ies' if len(replies) != 1 else 'y'}" if replies else "") + "."]
    lines.append(f"{len(past)} day{'s' if len(past) != 1 else ''} went past your line of {line} posts." if past
                 else f"No day went past your line of {line} posts.")
    asked = choices["anyway"] + choices["took advice"]
    if asked:
        lines.append(f"I gave advice {asked} time{'s' if asked != 1 else ''}: you took it {choices['took advice']}, "
                     f"went ahead {choices['anyway']}.")
    if reach and reach["busy"] < reach["calm"]:
        finding = (f"From your last 4 weeks: posts on busy days reached {reach['busy']} people on average, "
                   f"{reach['calm']} on other days.")
    elif reach:
        finding = (f"From your last 4 weeks: busy days did not lower your reach ({reach['busy']} on average, "
                   f"{reach['calm']} on other days).")
    else:
        finding = "Not enough measured posts yet to say what busy days do to your reach."
    nudge = (f"Next week: keep to {line} a day, and schedule the rest." if past and reach and reach["busy"] < reach["calm"]
             else "")
    return {"week": f"{start} to {_day(now)}", "posts": len(sent), "replies": len(replies), "days_past_line": past,
            "line": line, "advice": choices, "reach": reach, "lines": lines, "finding": finding, "nudge": nudge}


# what --fake mode serves, so the app can be built against a full card
SAMPLE_WEEK = {"week": "2026-12-20 to 2026-12-26", "posts": 9, "replies": 14, "days_past_line": ["2026-12-22"], "line": 3,
               "advice": {"anyway": 1, "took advice": 2, "shown on the mandate card": 0},
               "reach": {"calm": 1840, "busy": 610, "calm_posts": 5, "busy_posts": 4},
               "lines": ["9 posts on 4 days, 14 replies.", "1 day went past your line of 3 posts.",
                         "I gave advice 3 times: you took it 2, went ahead 1."],
               "finding": "From your last 4 weeks: posts on busy days reached 610 people on average, 1840 on other days.",
               "nudge": "Next week: keep to 3 a day, and schedule the rest."}
