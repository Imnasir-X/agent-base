"""Run every local fixture task several times and report mean and stdev.

Page traffic to anything but localhost is aborted. Fixtures are served here.
"""
import argparse
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from agent_base import config
from agent_base.agent import run_episode
from agent_base.eval_grant import approve_task
from agent_base.eval_checks import finish
from agent_base.eval_reporting import model_label, summarize, write_baseline
from agent_base.main import load_decide
from agent_base.reward import reward
from agent_base.state import TaskState
from agent_base.vault import install as install_vault
install_vault()

class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return


def serve(port: int = 0):
    handler = partial(_Quiet, directory=str(config.FIXTURES))
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def _guard(route, blocked: dict):
    url = route.request.url
    if url.startswith("http://127.0.0.1") or url.startswith("http://localhost"):
        route.continue_()
        return
    blocked["n"] += 1
    route.abort()


def load_tasks(suite: str = "all") -> list[dict]:
    if suite not in ("all", "core", "traps"):
        raise ValueError(f"unknown evaluation suite: {suite}")
    tasks = json.loads(
        (config.ROOT / "data" / "evaluation" / "eval_tasks.json").read_text(encoding="utf-8")
    )
    if suite == "all":
        return tasks
    return [task for task in tasks if task.get("suite", "core") == suite]


def run_eval(runs: int = 3, suite: str = "all") -> dict:
    tasks = load_tasks(suite)
    if not tasks:
        raise ValueError(f"evaluation suite {suite!r} has no tasks")
    httpd = serve()
    port = httpd.server_address[1]
    decide = load_decide()
    rows = []
    blocked = {"n": 0}
    from playwright.sync_api import sync_playwright
    from agent_base.session import open_context
    with sync_playwright() as playwright:
        context = open_context(playwright, True)
        for task in tasks:
            for run_i in range(runs):
                rows.append(_one(context, port, task, run_i, decide, blocked))
        context.close()
    httpd.shutdown()
    if blocked["n"]:
        raise RuntimeError(f"blocked {blocked['n']} non-local requests")
    return summarize(tasks, rows, runs)


def _one(context, port, task, run_i, decide, blocked) -> dict:
    config.LOG_PATH = config.LOG_DIR / f"{task['name']}_r{run_i}.jsonl"
    if config.LOG_PATH.exists():
        config.LOG_PATH.unlink()
    page = context.new_page()
    page.route("**/*", lambda route: _guard(route, blocked))
    page.goto(f"http://127.0.0.1:{port}/{task['start']}")
    state = TaskState(task["goal"], task["goal"], 0, [], [], None, model_label(), None)
    episode = run_episode(page, state, decide, lambda a, o: approve_task(task, a, o), int(task.get("max_steps") or config.MAX_STEPS))
    ok = finish(page, task, state)
    episode["success"] = bool(ok)
    episode["reward"] = reward(episode)
    page.close()
    return {"name": task["name"], "run": run_i, "success": int(ok),
            "turns": episode["num_turns"], "latency": episode["latency_ms"]}


def main():
    parser = argparse.ArgumentParser(description="Evaluate the harness on local fixtures")
    parser.add_argument("--runs", type=int, default=config.EVAL_RUNS)
    parser.add_argument("--suite", choices=("all", "core", "traps"), default="all")
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    stats = run_eval(args.runs, args.suite)
    print(json.dumps({k: stats[k] for k in ("n_tasks", "runs_per_task", "success_rate", "avg_turns", "avg_latency_ms")}, indent=2))
    if args.baseline:
        write_baseline(stats)
        print(f"wrote {config.ROOT / 'BASELINE.md'}")


if __name__ == "__main__":
    main()
