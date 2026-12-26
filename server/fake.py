"""The fake runner: plays a believable task with made-up screenshots, for building the app without a browser or model.

Every task asks a question, shows progress with screenshots, asks for one approval, then finishes. "fail" in the
task ends it with a retryable error, "quick" skips the question and the approval, Reject ends with "not_approved",
and stop works at any moment. HARNESS_FAKE_DELAY: seconds between steps (default 0.8).
"""
import io
import os
import queue
import threading

from PIL import Image, ImageDraw

from server import contract
from server.legs import handoff
from server.runner import jpeg
from specialists.router import Leg, route

PRESETS = [{"id": i, "app": "jobs", "task": t, "start_url": "", "scripted": True, "note": n} for i, t, n in (  # for the dev console
    ("fake_full", "Search React jobs on jobs.example.com", "a question, then an approval, then a result"),
    ("fake_quick", "quick search for Python jobs", "no question, no approval"),
    ("fake_fail", "quick search that will fail", "ends with a retryable error"))]


def frame(title: str, lines: list[str], step: int) -> str:
    """A fake browser screenshot: address bar, a heading, a few lines, a highlighted box."""
    image = Image.new("RGB", (720, 450), (246, 247, 249))
    pen = ImageDraw.Draw(image)
    pen.rectangle([0, 0, 720, 36], fill=(29, 35, 48))
    pen.rounded_rectangle([12, 7, 600, 29], 8, fill=(58, 66, 82))
    pen.text((24, 12), "https://jobs.example.com/search", fill=(220, 226, 236))
    pen.text((24, 56), title, fill=(29, 35, 48))
    for i, line in enumerate(lines):
        y = 96 + i * 44
        pen.rounded_rectangle([24, y, 696, y + 34], 6, fill=(255, 255, 255), outline=(227, 230, 234))
        pen.text((36, y + 11), line, fill=(60, 66, 80))
    highlight = 96 + (step % max(1, len(lines))) * 44
    pen.rounded_rectangle([22, highlight - 2, 698, highlight + 36], 7, outline=(232, 93, 63), width=3)
    out = io.BytesIO()
    image.save(out, "PNG")
    return jpeg(out.getvalue())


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
        state["inbox"].put(msg)
        return None

    def close(self) -> None:
        with self.lock:
            for state in self.tasks.values():
                state["stopped"].set()
                state["inbox"].put({"type": "stop"})

    # ------------------------------------------------------------------------
    def _send(self, task_id: str, kind: str, **data) -> None:
        self.hub.publish(contract.message(kind, task_id, **data))

    def _pause(self, state) -> bool:
        """Wait between steps; False when the task was stopped meanwhile."""
        return not state["stopped"].wait(self.delay)

    def _wait(self, state, kind: str, ident: str):
        state["pending"] = {"kind": kind, "id": ident}
        msg = state["inbox"].get()
        state["pending"] = {}
        return msg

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
        if "quick" not in words:
            self._send(tid, "question", id="q1", text="Which city should I search in?")
            msg = self._wait(state, "question", "q1")
            if msg["type"] == "stop":
                return self._stop(tid)
            city = msg["text"].strip() or city
            self._send(tid, "status", text=f"Choosing '{city}'")
            self._send(tid, "screenshot", image=frame("Job search", [f"Keyword: {topic}", f"City: {city}", "Search"], 2))
        if "fail" in words:
            if not self._pause(state):
                return self._stop(tid)
            return self._send(tid, "error", text="The site did not respond.", reason="model_error", retryable=True)
        if "quick" not in words:
            self._send(tid, "approval", id="a1", action="Search", fields={"Keyword": topic, "City": city},
                       url="https://jobs.example.com/search")
            msg = self._wait(state, "approval", "a1")
            if msg["type"] == "stop":
                return self._stop(tid)
            if msg["type"] == "reject":
                return self._send(tid, "error", text="You rejected 'Search', so I stopped there.", reason="not_approved",
                                  retryable=True)
        if not self._pause(state):
            return self._stop(tid)
        self._send(tid, "status", text="Reading results")
        lines = ["React Developer - Acme Ltd", "Frontend Engineer - Beta Corp", "React Native Dev - Gamma"]
        self._send(tid, "screenshot", image=frame(f"3 jobs in {city}", lines, 0))
        self._send(tid, "done", result=f"Found 3 jobs for '{topic}' in {city}: React Developer at Acme Ltd, "
                                       "Frontend Engineer at Beta Corp, React Native Dev at Gamma.", verified=False)

    def _stop(self, tid: str) -> None:
        self.hub.publish(contract.stopped(tid, "user_stop"))
