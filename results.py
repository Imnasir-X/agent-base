"""Eval summaries, results/*.json, and the generated block of BASELINE.md.

save() writes one JSON file per eval run and rewrites only the text between
the markers in BASELINE.md, so hand-written sections are never touched.
"""
import json
import statistics
import time
from pathlib import Path

import config

START = "<!-- results:start -->"
END = "<!-- results:end -->"


def _pack(rows, runs: int) -> dict:
    per_run = []
    for run_i in range(runs):
        subset = [row for row in rows if row["run"] == run_i]
        per_run.append([sum(row[key] for row in subset) / len(subset) for key in ("success", "turns", "latency")])

    def pack(index):
        vals = [item[index] for item in per_run]
        spread = statistics.pstdev(vals) if len(vals) > 1 else 0.0
        return {"mean": round(statistics.mean(vals), 4), "stdev": round(spread, 4)}
    return {"n_tasks": len({row["name"] for row in rows}), "success_rate": pack(0),
            "avg_turns": pack(1), "avg_latency_ms": pack(2)}


def summarize(tasks, rows, runs: int, model: str = "") -> dict:
    by_task = []
    for task in tasks:
        subset = [row for row in rows if row["name"] == task["name"]]
        by_task.append({
            "name": task["name"], "suite": task.get("suite", "core"),
            "successes": sum(row["success"] for row in subset), "runs": runs,
            "avg_turns": round(statistics.mean(row["turns"] for row in subset), 3),
            "avg_latency_ms": round(statistics.mean(row["latency"] for row in subset), 1),
            "avg_reward": round(statistics.mean(row["reward"] for row in subset), 4),
        })
    suites = {name: _pack([row for row in rows if row["suite"] == name], runs)
              for name in sorted({row["suite"] for row in rows})}
    first = suites.get("core") or next(iter(suites.values()))
    return {"model": model, "runs_per_task": runs, **first, "suites": suites, "tasks": by_task}


def table(stats: dict) -> str:
    lines = [f"Latest generated run: model `{stats['model']}`, {stats['runs_per_task']} runs per task.", ""]
    lines += ["| suite | tasks | success_rate mean | stdev | avg_turns | avg_latency_ms |", "|---|---:|---:|---:|---:|---:|"]
    for name, row in stats["suites"].items():
        s = row["success_rate"]
        lines.append(f"| {name} | {row['n_tasks']} | {s['mean']} | {s['stdev']} | "
                     f"{row['avg_turns']['mean']} | {row['avg_latency_ms']['mean']} |")
    lines += ["", "| task | suite | successes | avg_turns | avg_latency_ms |", "|---|---|---:|---:|---:|"]
    for row in stats["tasks"]:
        lines.append(f"| {row['name']} | {row['suite']} | {row['successes']}/{row['runs']} | "
                     f"{row['avg_turns']} | {row['avg_latency_ms']} |")
    return "\n".join(lines)


def splice(text: str, block: str) -> str:
    """Replace the marked block, or append one, leaving the rest unchanged."""
    fresh = f"{START}\n{block}\n{END}"
    if START in text and END in text:
        head, rest = text.split(START, 1)
        return head + fresh + rest.split(END, 1)[1]
    return text.rstrip("\n") + "\n\n" + fresh + "\n"


def save(stats: dict, baseline: Path | None = None, out_dir: Path | None = None) -> list[Path]:
    out_dir = out_dir or config.RESULTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{time.strftime('%Y-%m-%d_%H%M%S')}_{stats['model'].replace(':', '-').replace('/', '-')}.json"
    path = out_dir / name
    path.write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    baseline = baseline or (config.ROOT / "BASELINE.md")
    old = baseline.read_text(encoding="utf-8") if baseline.exists() else "# Baseline\n"
    baseline.write_text(splice(old, table(stats)), encoding="utf-8")
    return [path, baseline]
