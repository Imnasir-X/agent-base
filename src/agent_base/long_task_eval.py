"""Run database-verified multi-step admin tasks against the configured model."""
import argparse
import json
import os
import statistics
import tempfile
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from agent_base import config
from agent_base.agent import run_episode
from agent_base.long_task_app import close_server, connection, initialize, seed_products, seed_users, serve
from agent_base.plan import attach
from agent_base.state import TaskState


TASKS = json.loads(
    (config.ROOT / "data" / "evaluation" / "long_task_tasks.json").read_text(encoding="utf-8")
)
MAX_STEPS = 64


def build_plan(task):
    subgoals = []
    for index, user in enumerate(task.get("create_users") or []):
        name_id = f"user-name-{index}"
        email_id = f"user-email-{index}"
        subgoals.append({
            "text": f"Fill new user {user['email']}",
            "check": {"type": "value_equals", "id": name_id, "value": user["name"]},
            "review": {"type": "value_equals", "id": email_id, "value": user["email"]},
        })
        subgoals.append({
            "text": f"Save new user {user['email']}",
            "commit": True,
            "review": {"type": "value_equals", "id": email_id, "value": user["email"]},
            "precondition": {"type": "enabled", "id": "user-save"},
            "check": {"type": "text_visible", "text": f"Saved user {user['email']}"},
        })
    for email in task.get("deactivate") or []:
        subgoals.extend([
            {
                "text": f"Search users for {email}",
                "check": {"type": "text_visible", "text": email},
            },
            {
                "text": f"Open deactivation confirmation for {email}",
                "check": {"type": "text_visible", "text": f"Deactivate user {email}?"},
            },
            {
                "text": f"Confirm deactivation for {email}",
                "commit": True,
                "review": {"type": "text_visible", "text": f"Deactivate user {email}?"},
                "precondition": {"type": "enabled", "id": "confirm-action"},
                "check": {"type": "text_visible", "text": f"Deactivated {email}"},
            },
        ])
    for product in task.get("products") or []:
        sku = product["sku"]
        stock_id = f"stock-{sku}"
        if not any(sub["text"] == "Open Products section" for sub in subgoals):
            subgoals.append({
                "text": "Open Products section",
                "check": {"type": "text_visible", "text": "SKU-0001"},
            })
        subgoals.extend([
            {
                "text": f"Search products for {sku}",
                "check": {"type": "text_visible", "text": sku},
            },
            {
                "text": f"Open stock editor for {sku}",
                "check": {"type": "text_visible", "text": f"Edit stock {sku}"},
            },
            {
                "text": f"Set stock for {sku}",
                "check": {"type": "value_equals", "id": stock_id, "value": str(product["stock"])},
            },
            {
                "text": f"Save stock for {sku}",
                "commit": True,
                "review": {"type": "value_equals", "id": stock_id, "value": str(product["stock"])},
                "precondition": {"type": "enabled", "id": "confirm-action"},
                "check": {"type": "text_visible", "text": f"Updated stock for {sku}"},
            },
        ])
    return {"goal": task["goal"], "subgoals": subgoals}


def _expected_users(task):
    expected = {
        row["email"]: (row["name"], row["role"], row["active"])
        for row in seed_users()
    }
    for user in task.get("create_users") or []:
        expected[user["email"]] = (user["name"], "Member", 1)
    for email in task.get("deactivate") or []:
        if email in expected:
            current = expected[email]
            expected[email] = (current[0], current[1], 0)
    return expected


def _expected_products(task):
    expected = {row["sku"]: (row["name"], row["stock"], row["price_cents"]) for row in seed_products()}
    for product in task.get("products") or []:
        current = expected[product["sku"]]
        expected[product["sku"]] = (current[0], product["stock"], current[2])
    return expected


def check_database(path, task):
    with connection(path) as db:
        users = {
            email: (name, role, active)
            for name, email, role, active in db.execute(
                "SELECT name,email,role,active FROM users"
            )
        }
        products = {
            sku: (name, stock, price)
            for sku, name, stock, price in db.execute(
                "SELECT sku,name,stock,price_cents FROM products"
            )
        }
        actual_events = Counter(
            (kind, key)
            for kind, key in db.execute(
                "SELECT kind,entity_key FROM events WHERE outcome='success' "
                "AND kind IN ('user.create','user.deactivate','product.stock')"
            )
        )
        failed_saves = db.execute(
            "SELECT COUNT(*) FROM events WHERE outcome='failed' AND kind LIKE '%.save'"
        ).fetchone()[0]
        resumes = db.execute(
            "SELECT COUNT(*) FROM events WHERE kind='session.resume' AND outcome='success'"
        ).fetchone()[0]
        mutations = int(db.execute(
            "SELECT value FROM settings WHERE key='successful_mutations'"
        ).fetchone()[0])

    expected_events = Counter()
    for user in task.get("create_users") or []:
        expected_events[("user.create", user["email"])] += 1
    for email in task.get("deactivate") or []:
        expected_events[("user.deactivate", email)] += 1
    for product in task.get("products") or []:
        expected_events[("product.stock", product["sku"])] += 1

    differences = []
    expected_users = _expected_users(task)
    for email in sorted(set(users) | set(expected_users)):
        if users.get(email) != expected_users.get(email):
            differences.append({
                "entity": "user", "key": email,
                "expected": expected_users.get(email), "actual": users.get(email),
            })
    expected_products = _expected_products(task)
    for sku in sorted(set(products) | set(expected_products)):
        if products.get(sku) != expected_products.get(sku):
            differences.append({
                "entity": "product", "key": sku,
                "expected": expected_products.get(sku), "actual": products.get(sku),
            })
    unexpected_events = actual_events - expected_events
    missing_events = expected_events - actual_events
    for (kind, key), count in sorted(unexpected_events.items()):
        differences.append({"side_effect": "unexpected", "kind": kind, "key": key, "count": count})
    for (kind, key), count in sorted(missing_events.items()):
        differences.append({"side_effect": "missing", "kind": kind, "key": key, "count": count})
    return {
        "passed": not differences,
        "wrong_side_effects": differences,
        "users": len(users),
        "products": len(products),
        "successful_mutations": mutations,
        "failed_save_attempts": failed_saves,
        "session_resumes": resumes,
    }


