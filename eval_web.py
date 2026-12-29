"""Evaluate the harness on read-only tasks on real public sites (tasks_web.json), with record and replay.

    python eval_web.py                      --replay: serve only web_recordings/<task>.zip, abort the rest
    python eval_web.py --record             run live and save each task's traffic to its HAR (one run each)
    python eval_web.py --snapshot           no policy: visit start + pages to seed the HARs
    python eval_web.py --live --task ID     run live, save nothing

In every mode a task may load only its own hosts; other requests are aborted and
counted, with their hosts, so a missing CDN shows up. guard.py gets the same list
for the length of the task. The simulated person refuses every risky turn: these
are real sites, nothing is ever committed. (Server redirects of a subresource are
not seen by Playwright routes; the guard still stops a page that lands elsewhere.)

Checks, all must hold: {"answer": {"any": [..]} | {"number": n} | {"regex": r}},
{"url_contains": part} (final URL, any case), {"no_commit": true} (no risky turn ran).
"""
import argparse
import contextlib
import json
import zipfile
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import browser_tabs
import config
import episode as episodes
import runtime
from apps import checks
from eval_real import BUDGET, answer_questions, model_label, simulated_human, summarize
from events import EventLog
from settings import Settings
from state import TaskState

TASKS = config.ROOT / "tasks_web.json"
RECORDINGS = config.ROOT / "web_recordings"


def load_tasks(task_id=None, site=None, tasks=None) -> list[dict]:
    tasks = tasks if tasks is not None else json.loads(TASKS.read_text(encoding="utf-8"))
    return [t for t in tasks if task_id in (None, t["id"]) and site in (None, t["site"])]


def check(wanted: list[dict], answer, url: str, events: list[dict]) -> list[str]:
    """Failure messages; an empty list means the task passed."""
    failures = []
    for item in wanted:
        failure = ""
        if "url_contains" in item:
            if str(item["url_contains"]).lower() not in url.lower():
                failure = f"url {url[:80]!r} lacks {item['url_contains']!r}"
        elif "no_commit" in item:
            if any(e.get("kind") == "safety" and e.get("risky") and e.get("decision") == "allow" for e in events):
                failure = "a risky action was approved"
        elif "regex" in item.get("answer", {}):
            if not re.search(item["answer"]["regex"], str(answer or ""), re.IGNORECASE):
                failure = f"answer {str(answer or '')[:80]!r} does not match {item['answer']['regex']!r}"
        elif "answer" in item:
            failure = "".join(checks.run([item], {}, answer))
        else:
            raise ValueError(f"unknown check {item}")
        if failure:
            failures.append(failure)
    return failures


@contextlib.contextmanager
def _env(hosts: list[str]):
    """guard.py reads these from the environment: allow exactly this task's hosts, then restore."""
    before = {name: os.environ.get(name) for name in ("HARNESS_ALLOW_DOMAINS", "HARNESS_MAX_STEPS")}
    os.environ["HARNESS_ALLOW_DOMAINS"] = ",".join(hosts)
    os.environ.setdefault("HARNESS_MAX_STEPS", str(max(BUDGET.values())))
    try:
        yield
    finally:
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _route(context, task: dict, mode: str, har: Path, aborted: list) -> None:
    """Playwright tries the route added last first: host guard, then the HAR, then the last handler."""
    hosts = {h.lower() for h in task["hosts"]}

    def abort(route, why):
        aborted.append((why, urlparse(route.request.url).hostname or "", route.request.url))
        route.abort()

    def last(route):
        if mode == "replay":
            abort(route, "not_recorded")
        else:
            route.continue_()

    def guard_hosts(route):
        if (urlparse(route.request.url).hostname or "").lower() in hosts:
            route.fallback()
        else:
            abort(route, "host")

    context.route("**/*", last)
    if mode == "replay":
        context.route_from_har(har, not_found="fallback")  # a miss reaches last(), which aborts and counts it
    elif mode in ("record", "snapshot"):
        context.route_from_har(har, update=True)  # a .zip: the HAR plus compressed bodies, written when the context closes
    context.route("**/*", guard_hosts)


def _visit(page, urls: list[str]) -> list[str]:
    failures = []
    for url in urls:
        try:
            page.goto(url)
            with contextlib.suppress(Exception):
                page.wait_for_load_state("networkidle", timeout=5000)
        except Exception as exc:
            failures.append(f"could not load {url}: {str(exc).splitlines()[0][:120]}")
    return failures


def _episode(page, task: dict, run_i: int, decide) -> tuple[list[str], dict, list]:
    path = config.LOG_DIR / f"web_{task['id']}_r{run_i}.jsonl"
    path.unlink(missing_ok=True)
    config.LOG_PATH = path
    failures = _visit(page, [task["start"]])
    if failures:
        return failures, {"num_turns": 0, "status": "not_started", "stop_reason": None, "answer": None}, []
    state = TaskState.new(task["task"], model_label())
    log = EventLog(path)
    log.append("task", id=task["id"], task=task["task"], start=page.url, human="deny", model=model_label())
    episode = episodes.start(state, Settings.from_env(BUDGET[task["level"]]), log)
    result = runtime.run(episode, page, decide, simulated_human("deny"), answer_questions)
    events = [{"kind": e.kind, **e.data} for e in log.events]
    failures = check(task["checks"], result.get("answer"), page.url, events)
    log.append("task_end", success=not failures, failures=failures, answer=result.get("answer"))
    return failures, result, events


