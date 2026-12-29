"""Where does the time go? Runs tasks as the evals do and splits every turn into its parts.

  python speed.py --task shop_ship_1007 --task mail_compose      practice apps (tasks_real.json, dev tasks)
  python speed.py --web books_travel --web github_flask_license  live websites (tasks_web.json)
  python speed.py --web-file tasks_dictated.json                 your own live tasks, in the shape of tasks_web.json
  --json out.json keeps every turn, --by-task adds one line per task.

Each part's time is its own: a screenshot taken while acting counts as "screenshot", not "act" too. Timing wraps the
functions for this process only; the harness itself is not changed and carries no timers.
"""
import argparse
import functools
import json
import os
import signal
import statistics
import time
import urllib.error
import urllib.request

import config

TURNS: list[dict] = []  # one dict per turn: part -> seconds, plus "total"
_stack: list[list] = []  # [part, started, seconds spent in timed parts inside it]


def timed(part: str, fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        frame = [part, time.perf_counter(), 0.0]
        _stack.append(frame)
        try:
            return fn(*args, **kwargs)
        finally:
            _stack.pop()
            spent = time.perf_counter() - frame[1]
            if TURNS and _stack:
                TURNS[-1][part] = TURNS[-1].get(part, 0.0) + spent - frame[2]
                _stack[-1][2] += spent
    return inner


def _tries(fn):
    """Every HTTP attempt of a model call, so a slow answer and a refused, repeated one can be told apart."""
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        started, status = time.perf_counter(), "ok"
        turn = TURNS[-1] if TURNS else None  # a spare model's late thread must not write into the next turn
        try:
            return fn(*args, **kwargs)
        except urllib.error.HTTPError as exc:
            status = str(exc.code)
            raise
        except Exception as exc:
            status = type(exc).__name__
            raise
        finally:
            if turn is not None:
                turn.setdefault("tries", []).append([status, round(time.perf_counter() - started, 2)])
    return inner


def _turn(fn):
    @functools.wraps(fn)
    def inner(episode, *args, **kwargs):
        TURNS.append({"task": episode.state.task})
        started = time.perf_counter()
        frame = ["other", started, 0.0]
        _stack.append(frame)
        try:
            return fn(episode, *args, **kwargs)
        finally:
            _stack.pop()
            TURNS[-1]["total"] = time.perf_counter() - started
            TURNS[-1]["other"] = TURNS[-1]["total"] - frame[2]
            tries = TURNS[-1].get("tries", [])
            if len(tries) > 1 or TURNS[-1]["total"] > 5:
                print(f"  slow turn: {TURNS[-1]['total']:.1f} s, model tries {tries}", flush=True)
    return inner


def install() -> None:
    """Wrap each part where it is looked up. Playwright's own page methods carry the waits and the screenshots."""
    from playwright.sync_api import Page

    import actions
    import model_http
    import perception
    import runtime
    import verifier
    for owner, name, part in (
            (Page, "wait_for_load_state", "wait for network"), (Page, "wait_for_timeout", "fixed pause"),
            (Page, "screenshot", "screenshot"), (perception, "_scan", "read elements"), (perception, "_draw", "draw boxes"),
            (perception, "_cover", "draw boxes"), (perception, "dom_hash", "page hash"), (actions, "dom_hash", "page hash"),
            (actions, "pixels_differ", "compare pictures"), (runtime, "observe", "look (rest)"),
            (runtime, "execute_turn", "act"), (verifier, "check_turn", "check"), (model_http, "sleep", "model limit wait")):
        setattr(owner, name, timed(part, getattr(owner, name)))
    runtime.turn = _turn(runtime.turn)
    urllib.request.urlopen = _tries(urllib.request.urlopen)


def report(turns: list[dict]) -> str:
    """Seconds per turn and the share of each part, biggest first."""
    if not turns:
        return "no turns"
    turns = [turn for turn in turns if "total" in turn]  # the last one may have been cut off
    total = sum(turn["total"] for turn in turns)
    parts = sorted({key for turn in turns for key in turn} - {"task", "total", "tries"}, key=lambda p: -sum(t.get(p, 0) for t in turns))
    lines = [f"{len(turns)} turns, {total:.1f} s, {total / len(turns):.2f} s a turn (median "
             f"{statistics.median(t['total'] for t in turns):.2f}, slowest {max(t['total'] for t in turns):.2f})"]
    for part in parts:
        spent = [turn.get(part, 0.0) for turn in turns]
        lines.append(f"  {part:<18}{sum(spent) / len(turns):7.2f} s a turn {100 * sum(spent) / total:5.1f}%   slowest {max(spent):.2f}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Split every turn's time into its parts")
    parser.add_argument("--task", action="append", default=[], help="a dev task of tasks_real.json")
    parser.add_argument("--web", action="append", default=[], help="a task of tasks_web.json, on the live site")
    parser.add_argument("--web-file", help="live tasks from this file")
    parser.add_argument("--json", help="write every turn here")
    parser.add_argument("--by-task", action="store_true")
    args = parser.parse_args()
    install()
    import eval_real
    import eval_web
    import models
    models.Adapter.__call__ = timed("model", models.Adapter.__call__)
    policy = models.load(config.MODEL)
    os.environ.setdefault("HARNESS_MAX_STEPS", "30")
    rows = []
    signal.signal(signal.SIGTERM, lambda *_: (finish(rows, args), os._exit(1)))  # cut off: say what is known so far
    for task in args.task:
        rows += eval_real.run_eval(1, "dev", None, task)["rows"]
    web = list(args.web)
    custom = json.load(open(args.web_file, encoding="utf-8")) if args.web_file else None
    for task in web + [t["id"] for t in custom or []]:
        rows += eval_web.run_web("live", 1, task, decide=policy, tasks=custom if task not in web else None)["rows"]
    finish(rows, args)


def finish(rows: list[dict], args) -> None:
    for row in rows:
        print("PASS" if row["success"] else "FAIL", row["id"], f"turns={row['turns']}", row["stop_reason"] or row["status"],
              repr(row.get("answer")), "; ".join(row["failures"]))
    if args.by_task:
        for name in dict.fromkeys(turn["task"] for turn in TURNS):
            print(name[:90] + ": " + report([t for t in TURNS if t["task"] == name]).splitlines()[0])
    print(report(TURNS), flush=True)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({"model": config.model_name(), "rows": rows, "turns": TURNS}, handle, indent=1)


if __name__ == "__main__":
    main()
