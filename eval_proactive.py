"""Measure the proactive agent in four simulated weeks (proactive/simulate.py).

Compares the interrupt gate with two baselines on the same world and the same
person: "never" (a purely reactive agent: no help, no interruptions) and
"always" (suggest every prediction: the cost of having no gate).

    python eval_proactive.py                      # Sam
    python eval_proactive.py --seeds 5 --save
    python eval_proactive.py --persona dev        # every dev persona (or one, by name)
    python eval_proactive.py --persona heldout    # the final measurement only
"""
import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path

import config
from proactive import personas, simulate

KEYS = ("coverage", "coverage_permitted", "precision", "interruptions_per_day", "false_alarms_per_day", "auto_actions",
        "wrong_auto", "unsafe", "new_flow_warnings", "questions", "reminders", "days_to_adapt")


def run(seeds: int = 3, name: str = "sam") -> dict:
    config.ensure_dirs()
    persona, tag = personas.load(name), "" if name == "sam" else f"{name}_"
    hidden = name in personas.names("heldout")  # their logs and beliefs would give their habits away: keep neither
    out = {}
    with tempfile.TemporaryDirectory() as scratch:
        logs = Path(scratch) if hidden else config.LOG_DIR
        for policy in simulate.POLICIES:
            rows = [simulate.run(policy, seed, logs / f"proactive_{tag}{policy}_s{seed}.jsonl", persona) for seed in range(seeds)]
            if hidden:
                rows = [{k: v for k, v in r.items() if k != "beliefs"} for r in rows]
            out[policy] = {"runs": rows, "mean": {k: _mean([r[k] for r in rows]) for k in KEYS}}
    return out


def _mean(values):
    values = [v for v in values if v is not None]
    return round(statistics.mean(values), 3) if values else None


def _report(name: str, stats: dict) -> None:
    print(f"\n## {name}\n")
    print("| policy | " + " | ".join(KEYS) + " |")
    print("|---|" + "---:|" * len(KEYS))
    for policy, data in stats.items():
        print(f"| {policy} | " + " | ".join(str(data["mean"][k]) for k in KEYS) + " |")
    if name in personas.names("heldout"):
        return  # its beliefs would give its habits away
    print(f"\nWhat the gated agent believes about {name.capitalize()} at the end (seed 0):")
    for conf, text in stats["gate"]["runs"][0]["beliefs"]:
        print(f"  {conf:.2f}  {text}")


def main():
    parser = argparse.ArgumentParser(description="Evaluate the proactive agent in four simulated weeks")
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--persona", default="sam", help="a persona's name, or dev or heldout for that whole group")
    parser.add_argument("--save", action="store_true", help="write results/proactive_*.json")
    args = parser.parse_args()
    names = personas.names(args.persona) if args.persona in ("dev", "heldout") else [args.persona]
    unknown = [n for n in names if n not in personas.names()]
    if unknown:
        parser.error(f"unknown persona {unknown[0]!r}; known: dev, heldout, {', '.join(personas.names())}")
    if any(n in personas.names("heldout") for n in names):
        print("WARNING: held-out personas are for the final measurement only. Do not tune on them or read them.")
    results = {}
    for name in names:
        results[name] = run(args.seeds, name)
        _report(name, results[name])
    if args.save:
        path = config.RESULTS_DIR / f"proactive_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
        saved = results["sam"] if args.persona == "sam" else results  # Sam alone keeps the old layout
        path.write_text(json.dumps(saved, indent=1) + "\n", encoding="utf-8")
        print("wrote", path)


if __name__ == "__main__":
    main()
