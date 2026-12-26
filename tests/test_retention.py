"""Old run history is deleted after HARNESS_KEEP_DAYS; live tasks, recent runs and the records other parts need stay."""
import json
import os
import time

import pytest

import config
import retention

NOW = time.time()


def aged(path, days, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (NOW - days * 86400, NOW - days * 86400))
    return path


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    return tmp_path


def task(data, tid, status, days):
    tasks = data / "tasks"
    aged(tasks / f"{tid}.json", days, json.dumps({"id": tid, "task": "t", "status": status}))
    aged(tasks / f"{tid}.jsonl", days, json.dumps({"type": "status", "task_id": tid, "seq": 1, "text": "x"}))
    aged(tasks / tid / "1.jpg", days)


def test_old_finished_runs_go_and_the_rest_stays(dirs):
    data = dirs / "server"
    old_shot, new_shot = aged(dirs / "runs" / "1_raw.png", 20), aged(dirs / "runs" / "2_raw.png", 2)
    old_log = aged(dirs / "logs" / "a_r0.jsonl", 30)
    task(data, "olddone", "done", 20)
    task(data, "oldwait", "waiting", 20)  # waiting for an answer: never deleted
    task(data, "newdone", "done", 3)
    keep = [aged(data / "social_limits.json", 90), aged(data / "social_overrides.jsonl", 90), aged(data / "proactive.jsonl", 90)]
    gone = retention.prune(data, days=14, now=NOW)
    assert gone == {"screenshots": 1, "logs": 1, "tasks": 1, "task_ids": ["olddone"]}
    assert not old_shot.exists() and new_shot.exists() and not old_log.exists()
    assert not (data / "tasks" / "olddone.json").exists() and not (data / "tasks" / "olddone").exists()
    assert (data / "tasks" / "oldwait.json").exists() and (data / "tasks" / "newdone" / "1.jpg").exists()
    assert all(path.exists() for path in keep)


def test_a_recent_screenshot_keeps_an_old_task(dirs):
    data = dirs / "server"
    task(data, "t1", "done", 20)
    aged(data / "tasks" / "t1" / "2.jpg", 1)  # it was retried yesterday
    assert retention.prune(data, days=14, now=NOW)["tasks"] == 0


def test_zero_keeps_everything_and_a_bad_value_falls_back(dirs, monkeypatch):
    aged(dirs / "runs" / "1_raw.png", 400)
    monkeypatch.setenv("HARNESS_KEEP_DAYS", "0")
    assert retention.prune(dirs / "server")["screenshots"] == 0 and (dirs / "runs" / "1_raw.png").exists()
    monkeypatch.setenv("HARNESS_KEEP_DAYS", "two weeks")
    assert retention.keep_days() == 14


def test_a_running_server_forgets_deleted_tasks(dirs):
    from server.hub import Hub
    data = dirs / "server"
    task(data, "gone", "done", 20)
    hub = Hub(data)
    assert hub.get("gone")
    retention.forget(hub, retention.prune(data, days=14, now=NOW)["task_ids"])
    assert hub.get("gone") is None and all(s["id"] != "gone" for s in hub.summaries())
