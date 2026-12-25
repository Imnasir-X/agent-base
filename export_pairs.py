"""Preference pairs from logged runs, for DPO or RL: on one screen, the step that failed and the step that then worked.

  python export_pairs.py [LOG...] [--out data/pairs]

A pair is {"prompt": messages (the adapter's exact layout), "images", "chosen", "rejected", "meta"}. It is made only
when the failed step and the step that fixed it saw the same screenshot (by its hash), in an episode that the app's
checks judged a success, and never from a held-out task. "meta.rejected_because" says why the failed step failed:
a safety denial (out_of_scope, a refused commit) or an action that did not work. Both sides are written so they parse
back to an action, so a trainer sees well-formed replies on both sides. It runs the SFT exporter, which writes the
pairs next to the samples; this tool only reports them.
"""
import argparse
import json
from collections import Counter
from pathlib import Path

import config
import export_sft


def summary(out: Path) -> dict:
    pairs = [json.loads(line) for line in (out / "pairs.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return {"pairs": len(pairs), "by_reason": dict(Counter(p["meta"]["rejected_because"] for p in pairs)),
            "by_split": dict(Counter(p["split"] for p in pairs)),
            "rejected_actions": dict(Counter(p["meta"]["rejected_action"] for p in pairs))}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Export same-screen preference pairs from logged runs")
    parser.add_argument("logs", nargs="*")
    parser.add_argument("--out", default="data/pairs")
    parser.add_argument("--unchecked", action="store_true")
    args = parser.parse_args(argv)
    paths = [Path(p) for p in args.logs] or sorted([*config.LOG_DIR.glob("real_*.jsonl"), *config.LOG_DIR.glob("demo_*.jsonl")])
    export_sft.export(paths, Path(args.out), unchecked=args.unchecked)
    print(json.dumps(summary(Path(args.out)), indent=1))


if __name__ == "__main__":
    main()
