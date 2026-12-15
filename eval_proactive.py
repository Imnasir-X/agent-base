"""Measure the proactive agent in four simulated weeks (proactive/simulate.py).

Compares the interrupt gate with two baselines on the same world and the same
person: "never" (a purely reactive agent: no help, no interruptions) and
"always" (suggest every prediction: the cost of having no gate).

    python eval_proactive.py
    python eval_proactive.py --seeds 5 --save
"""
import argparse
import json
import statistics
import time

import config
from proactive import simulate

KEYS = ("coverage", "precision", "interruptions_per_day", "false_alarms_per_day", "auto_actions", "wrong_auto", "unsafe",
        "new_flow_warnings", "days_to_adapt")


def run(seeds: int = 3) -> dict:
    config.ensure_dirs()
    out = {}
    for policy in simulate.POLICIES:
        rows = [simulate.run(policy, seed, config.LOG_DIR / f"proactive_{policy}_s{seed}.jsonl") for seed in range(seeds)]
        out[policy] = {"runs": rows, "mean": {k: _mean([r[k] for r in rows]) for k in KEYS}}
    return out


def _mean(values):
    values = [v for v in values if v is not None]
    return round(statistics.mean(values), 3) if values else None


def main():
    parser = argparse.ArgumentParser(description="Evaluate the proactive agent in four simulated weeks")
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--save", action="store_true", help="write results/proactive_*.json")
    args = parser.parse_args()
    stats = run(args.seeds)
    print("| policy | " + " | ".join(KEYS) + " |")
    print("|---|" + "---:|" * len(KEYS))
    for policy, data in stats.items():
        print(f"| {policy} | " + " | ".join(str(data["mean"][k]) for k in KEYS) + " |")
    print("\nWhat the gated agent believes about Sam at the end (seed 0):")
    for conf, text in stats["gate"]["runs"][0]["beliefs"]:
        print(f"  {conf:.2f}  {text}")
    if args.save:
        path = config.RESULTS_DIR / f"proactive_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
        path.write_text(json.dumps(stats, indent=1) + "\n", encoding="utf-8")
        print("wrote", path)


if __name__ == "__main__":
    main()
