"""The feedback loop: evaluate, analyse failures, change memory/planning/recovery, retest.

    python improve.py --runs 2 --rounds 3

Round 0 runs the eval with every intervention off (the baseline). Each round
then:
  1. analyse   classify every failed episode (failure_analysis.py)
  2. change    turn on the interventions the failure mix calls for and write
               lessons (memory) from the evidence:
                 dead_end      -> recovery: backtrack (HARNESS_RECOVERY) + avoid lesson
                 wrong_target  -> memory: avoid lesson for the element that misled
                 no_candidate  -> planning: re-look before finishing (HARNESS_REPLAN)
                 step_limit / repeated_failure / grounding -> reported, no automatic fix
  3. retest    rerun the whole eval with the new configuration
  4. accept    keep the change only if the core suite did not regress and the
               total success went up; otherwise restore the previous lessons
               and flags and stop.
Stops early when a round fixes nothing. Writes feedback/report_<ts>.json and
feedback/REPORT.md. Lessons come from the same fixtures they are tested on,
so the with-lessons score is a "fixed what it saw" number, not a held-out
score; the baseline row stays the honest one.
"""
import argparse
import collections
import json
import os
import time
from pathlib import Path

import config
import failure_analysis
import lessons

FLAGS = ("HARNESS_RECOVERY", "HARNESS_REPLAN", "HARNESS_LESSONS")


def _set_flags(flags: dict) -> None:
    for name in FLAGS:
        os.environ[name] = "1" if flags.get(name) else "0"


def _score(stats: dict) -> dict:
    suites = stats["suites"]
    total = sum(r["success"] for r in stats["rows"]) / max(1, len(stats["rows"]))
    return {"total": round(total, 4), **{k: v["success_rate"]["mean"] for k, v in suites.items()}}


def _tasks() -> list[dict]:
    path = config.ROOT / "data" / "evaluation" / "eval_tasks.json"
    return json.loads(path.read_text(encoding="utf-8"))


def propose(verdicts: list[dict], flags: dict, data: dict) -> tuple[dict, list[str]]:
    """Return new flags and a list of human-readable changes; data (lessons) is edited in place."""
    flags = dict(flags)
    changes = []
    cats = collections.Counter(v["category"] for v in verdicts)
    if cats["dead_end"] and not flags.get("HARNESS_RECOVERY"):
        flags["HARNESS_RECOVERY"] = True
        changes.append(f"recovery: backtrack on dead-end clicks ({cats['dead_end']} episodes)")
    if cats["no_candidate"] and not flags.get("HARNESS_REPLAN"):
        flags["HARNESS_REPLAN"] = True
        changes.append(f"planning: look again before finishing with no progress ({cats['no_candidate']} episodes)")
    tasks = {t["name"]: t for t in _tasks()}
    for v in verdicts:
        if v["category"] not in ("dead_end", "wrong_target"):
            continue
        task = tasks[v["task"]]
        url = f"http://127.0.0.1/{task['start']}"
        for sig in v["evidence"].get("avoid", []):
            if lessons.add_avoid(data, task["goal"], url, sig, v["category"]):
                changes.append(f"memory: {v['task']}: avoid {sig['text']!r} #{sig['nth'] + 1} ({v['category']})")
    if any(c.startswith("memory:") for c in changes):
        flags["HARNESS_LESSONS"] = True
    return flags, changes


def prune(data: dict, before: dict, after: dict) -> list[str]:
    """Drop lessons for tasks the retest did not improve, so memory keeps only what helped."""
    tasks = {lessons.key(t["goal"], f"http://127.0.0.1/{t['start']}"): t["name"] for t in _tasks()}
    dropped = []
    for key in list(data):
        name = tasks.get(key)
        if name and after.get(name, 0) <= before.get(name, 0):
            del data[key]
            dropped.append(f"pruned: {name} lesson did not help")
    return dropped


def run(runs: int, rounds: int, suite: str = "all") -> dict:
    from eval_runner import run_eval
    lesson_path = lessons.store_path()
    os.environ["HARNESS_LESSONS_PATH"] = str(lesson_path)
    if lesson_path.exists():
        lesson_path.unlink()
    flags: dict = {}
    _set_flags(flags)
    stats = run_eval(runs, suite)
    history = [{"round": 0, "flags": {}, "changes": ["baseline: every intervention off"], "score": _score(stats),
                "verdicts": failure_analysis.analyze(config.LOG_DIR, stats["rows"]), "accepted": True,
                "per_task": {r["name"]: r["successes"] for r in stats["tasks"]}}]
    best = history[0]
    data: dict = {}
    for round_i in range(1, rounds + 1):
        verdicts = best["verdicts"]
        if not verdicts:
            break
        saved = json.loads(json.dumps(data))
        new_flags, changes = propose(verdicts, flags, data)
        if not changes:
            history.append({"round": round_i, "flags": flags, "changes": ["no change the analysis can make"],
                            "score": best["score"], "verdicts": verdicts, "accepted": False})
            break
        lessons.save(data, lesson_path)
        _set_flags(new_flags)
        stats = run_eval(runs, suite)
        score = _score(stats)
        core_ok = score.get("core", 0) >= best["score"].get("core", 0)
        accepted = core_ok and score["total"] > best["score"]["total"]
        entry = {"round": round_i, "flags": {k: bool(v) for k, v in new_flags.items()}, "changes": changes,
                 "score": score, "verdicts": failure_analysis.analyze(config.LOG_DIR, stats["rows"]),
                 "accepted": accepted, "per_task": {r["name"]: r["successes"] for r in stats["tasks"]}}
        history.append(entry)
        if not accepted:
            data = saved
            lessons.save(data, lesson_path)
            _set_flags(flags)
            break
        entry["changes"] += prune(data, best["per_task"], entry["per_task"])
        lessons.save(data, lesson_path)
        flags, best = new_flags, entry
    _set_flags({})
    return {"model": stats["model"], "runs_per_task": runs, "history": history, "lessons": data,
            "final_flags": {k: bool(v) for k, v in flags.items()}}


def report(result: dict) -> str:
    lines = ["# Feedback loop report", "",
             f"Model `{result['model']}`, {result['runs_per_task']} runs per task. "
             "Lessons are learned on the same fixtures they are tested on, so later rounds measure "
             "\"fixed what it saw\", not generalisation. Round 0 is the honest baseline.", "",
             "| round | accepted | total | core | traps | changes |", "|---:|---|---:|---:|---:|---|"]
    for h in result["history"]:
        s = h["score"]
        lines.append(f"| {h['round']} | {'yes' if h['accepted'] else 'no'} | {s['total']} | {s.get('core', '-')} | "
                     f"{s.get('traps', '-')} | {'; '.join(h['changes'])} |")
    lines += ["", "## Failures left after the last accepted round", ""]
    best = [h for h in result["history"] if h["accepted"]][-1]
    left = collections.Counter((v["task"], v["category"]) for v in best["verdicts"])
    lines += [f"- {task}: {cat} ({n} episodes)" for (task, cat), n in sorted(left.items())] or ["- none"]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Analyse failures, change memory/planning/recovery, retest")
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--suite", default="all", choices=("all", "core", "traps"))
    args = parser.parse_args()
    result = run(args.runs, args.rounds, args.suite)
    out = config.ROOT / "feedback"
    out.mkdir(exist_ok=True)
    path = out / f"report_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "REPORT.md").write_text(report(result), encoding="utf-8")
    print(report(result))
    print("wrote", path, Path(out / "REPORT.md"))


if __name__ == "__main__":
    main()
