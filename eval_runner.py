"""Run every local fixture task several times and report mean and stdev.

Page traffic to anything but localhost is aborted. Fixtures are served here.
Tasks carry a "suite": "core" is the scored set; "traps" holds pages where
the trap and the target share a label and the task text gives no cue, so
they are reported on their own line and never folded into the core score.
"""
import argparse
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import config
from agent import run_episode
from approver import approve
from eval_checks import finish
from main import load_decide
from results import summarize
from reward import reward
from state import TaskState

LOCAL_HOSTS = ("127.0.0.1", "localhost")


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return


def serve(port: int = 0):
    handler = partial(_Quiet, directory=str(config.FIXTURES))
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def local_url(url: str) -> bool:
    """True only for http(s) URLs whose parsed host is exactly a local host."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and (parsed.hostname or "").lower() in LOCAL_HOSTS


def _guard(route, blocked: dict):
    if local_url(route.request.url):
        route.continue_()
        return
    blocked["n"] += 1
    route.abort()


def load_tasks(suite: str | None = None) -> list[dict]:
    tasks = json.loads((config.ROOT / "eval_tasks.json").read_text(encoding="utf-8"))
    return [task for task in tasks if suite in (None, "all") or task.get("suite", "core") == suite]


def run_eval(runs: int = 3, suite: str = "all") -> dict:
    import skills
    from vault import install as install_vault
    config.ensure_dirs()
    install_vault()
    skills.install()
    tasks = load_tasks(suite)
    httpd = serve()
    port = httpd.server_address[1]
    decide = load_decide()
    rows = []
    blocked = {"n": 0}
    from playwright.sync_api import sync_playwright
    from session import open_context
    with sync_playwright() as playwright:
        context = open_context(playwright, True)
        for task, run_i in ((task, run_i) for task in tasks for run_i in range(runs)):
            rows.append(_one(context, port, task, run_i, decide, blocked))
            if rows[-1]["stop_reason"] == "model_unavailable":
                break  # the API is over its limit: every task after this would fail the same way
        context.close()
    httpd.shutdown()
    if blocked["n"]:
        raise RuntimeError(f"blocked {blocked['n']} non-local requests")
    served = [row for row in rows if row["stop_reason"] != "model_unavailable"]
    stats = summarize([t for t in tasks if any(r["name"] == t["name"] for r in served)], served, runs, model_label())
    stats["rows"] = rows
    if len(served) < len(tasks) * runs:
        stats["aborted"] = f"model API unavailable: scored {len(served)} of {len(tasks) * runs} planned episodes"
    return stats


def model_label() -> str:
    import os
    base = config.GEMINI_MODEL if config.MODEL == "gemini" else f"{config.MODEL}:{config.STUB_MODE}"
    planner = os.environ.get("HARNESS_PLANNER", "off")
    return base if planner == "off" else f"{base}+plan-{planner}"


def _one(context, port, task, run_i, decide, blocked) -> dict:
    from logger import log_episode
    config.LOG_PATH = config.LOG_DIR / f"{task['name']}_r{run_i}.jsonl"
    if config.LOG_PATH.exists():
        config.LOG_PATH.unlink()
    page = context.new_page()
    page.route("**/*", lambda route: _guard(route, blocked))
    page.goto(f"http://127.0.0.1:{port}/{task['start']}")
    start_url = page.url
    state = TaskState.new(task["goal"], model_label())
    log_episode("episode_start", {"task": task["name"], "goal": task["goal"], "start": page.url, "model": model_label()})
    episode = run_episode(page, state, decide, approve, int(task.get("max_steps") or config.MAX_STEPS))
    ok = finish(page, task, state)
    episode["success"] = bool(ok)
    score = reward(episode)
    log_episode("episode_end", {"success": bool(ok), "reward": score, "turns": episode["num_turns"],
                                "latency_ms": episode["latency_ms"], "final_url": page.url})
    _remember(task["goal"], start_url, state, ok)
    page.close()
    return {"name": task["name"], "suite": task.get("suite", "core"), "run": run_i, "success": int(ok),
            "turns": episode["num_turns"], "latency": episode["latency_ms"], "reward": round(score, 4),
            "stop_reason": episode.get("stop_reason")}


def _remember(goal, url, state, ok) -> None:
    import memory_writer
    from settings import Settings
    memory_writer.write(goal, url, state, ok, Settings.from_env())


def main():
    parser = argparse.ArgumentParser(description="Evaluate the harness on local fixtures")
    parser.add_argument("--runs", type=int, default=config.EVAL_RUNS)
    parser.add_argument("--suite", default="all", choices=("all", "core", "traps"))
    parser.add_argument("--baseline", action="store_true", help="save results/*.json and refresh BASELINE.md")
    parser.add_argument("--planner", choices=("off", "rules", "model"), help="plan steps first (sets HARNESS_PLANNER)")
    args = parser.parse_args()
    if args.planner:
        import os
        os.environ["HARNESS_PLANNER"] = args.planner
    stats = run_eval(args.runs, args.suite)
    print(json.dumps({k: stats[k] for k in ("model", "runs_per_task", "suites")}, indent=2))
    if stats.get("aborted"):
        print("NOT A FULL SCORE, not saved:", stats["aborted"])
    elif args.baseline:
        from results import save
        print("wrote", *save(stats))


if __name__ == "__main__":
    main()
