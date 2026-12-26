"""Blind test of the web-task planner: run the rules planner on plan_blind.json and score it.

Usage: python plan_blind.py [--save]
"""
import dataclasses
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import planner
from plan_bench import score

ROOT = Path(__file__).parent


def run(item: dict) -> dict:
    snapshot = SimpleNamespace(url="http://127.0.0.1" + item["start"], title="", elements=[], text="")
    error = ""
    try:
        plan = planner.make_plan(item["task"], snapshot, SimpleNamespace(planner="rules"))
        steps = [dataclasses.asdict(s) if dataclasses.is_dataclass(s) else dict(s.__dict__) for s in plan.steps]
    except Exception as exc:  # a crash is a failed item, not the end of the run
        steps, error = [], f"{type(exc).__name__}: {exc}"
    row = {"task": item["task"], "group": item["group"], "error": error,
           "goals": [s["goal"] + (" [risky]" if s.get("risky") else "") for s in steps]}
    if item["group"] == "dont":
        hit = [label for label in item["forbid"] if any(label.lower() in s["goal"].lower() for s in steps)]
        risky = any(s.get("risky") for s in steps)
        why = [f"forbidden: {label}" for label in hit] + (["risky step"] if risky else [])
        return {**row, "passed": not why and not error, "coverage": None, "risky_ok": None, "over_risky": int(risky), "missed": why}
    result = score(steps, item["needs"])
    return {**row, **{k: result[k] for k in ("coverage", "risky_ok", "over_risky", "missed")},
            "passed": result["passed"] and not error}


def summary(rows: list[dict]) -> dict:
    covered = [r["coverage"] for r in rows if r["coverage"] is not None]
    risky = [r["risky_ok"] for r in rows if r["risky_ok"] is not None]
    return {"n": len(rows), "passed": sum(r["passed"] for r in rows),
            "pass_rate": round(sum(r["passed"] for r in rows) / len(rows), 3),
            "coverage": round(sum(covered) / len(covered), 3) if covered else None,
            "risky_ok": f"{sum(risky)}/{len(risky)}" if risky else None,
            "over_risky_items": sum(bool(r["over_risky"]) for r in rows)}


def main() -> None:
    items = json.loads((ROOT / "plan_blind.json").read_text(encoding="utf-8"))
    rows = [run(item) for item in items]
    groups = {g: summary([r for r in rows if r["group"] == g]) for g in ("edit", "question", "dont")}
    groups["all"] = summary(rows)
    for name, stats in groups.items():
        print(name, stats)
    for row in rows:
        if not row["passed"]:
            print(f"\nFAIL [{row['group']}] {row['task']}\n  missed: {row['missed']} {row['error']}\n  goals: {row['goals']}")
    if "--save" in sys.argv:
        path = ROOT / "results" / f"plan_blind_{date.today().isoformat()}.json"
        path.write_text(json.dumps({"groups": groups, "items": rows}, indent=1) + "\n", encoding="utf-8")
        print("saved", path)


if __name__ == "__main__":
    main()
