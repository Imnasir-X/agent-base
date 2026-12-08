"""Aggregate local evaluation runs and write a compact baseline report."""
import statistics

from agent_base import config


def model_label() -> str:
    if config.MODEL == "gemini":
        return config.GEMINI_MODEL
    if config.MODEL in ("local", "mai-ui"):
        return config.VLM_MODEL
    if config.MODEL == "qwen":
        return "Qwen3-VL-2B-Instruct Q4_K_M (llama.cpp)"
    if config.MODEL == "ollama":
        return config.OLLAMA_MODEL
    return f"{config.MODEL}:{config.STUB_MODE}"


def summarize(tasks: list[dict], rows: list[dict], runs: int) -> dict:
    per_run = []
    for run_i in range(runs):
        subset = [row for row in rows if row["run"] == run_i]
        per_run.append((
            sum(row["success"] for row in subset) / len(subset),
            sum(row["turns"] for row in subset) / len(subset),
            sum(row["latency"] for row in subset) / len(subset),
        ))

    def pack(index):
        values = [item[index] for item in per_run]
        spread = statistics.pstdev(values) if len(values) > 1 else 0.0
        return {"mean": round(statistics.mean(values), 4), "stdev": round(spread, 4)}

    by_task = []
    for task in tasks:
        subset = [row for row in rows if row["name"] == task["name"]]
        by_task.append({
            "name": task["name"],
            "successes": sum(row["success"] for row in subset),
            "runs": runs,
            "avg_turns": round(statistics.mean(row["turns"] for row in subset), 3),
            "avg_latency_ms": round(statistics.mean(row["latency"] for row in subset), 1),
        })
    return {
        "n_tasks": len(tasks),
        "runs_per_task": runs,
        "success_rate": pack(0),
        "avg_turns": pack(1),
        "avg_latency_ms": pack(2),
        "tasks": by_task,
    }


def write_baseline(stats: dict, path=None) -> None:
    path = path or (config.ROOT / "BASELINE.md")
    success, turns, latency = stats["success_rate"], stats["avg_turns"], stats["avg_latency_ms"]
    lines = [
        "# Baseline",
        "",
        f"Tasks: {stats['n_tasks']}. Runs per task: {stats['runs_per_task']}. Model: {model_label()}.",
        "",
        f"- success_rate mean {success['mean']} stdev {success['stdev']}",
        f"- avg_turns mean {turns['mean']} stdev {turns['stdev']}",
        f"- avg_latency_ms mean {latency['mean']} stdev {latency['stdev']}",
        "",
        "| task | successes | avg_turns | avg_latency_ms |",
        "|---|---:|---:|---:|",
    ]
    for row in stats["tasks"]:
        lines.append(f"| {row['name']} | {row['successes']}/{row['runs']} | {row['avg_turns']} | {row['avg_latency_ms']} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
