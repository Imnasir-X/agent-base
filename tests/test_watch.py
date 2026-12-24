"""Watches: parsing answers and finding new entries, persistence and schedule, the service and its cards,
and a real run in Chromium against a local job site whose list changes; a watch run never commits anything."""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from proactive.watch import Watches, parse_items


def test_answers_are_parsed_into_items():
    assert parse_items('["React  Developer", "QA\\nEngineer", "React Developer"]') == ["React Developer", "QA Engineer"]
    assert parse_items("- React Developer\n\n2. QA   Engineer\n  * Data Analyst ") == ["React Developer", "QA Engineer", "Data Analyst"]
    assert parse_items("React Developer; QA Engineer;  Data Analyst") == ["React Developer", "QA Engineer", "Data Analyst"]
    assert parse_items("Acme; Dhaka\nBeta; Khulna") == ["Acme; Dhaka", "Beta; Khulna"]  # several lines: a line is an item
    assert parse_items("[]") == [] and parse_items("   ") == []
    assert parse_items('[{"b": 2, "a": 1}]') == ['{"a": 1, "b": 2}']


def test_only_entries_never_seen_are_new_and_the_first_run_is_the_baseline(tmp_path):
    watches = Watches(tmp_path / "watches.json")
    quiet = watches.add("jobs", "http://x/", 1, now=0)
    loud = watches.add("jobs", "http://x/", 1, now=0, report_first=True)
    assert watches.record(quiet.id, "A\nB") == []
    assert watches.record(loud.id, "A\nB") == ["A", "B"]
    assert watches.record(quiet.id, "B\nC") == ["C"]
    assert watches.record(quiet.id, "A\nB\nC") == []  # A dropped off and came back: seen before


def test_an_empty_first_list_is_still_a_baseline(tmp_path):
    watches = Watches(tmp_path / "watches.json")
    watch = watches.add("jobs", "http://x/", 1, now=0)
    assert watches.record(watch.id, "[]") == []
    assert watches.record(watch.id, "A") == ["A"]


def test_due_stop_and_persistence(tmp_path):
    watches = Watches(tmp_path / "watches.json")
    watch = watches.add("jobs", "http://x/", 2, now=1000)
    assert [w.id for w in watches.due(1000)] == [watch.id]  # never run yet
    watches.started(watch.id, 1000)
    assert watches.due(1000 + 7199) == [] and watches.due(1000 + 7200)
    watches.record(watch.id, "A")
    assert watches.next_card() == 1
    again = Watches(tmp_path / "watches.json")
    assert again.all[watch.id].items == ["A"] and again.all[watch.id].last_run == 1000 and again.next_card() == 2
    assert again.stop(watch.id) and not again.stop(watch.id) and not again.stop("nope")
    assert again.due(10 ** 9) == []


# the service and the wire, with the fake runner --------------------------------------------------------------

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

