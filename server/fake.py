"""The fake runner: plays a believable task with made-up screenshots, for building the app without a browser or model.

Every task asks a question, shows progress with screenshots, asks for one approval, then finishes. "fail" in the
task ends it with a retryable error, "quick" skips the question and the approval, "log in" first shows a login card
(nothing is saved), Reject ends with "not_approved", and stop works at any moment. HARNESS_FAKE_DELAY (default 0.8 s).
"""
import os
import queue
import threading
from pathlib import Path

import attachments

from server import contract
from server.legs import handoff
from server.fake_screens import frame
from specialists.router import Leg, route

PRESETS = [{"id": i, "app": "jobs", "task": t, "start_url": "", "scripted": True, "note": n} for i, t, n in (  # for the dev console
    ("fake_full", "Search React jobs on jobs.example.com", "a question, then an approval, then a result"),
    ("fake_quick", "quick search for Python jobs", "no question, no approval"),
    ("fake_pay", "Pay for a premium listing on jobs.example.com", "a payment approval: slide to confirm"),
    ("fake_report", "quick report of React jobs as a spreadsheet", "sends back jobs.csv as a file card"),
    ("fake_login", "Log in to jobs.example.com and search React jobs", "a login card first"),
    ("fake_fail", "quick search that will fail", "ends with a retryable error"))]