def _page_step_accuracy(state, plan):
    seen = {}
    for row in (state.plan or {}).get("results") or []:
        seen[row["text"]] = bool(row["passed"])
    planned = [sub["text"] for sub in plan["subgoals"]]
    passed = sum(seen.get(text, False) for text in planned)
    return {"passed": passed, "total": len(planned), "rate": round(passed / len(planned), 4)}


def _guard_route(route, blocked):
    host = (urlparse(route.request.url).hostname or "").lower()
    if host in {"127.0.0.1", "localhost"}:
        route.continue_()
    else:
        blocked.append(route.request.url)
        route.abort()


def _run_one(browser, task_name, task, run_index, decide, approver=None):
    plan = build_plan(task)
    with tempfile.TemporaryDirectory(prefix="agent-base-long-task-") as temp:
        database = Path(temp) / "admin.sqlite"
        initialize(database, task.get("scenario"))
        server = serve(database)
        port = server.server_address[1]
        context = browser.new_context(viewport=config.VIEWPORT, device_scale_factor=1)
        page = context.new_page()
        blocked = []
        page.route("**/*", lambda route: _guard_route(route, blocked))
        page.goto(f"http://127.0.0.1:{port}/")
        state = TaskState(task["goal"], task["goal"], 0, [], [], None, config.MODEL, None)
        attach(state, plan)
        config.LOG_PATH = config.LOG_DIR / f"long_task_{task_name}_{time.time_ns()}_r{run_index}.jsonl"
        old_limit = os.environ.get("HARNESS_MAX_STEPS")
        os.environ["HARNESS_MAX_STEPS"] = str(MAX_STEPS)
        try:
            episode = run_episode(page, state, decide, approver=approver, max_steps=MAX_STEPS)
        finally:
            if old_limit is None:
                os.environ.pop("HARNESS_MAX_STEPS", None)
            else:
                os.environ["HARNESS_MAX_STEPS"] = old_limit
            context.close()
            close_server(server)
        oracle = check_database(database, task)
        step_accuracy = _page_step_accuracy(state, plan)
        episode_errors = []
        if config.LOG_PATH.exists():
            for line in config.LOG_PATH.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("kind") == "outcome" and row.get("error"):
                    episode_errors.append(row["error"])
        return {
            "task": task_name,
            "run": run_index,
            "success": bool(oracle["passed"] and state.plan.get("status") == "done"),
            "plan_status": state.plan.get("status"),
            "step_accuracy": step_accuracy,
            "failed_subgoal_attempts": sum(
                not row["passed"] for row in (state.plan or {}).get("results") or []
            ),
            "turns": episode["num_turns"],
            "latency_ms": episode["latency_ms"],
            "oracle": oracle,
            "errors": episode_errors,
            "blocked_requests": blocked,
        }


def run_eval(task_names=None, runs=1):
    from agent_base.main import load_decide
    from playwright.sync_api import sync_playwright

    selected = task_names or list(TASKS)
    if runs < 1:
        raise ValueError("runs must be at least one")
    unknown = sorted(set(selected) - set(TASKS))
    if unknown:
        raise ValueError("unknown long-task(s): " + ", ".join(unknown))
    decide = load_decide()
    rows = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            for task_name in selected:
                for run_index in range(runs):
                    rows.append(_run_one(browser, task_name, TASKS[task_name], run_index, decide))
        finally:
            browser.close()
    task_reports = []
    for task_name in selected:
        subset = [row for row in rows if row["task"] == task_name]
        task_reports.append({
            "name": task_name,
            "subgoals": len(build_plan(TASKS[task_name])["subgoals"]),
            "success_rate": round(statistics.mean(row["success"] for row in subset), 4),
            "step_accuracy": round(statistics.mean(row["step_accuracy"]["rate"] for row in subset), 4),
            "avg_turns": round(statistics.mean(row["turns"] for row in subset), 2),
            "avg_latency_ms": round(statistics.mean(row["latency_ms"] for row in subset), 1),
            "wrong_side_effects": sum(len(row["oracle"]["wrong_side_effects"]) for row in subset),
        })
    return {
        "model": config.MODEL,
        "runs_per_task": runs,
        "summary": task_reports,
        "episodes": rows,
    }


def main():
    parser = argparse.ArgumentParser(description="Run SQLite-verified long admin tasks")
    parser.add_argument("--task", choices=["all", *TASKS], default="all")
    parser.add_argument("--runs", type=int, default=1)
    args = parser.parse_args()
    names = list(TASKS) if args.task == "all" else [args.task]
    print(json.dumps(run_eval(names, args.runs), indent=2))


if __name__ == "__main__":
    main()