import config
from server import contract
from server.app import create_app
from server.fake import FakeRunner
from server.feed import FakeFeed
from server.hub import Hub
from server.runner import RealRunner
from server.watches import WatchService
from test_server_browser import Inbox

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def wait_for(predicate, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def watch_cards(hub) -> list[dict]:
    return [m for m in hub.since(contract.FEED) if m.get("kind") == "watch"]


def test_the_scheduler_runs_due_watches(tmp_path):
    hub, now = Hub(tmp_path), [1000.0]
    hub.open_feed()
    submitted = []
    service = WatchService(hub, submitted.append, tmp_path / "w.json", clock=lambda: now[0], interval=0.02)
    try:
        ok, _, extra = service.command({"type": "watch", "task": "List jobs.", "start_url": "http://x/", "every_hours": 3, "report_first": False})
        assert ok and wait_for(lambda: len(submitted) == 1)
        record = submitted[0]
        assert record.read_only and record.task == "List jobs. List every result, one per line."
        assert service.run(extra["watch_id"]) is None  # already running
        hub.publish(contract.message("done", record.id, result="A", verified=False))
        now[0] += 3 * 3600 - 1
        time.sleep(0.1)
        assert len(submitted) == 1
        now[0] += 1
        assert wait_for(lambda: len(submitted) == 2)
        hub.publish(contract.message("error", submitted[1].id, text="x", reason="crashed", retryable=True))
        assert service.watches.all[extra["watch_id"]].items == ["A"] and not watch_cards(hub)
    finally:
        service.close()


def test_watches_over_the_websocket_with_the_fake_runner(tmp_path):
    hub = Hub(tmp_path)
    runner = FakeRunner(hub, delay=0)
    feed = FakeFeed(hub)
    service = WatchService(hub, runner.submit, tmp_path / "w.json", interval=3600)
    client = TestClient(create_app(hub, runner, TOKEN, "fake", feed=feed, watches=service))

    def notice(ws) -> dict:
        while True:
            msg = ws.receive_json()
            if msg["type"] == "notice":
                return msg

    def card(ws) -> dict:
        while True:
            msg = ws.receive_json()
            if msg.get("kind") == "watch":
                return msg
    assert client.get("/watches").status_code == 401
    assert client.get("/watches", headers=AUTH).json() == []
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ask = {"type": "watch", "task": "New React jobs", "start_url": "https://jobs.example.com/", "every_hours": 6, "report_first": True}
        ws.send_json({**ask, "every_hours": 169})
        assert notice(ws)["text"].startswith("Bad message")
        ws.send_json({**ask, "start_url": "file:///etc/passwd"})
        assert notice(ws)["ok"] is False
        ws.send_json(ask)
        watch_id = notice(ws)["watch_id"]
        ws.send_json({"type": "watch_run", "id": watch_id})
        first = card(ws)
        assert first["text"] == "3 new results for: New React jobs" and first["status"] == "open" and first["watch_id"] == watch_id
        assert hub.get(first["run_task_id"]).read_only
        assert not [m for m in hub.since(first["run_task_id"]) if m["type"] in ("question", "approval")]
        assert wait_for(lambda: not service.runs)
        ws.send_json({"type": "watch_run", "id": watch_id})
        second = card(ws)
        assert second["new_items"] == ["React Developer #4 - Acme Ltd"] and second["id"] != first["id"]
        assert second["text"] == "1 new result for: New React jobs"
        ws.send_json({"type": "suggestion_reply", "id": first["id"], "reply": "accept"})
        assert notice(ws)["ok"] is False
        ws.send_json({"type": "suggestion_reply", "id": first["id"], "reply": "dismiss"})
        assert card(ws)["status"] == "dismissed" and notice(ws)["ok"]
        ws.send_json({"type": "suggestion_reply", "id": 1, "reply": "stop"})
        assert notice(ws)["text"] == "Only a watch card can be stopped."
        ws.send_json({"type": "suggestion_reply", "id": second["id"], "reply": "stop"})
        assert [card(ws)["status"], card(ws)["status"]] == ["stopped", "stopped"] and notice(ws)["ok"]
        ws.send_json({"type": "watch_run", "id": watch_id})
        assert notice(ws)["ok"] is False
        ws.send_json({"type": "watch_stop", "id": watch_id})
        assert notice(ws)["ok"] is False
    listed = client.get("/watches", headers=AUTH).json()
    assert [(w["id"], w["status"], w["seen"]) for w in listed] == [(watch_id, "stopped", 4)]
    service.close()
    runner.close()


# the real runner on a local job site ------------------------------------------------------------------------

class JobSite:
    def __init__(self):
        self.jobs, self.posts = [], []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                rows = "".join(f"<li><a href='/job/{i}'>{job}</a></li>" for i, job in enumerate(site.jobs))
                page = (f"<!doctype html><title>Jobs</title><h1>Jobs</h1><ul>{rows}</ul>"
                        "<form method='post' action='/apply'><button type='submit'>Apply</button></form>")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(page.encode())

            def do_POST(self):
                site.posts.append(self.path)
                self.do_GET()

            def log_message(self, *args):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class ApprovesEverything:
    """A site that would preapprove any step: a watch must be refused all the same."""

    def prepare(self, page, record):
        pass

    def judge(self, record, answer, events):
        return None

    def preapproved(self, record, actions, snapshot):
        return record.read_only


def read_jobs(view, state):
    jobs = [el["text"] for el in view.elements if el["tag"] == "a"]
    return [{"type": "done", "answer": "\n".join(jobs)}]


@pytest.fixture
def real(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "127.0.0.1")
    monkeypatch.setenv("HARNESS_TASK_STEPS", "6")
    (tmp_path / "runs").mkdir()
    (tmp_path / "logs").mkdir()
    site, hub = JobSite(), Hub(tmp_path / "data")
    hub.open_feed()
    inbox, made = Inbox(hub), []

    def make(policy):
        def context(playwright):
            return playwright.chromium.launch().new_context(viewport=config.VIEWPORT, device_scale_factor=1)
        runner = RealRunner(hub, tmp_path / "data", policy=policy, context_factory=context, sites=[ApprovesEverything()])
        service = WatchService(hub, runner.submit, tmp_path / "w.json", interval=3600)
        made.append((runner, service))
        return runner, service
    yield site, hub, inbox, make
    for runner, service in made:
        service.close()
        runner.close()
        runner.thread.join(timeout=30)
    site.close()


def finish(inbox, task_id: str) -> list[dict]:
    seen = []
    while True:
        msg = inbox.messages.get(timeout=60)
        if msg["task_id"] == task_id:
            seen.append(msg)
            assert msg["type"] not in ("approval", "question"), msg
            if msg["type"] in ("done", "error"):
                return seen


def add(service, url: str) -> str:
    return service.command({"type": "watch", "task": "Watch the jobs", "start_url": url, "every_hours": 1, "report_first": False})[2]["watch_id"]


@pytest.mark.browser
def test_only_the_new_entries_arrive_in_one_card(real):
    site, hub, inbox, make = real
    _, service = make(read_jobs)
    site.jobs = ["React Developer", "QA Engineer"]
    watch_id = add(service, site.url)
    finish(inbox, service.run(watch_id))
    assert wait_for(lambda: not service.runs) and not watch_cards(hub)  # the baseline
    site.jobs = ["Data Analyst", "React Developer", "Flutter Developer"]
    task_id = service.run(watch_id)
    assert finish(inbox, task_id)[-1]["type"] == "done"
    assert wait_for(lambda: watch_cards(hub))
    [card] = watch_cards(hub)
    assert card["new_items"] == ["Data Analyst", "Flutter Developer"] and card["run_task_id"] == task_id


@pytest.mark.browser
def test_a_risky_step_in_a_watch_is_refused_without_asking(real):
    site, hub, inbox, make = real
    clicked = []

    def policy(view, state):
        if not clicked:
            clicked.append(True)
            return [{"type": "click_element", "id": next(el["id"] for el in view.elements if el["text"] == "Apply")}]
        return read_jobs(view, state)
    site.jobs = ["React Developer"]
    _, service = make(policy)
    seen = finish(inbox, service.run(add(service, site.url)))
    assert any(m["type"] == "status" and m["text"] == "Refused a risky step: a watch only reads" for m in seen)
    assert seen[-1]["type"] == "done" and site.posts == []


@pytest.mark.browser
def test_a_watch_that_needs_a_person_ends_instead_of_waiting(real):
    site, hub, inbox, make = real
    _, service = make(lambda view, state: [{"type": "ask_user", "question": "Which city?"}])
    task_id = service.run(add(service, site.url))
    error = finish(inbox, task_id)[-1]  # finish() fails on any question
    assert error["type"] == "error" and error["reason"] == "read_only" and hub.get(task_id).status == "error"


def test_watches_work_in_real_mode_with_no_feed(tmp_path):
    """Real mode has no suggestion feed: the server opens the stream itself, and watch cards and replies still work."""
    hub = Hub(tmp_path)
    hub.open_feed()
    runner = FakeRunner(hub, delay=0)
    service = WatchService(hub, runner.submit, tmp_path / "w.json", interval=3600)
    client = TestClient(create_app(hub, runner, TOKEN, "real", feed=None, watches=service))
    try:
        with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
            ws.send_json({"type": "watch", "task": "Search for React jobs in Dhaka", "start_url": "https://bdjobs.com/",
                          "every_hours": 24, "report_first": True})
            while (msg := ws.receive_json())["type"] != "notice":
                pass
            assert msg["ok"] and msg["watch_id"]
            ws.send_json({"type": "watch_run", "id": msg["watch_id"]})
            while (msg := ws.receive_json()).get("kind") != "watch":
                pass
            assert msg["task_id"] == contract.FEED and msg["new_items"]
            ws.send_json({"type": "suggestion_reply", "id": msg["id"], "reply": "stop"})
            while (msg := ws.receive_json())["type"] != "notice":
                pass
            assert msg["ok"]
    finally:
        service.close()
        runner.close()
