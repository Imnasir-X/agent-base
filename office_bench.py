"""Office benchmark: document, spreadsheet and slide tasks with machine checks, run against a policy.

Tasks are office_bench/tasks.json, seed files office_bench/files/ (written by office_bench/make_files.py). A policy gets
(task, path of a private copy) and leaves a new version next to it. "nothing" does nothing; "reference" runs the scripted
solutions in <dir>/reference.py, "rules" runs office/rules.py and "agent" runs OfficeAgent with the text model named by
HARNESS_TEXT_MODEL. Policies other than "reference" see only the instruction and the file. A task passes when every
check passes.

    python office_bench.py [--dir FOLDER] [--policy nothing|reference|rules|agent] [--task ID] [--save] [--label TEXT]
"""
import argparse
import importlib.util
import json
import shutil
import tempfile
import time
from pathlib import Path

import config
from office import rules, text_model
from office.agent import OfficeAgent
from office.files import file_hash, kind_of, versions

TASKS = Path(__file__).resolve().parent / "office_bench"


def _module(name: str, path: Path):
    """Load a file of the bench folder by path (the folder shares its name with this module)."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checks = _module("office_bench_checks", TASKS / "checks.py")


def load_tasks(folder: Path = TASKS) -> list[dict]:
    return json.loads((folder / "tasks.json").read_text(encoding="utf-8"))


def _agent_policy():
    model = text_model.configured()  # raises NotConfigured before any task runs

    def solve(task, path):
        result = OfficeAgent(model).run(task["instruction"], path)
        if result["status"] == "model_error":
            raise RuntimeError(result["events"][-1]["result"]["error"])
    return solve


def policy_for(name: str, folder: Path = TASKS):
    if name == "nothing":
        return lambda task, path: None
    if name == "rules":
        return lambda task, path: rules.solve({"instruction": task["instruction"]}, path)
    if name == "agent":
        return _agent_policy()
    if name != "reference":
        raise ValueError(f"unknown policy: {name}")
    return _module("office_bench_reference", folder / "reference.py").solve


def run_task(task: dict, policy, folder: Path = TASKS) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        original = Path(tmp) / Path(task["file"]).name
        shutil.copy(folder / task["file"], original)
        digest, error = file_hash(original), None
        try:
            policy(task, original)
        except Exception as problem:  # noqa: BLE001  (a crashing policy fails its task only)
            error = f"{type(problem).__name__}: {problem}"
        made = versions(original)
        ctx = {"original": original, "out": made[-1] if made else original, "digest": digest, "folder": tmp}
        results = [{"check": c, "problems": checks.run_check(ctx, c)} for c in task["checks"]]
    return {"id": task["id"], "kind": kind_of(task["file"]), "error": error, "checks": results,
            "passed": not error and not any(r["problems"] for r in results)}


def totals(rows: list[dict]) -> dict:
    """Tasks and checks passed, per file type and overall."""
    out = {}
    for kind in ("docx", "xlsx", "pptx", "tex", "md", "all"):
        group = [r for r in rows if kind in ("all", r["kind"])]
        results = [c for r in group for c in r["checks"]]
        out[kind] = {"tasks_passed": sum(r["passed"] for r in group), "tasks": len(group),
                     "checks_passed": sum(not c["problems"] for c in results), "checks": len(results)}
    return out


def run(policy: str = "reference", folder: Path = TASKS, ids: list[str] | None = None) -> dict:
    solve = policy_for(policy, folder)
    rows = [run_task(t, solve, folder) for t in load_tasks(folder) if ids is None or t["id"] in ids]
    return {"policy": policy, "totals": totals(rows), "tasks": rows}


def report(result: dict) -> str:
    lines = []
    for row in result["tasks"]:
        failed = [f"{c['check']['type']}: {c['problems'][0]}" for c in row["checks"] if c["problems"]]
        lines.append(f"{row['id']:8}{'pass' if row['passed'] else 'FAIL'}")
        if result["policy"] != "nothing":
            lines += [f"          {text}" for text in ([row["error"]] if row["error"] else []) + failed]
    lines += ["", f"policy {result['policy']}"]
    for kind, t in result["totals"].items():
        lines.append(f"  {kind:6} tasks {t['tasks_passed']}/{t['tasks']}   checks {t['checks_passed']}/{t['checks']}")
    return "\n".join(lines)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Run the office benchmark.")
    parser.add_argument("--dir", default=str(TASKS), help="folder with tasks.json and its files")
    parser.add_argument("--policy", default="reference", choices=("nothing", "reference", "rules", "agent"))
    parser.add_argument("--task", help="one task id")
    parser.add_argument("--save", action="store_true", help="write results/office_<time>.json")
    parser.add_argument("--label", default="current")
    args = parser.parse_args(argv)
    folder = Path(args.dir).resolve()
    if args.policy == "reference" and not (folder / "reference.py").exists():
        parser.error(f"{folder} has no reference.py; use --policy nothing")
    if args.task and args.task not in {t["id"] for t in load_tasks(folder)}:
        parser.error(f"unknown task: {args.task}")
    try:
        result = run(args.policy, folder, [args.task] if args.task else None)
    except text_model.NotConfigured as error:
        parser.error(str(error))
    print(report(result))
    if args.save:
        config.RESULTS_DIR.mkdir(exist_ok=True)
        path = config.RESULTS_DIR / f"office_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
        path.write_text(json.dumps({"label": args.label, **result}, indent=1) + "\n", encoding="utf-8")
        print(f"saved {path}")


if __name__ == "__main__":
    main()