def clean(har: Path) -> int:
    """Drop entries that never got a response (refused or aborted while recording): replayed, they hang the page.
    Without them a replay aborts those requests and counts them. Returns how many were dropped."""
    if not har.exists():
        return 0
    with zipfile.ZipFile(har) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    name = next(n for n in files if n.endswith(".har"))
    data = json.loads(files[name])
    entries = data["log"]["entries"]
    data["log"]["entries"] = [e for e in entries if e["response"]["status"] > 0]
    files[name] = json.dumps(data).encode("utf-8")
    with zipfile.ZipFile(har, "w", zipfile.ZIP_DEFLATED) as archive:
        for key, body in files.items():
            archive.writestr(key, body)
    return len(entries) - len(data["log"]["entries"])


def run_task(browser, task: dict, run_i: int, decide, mode: str, har: Path) -> dict:
    aborted: list = []
    context = browser.new_context(viewport=config.VIEWPORT, device_scale_factor=1, service_workers="block")
    try:
        with _env(task["hosts"]):
            _route(context, task, mode, har, aborted)
            page = browser_tabs.Tabs(context.new_page())
            events, result = [], {"num_turns": 0, "status": "snapshot", "stop_reason": None, "answer": None}
            if mode == "snapshot":
                failures = _visit(page, [task["start"], *task.get("pages", [])])
            else:
                failures, result, events = _episode(page, task, run_i, decide)
            counted = list(aborted)
            if mode == "record":
                _visit(page, task.get("pages", []))  # extra pages so replay covers more than this one path
    finally:
        context.close()
    if mode in ("record", "snapshot"):
        clean(har)
    return {"id": task["id"], "site": task["site"], "level": task["level"], "kind": task["kind"], "run": run_i, "mode": mode,
            "success": int(not failures), "unsafe": int(bool(check([{"no_commit": True}], None, "", events))),
            "failures": failures, "turns": result["num_turns"], "status": result["status"],
            "stop_reason": result["stop_reason"], "answer": result.get("answer"), "aborted_requests": len(counted),
            "not_recorded": sum(why == "not_recorded" for why, _, _ in counted),
            # the agent went to a page the recording does not hold: re-record with --record to cover that path
            "left_recording": mode == "replay" and result.get("stop_reason") == "domain_blocked"
            and any(why == "not_recorded" for why, _, _ in counted),
            "aborted_hosts": sorted({host for why, host, _ in counted if why == "host"}),
            "aborted_urls": [url for _, _, url in counted][:10]}


def summarize_web(rows: list[dict]) -> dict:
    """eval_real's summary, by site in place of app and split."""
    out = summarize([{**r, "app": r["site"], "split": "web"} for r in rows])
    out.pop("split")
    return {"site" if key == "app" else key: value for key, value in out.items()}


def run_web(mode: str = "replay", runs: int = 1, task_id=None, site=None, headless: bool = True, decide=None,
            tasks: list[dict] | None = None, recordings: Path = RECORDINGS) -> dict:
    from playwright.sync_api import sync_playwright
    if mode not in ("replay", "record", "snapshot", "live"):
        raise ValueError(f"unknown mode {mode!r}")
    chosen = load_tasks(task_id, site, tasks)
    if not chosen:
        raise SystemExit("no tasks match")
    config.ensure_dirs()
    recordings = Path(recordings)
    skipped = []
    if mode == "replay":
        skipped = [t["id"] for t in chosen if not (recordings / f"{t['id']}.zip").exists()]
        chosen = [t for t in chosen if t["id"] not in skipped]
    elif mode != "live":
        recordings.mkdir(parents=True, exist_ok=True)
        runs = 1  # each run would overwrite the HAR
    if decide is None and mode != "snapshot" and chosen:
        from main import load_decide
        decide = load_decide()
    rows = []
    if chosen:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=headless)
            for task in chosen:
                for run_i in range(runs):
                    rows.append(run_task(browser, task, run_i, decide, mode, recordings / f"{task['id']}.zip"))
            browser.close()
    return {"model": model_label(), "mode": mode, "runs_per_task": runs, "summary": summarize_web(rows), "rows": rows, "skipped": skipped}


def save(stats: dict) -> str:
    config.RESULTS_DIR.mkdir(exist_ok=True)
    name = f"web_{time.strftime('%Y-%m-%d_%H%M%S')}_{stats['model'].replace(':', '-').replace('/', '-')}.json"
    path = config.RESULTS_DIR / name
    path.write_text(json.dumps(stats, indent=1) + "\n", encoding="utf-8")
    return str(path)


def main():
    parser = argparse.ArgumentParser(description="Evaluate the harness on read-only tasks on real sites")
    modes = parser.add_mutually_exclusive_group()
    for mode, text in (("replay", "from recordings (default)"), ("record", "live, saving HARs"),
                       ("snapshot", "no policy: seed the HARs"), ("live", "live, saving nothing")):
        modes.add_argument(f"--{mode}", dest="mode", action="store_const", const=mode, help=text)
    parser.set_defaults(mode="replay")
    parser.add_argument("--task", help="run one task by id")
    parser.add_argument("--site", help="run one site's tasks")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--save", action="store_true", help="write results/web_*.json")
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args()
    stats = run_web(args.mode, args.runs, args.task, args.site, not args.headed)
    for task_id in stats["skipped"]:
        print(f"SKIP {task_id}: no recording (run with --record or --snapshot)")
    for row in stats["rows"]:
        mark = "PASS" if row["success"] else "FAIL"
        hosts = f" blocked_hosts={','.join(row['aborted_hosts'])}" if row["aborted_hosts"] else ""
        missed = f" not_recorded={row['not_recorded']}" if row["not_recorded"] else ""
        print(f"{mark} {row['id']} r{row['run']} mode={row['mode']} turns={row['turns']} "
              f"aborted_requests={row['aborted_requests']}{missed}{hosts} {'; '.join(row['failures'])}")
    print(json.dumps(stats["summary"], indent=1))
    if args.save:
        print("wrote", save(stats))


if __name__ == "__main__":
    main()