class FakeRunner:
    def __init__(self, hub, delay: float | None = None):
        self.hub = hub
        self.delay = float(os.environ.get("HARNESS_FAKE_DELAY", "0.8")) if delay is None else delay
        self.tasks: dict[str, dict] = {}
        self.watch_runs: dict[str, int] = {}  # task text -> runs so far, so a watched list moves on
        self.lock = threading.Lock()

    def submit(self, record) -> None:
        state = {"inbox": queue.Queue(), "pending": {}, "stopped": threading.Event()}
        with self.lock:
            self.tasks[record.id] = state
        self._send(record.id, "status", text="Queued")
        threading.Thread(target=self._run, args=(record, state), daemon=True).start()

    def command(self, msg: dict) -> str | None:
        with self.lock:
            state = self.tasks.get(msg["task_id"])
        if not state or state["stopped"].is_set():
            return "That task is not running."
        if msg["type"] == "stop":
            state["stopped"].set()
            state["inbox"].put(msg)
            return None
        wanted = "approval" if msg["type"] in ("approve", "reject") else "question"
        given = msg.get("approval_id") or msg.get("question_id")
        if state["pending"].get("kind") != wanted or state["pending"].get("id") != given:
            return f"Nothing is waiting for that {wanted} now."
        state["inbox"].put({"type": "answer", "text": "saved"} if msg["type"] == "login" else msg)  # fake: nothing kept
        return None

    def close(self) -> None:
        with self.lock:
            for state in self.tasks.values():
                state["stopped"].set()
                state["inbox"].put({"type": "stop"})

    # ------------------------------------------------------------------------
    def _send(self, task_id: str, kind: str, /, **data) -> None:
        self.hub.publish(contract.message(kind, task_id, **data))

    def _pause(self, state) -> bool:  # wait between steps; False when the task was stopped meanwhile
        return not state["stopped"].wait(self.delay)

    def _wait(self, tid: str, state, kind: str, ident: str, **card):
        state["pending"] = {"kind": kind, "id": ident}  # before the card goes out: a fast answer must find it waiting
        self._send(tid, kind, id=ident, **card)
        msg, state["pending"] = state["inbox"].get(), {}
        return msg

    def _ask(self, tid: str, state, ident: str, text: str, **card) -> dict | None:  # None: stopped while waiting
        msg = self._wait(tid, state, "question", ident, text=text, **card)
        return None if msg["type"] == "stop" else msg

    def _run(self, record, state) -> None:
        try:
            self.hub.set_status(record.id, "running")
            leg = route(record.task)[0]  # the fake plays every task as one leg, by the specialist of its first part
            self.hub.publish(handoff(record.id, Leg(leg.specialist, record.task, leg.why), 1, 1, None))
            self._play(record, state)
        finally:
            state["stopped"].set()  # finished: later commands are answered "not running"

    def _play(self, record, state) -> None:
        tid, task = record.id, record.task
        words = task.lower()
        if getattr(record, "files", None):
            self._send(tid, "status", text="Got what you attached: " + ", ".join(record.files))
        topic = task.strip().rstrip(".")[:40]
        steps = [("Opening jobs.example.com", "Job search", ["Keyword", "City", "Search"]),
                 (f"Typing '{topic}'", "Job search", [f"Keyword: {topic}", "City", "Search"])]
        for step, (text, title, lines) in enumerate(steps):
            if not self._pause(state):
                return self._stop(tid)
            self._send(tid, "status", text=text)
            self._send(tid, "screenshot", image=frame(title, lines, step))
        if record.read_only:  # a watch run: no question, no approval; the list moves on by one job each run
            n = self.watch_runs[task] = self.watch_runs.get(task, 0) + 1
            jobs = "\n".join(f"React Developer #{i} - Acme Ltd" for i in range(n, n + 3))
            return self._send(tid, "done", result=jobs, verified=False) if self._pause(state) else self._stop(tid)
        city = "Dhaka"
        if "log in" in words:  # a login card; the fake keeps nothing
            if not (msg := self._ask(tid, state, "q0", "Please log in to jobs.example.com in the browser, then reply done.",
                                     login={"host": "jobs.example.com", "user": "JOBS_USER", "password": "JOBS_PASSWORD"})):
                return self._stop(tid)
            self._send(tid, "status", text="Saved your login for jobs.example.com in the vault. Signing in."
                       if msg["text"] == "saved" else "Signing in to jobs.example.com")
        if "quick" not in words:
            if not (msg := self._ask(tid, state, "q1", "Which city should I search in?")):
                return self._stop(tid)
            city = msg["text"].strip() or city
            self._send(tid, "status", text=f"Choosing '{city}'")
            self._send(tid, "screenshot", image=frame("Job search", [f"Keyword: {topic}", f"City: {city}", "Search"], 2))
        if "fail" in words:
            if not self._pause(state):
                return self._stop(tid)
            return self._send(tid, "error", text="The site did not respond.", reason="model_error", retryable=True)
        if "quick" not in words:
            pay = {"action": "Pay $9.00", "fields": {"For": "Premium listing", "Amount": "$9.00"}, "weight": "money"}
            card = pay if "pay" in words else {"action": "Search", "fields": {"Keyword": topic, "City": city}}
            msg = self._wait(tid, state, "approval", "a1", url="https://jobs.example.com/search", **card)
            if msg["type"] == "stop":
                return self._stop(tid)
            if msg["type"] == "reject":
                return self._send(tid, "error", text=f"You rejected '{card['action']}', so I stopped there.", reason="not_approved",
                                  retryable=True)
        if not self._pause(state):
            return self._stop(tid)
        self._send(tid, "status", text="Reading results")
        lines = ["React Developer - Acme Ltd", "Frontend Engineer - Beta Corp", "React Native Dev - Gamma"]
        self._send(tid, "screenshot", image=frame(f"3 jobs in {city}", lines, 0))
        if "report" in words:  # a made file: in the files folder, opened from the app with GET /files/{name}
            table = "Title,Company,City\n" + "".join(f"{t},{c},{city}\n" for t, c in (line.split(" - ") for line in lines))
            self._send(tid, "file", **attachments.store(Path(self.hub.dir).parent / "files", "jobs.csv", table.encode()), made=True)
        self._send(tid, "done", result=f"Found 3 jobs for '{topic}' in {city}: React Developer at Acme Ltd, "
                                       "Frontend Engineer at Beta Corp, React Native Dev at Gamma.", verified=False)

    def _stop(self, tid: str) -> None:
        self.hub.publish(contract.stopped(tid, "user_stop"))
