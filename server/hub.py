"""Task records and their message streams: numbering, replay, live fan-out, disk.

Runners (worker threads) publish contract messages; the hub gives each a seq
(1, 2, 3 ... per task), keeps them for replay, writes them to
<data>/tasks/<id>.jsonl (screenshots as JPEG files next to it, so the log stays
small), and pushes them to every connected WebSocket through its asyncio loop.
A reconnecting app sends resume with the last seq it saw and gets the rest.
"""
import asyncio
import base64
import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from server import contract

FINISHED = ("done", "error")


@dataclass
class TaskRecord:
    id: str
    task: str
    start_url: str = ""
    created: float = field(default_factory=time.time)
    status: str = "queued"  # queued | running | waiting | done | error
    result: str = ""
    seq: int = 0
    read_only: bool = False  # a watch run: the runner refuses every risky step and never asks the app
    files: list = field(default_factory=list)  # names in the files folder the person attached (attachments.py)

    def summary(self) -> dict:
        return asdict(self)


class Hub:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir) / "tasks"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.tasks: dict[str, TaskRecord] = {}
        self.events: dict[str, list[dict]] = {}
        self.listeners: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self.observers: list = []  # callables(msg) run on the publishing thread, e.g. the feed waiting for a task
        self._load()

    # tasks -----------------------------------------------------------------
    def create(self, task: str, start_url: str = "", read_only: bool = False, files=()) -> TaskRecord:
        with self.lock:
            record = TaskRecord(uuid.uuid4().hex[:10], task, start_url or "", read_only=read_only, files=list(files))
            self.tasks[record.id] = record
            self.events[record.id] = []
            self._write_index(record)
            return record

    def summaries(self) -> list[dict]:
        with self.lock:
            return [r.summary() for r in sorted(self.tasks.values(), key=lambda r: r.created, reverse=True) if r.id != contract.FEED]

    def open_feed(self) -> None:
        """A fresh suggestion stream (task_id "suggestions"): its world is new on every start, so old cards are dropped."""
        with self.lock:
            for path in (self.dir / f"{contract.FEED}.json", self.dir / f"{contract.FEED}.jsonl"):
                path.unlink(missing_ok=True)
            self.tasks[contract.FEED] = TaskRecord(contract.FEED, "Suggestions", status="running")
            self.events[contract.FEED] = []

    def get(self, task_id: str) -> TaskRecord | None:
        return self.tasks.get(task_id)

    def set_status(self, task_id: str, status: str) -> None:
        with self.lock:
            self.tasks[task_id].status = status
            self._write_index(self.tasks[task_id])

    # messages --------------------------------------------------------------
    def publish(self, msg: dict) -> dict:
        with self.lock:
            record = self.tasks[msg["task_id"]]
            record.seq += 1
            msg = {**msg, "seq": record.seq}
            self.events[record.id].append(msg)
            if msg["type"] == "approval":
                record.status = "waiting"
            elif msg["type"] == "question":
                record.status = "waiting"
            elif msg["type"] in FINISHED:
                record.status = msg["type"]
                record.result = str(msg.get("result") or msg.get("text") or "")
            elif record.status == "waiting" and record.id != contract.FEED:
                record.status = "running"  # the app answered; runners mark queued -> running themselves
            self._append_disk(msg)
            self._write_index(record)
            listeners = list(self.listeners)
        for observe in list(self.observers):
            observe(msg)
        for loop, queue in listeners:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, msg)
            except RuntimeError:
                pass  # that connection's loop is closed
        return msg

    def since(self, task_id: str, after: int = 0) -> list[dict]:
        with self.lock:
            return [m for m in self.events.get(task_id, []) if m["seq"] > after]

    def listen(self, loop, queue) -> None:
        with self.lock:
            self.listeners.append((loop, queue))

    def unlisten(self, loop, queue) -> None:
        with self.lock:
            self.listeners = [pair for pair in self.listeners if pair != (loop, queue)]

    # disk ------------------------------------------------------------------
    def _append_disk(self, msg: dict) -> None:
        row = dict(msg)
        if row["type"] == "screenshot":
            frame = self.dir / row["task_id"] / f"{row['seq']}.jpg"
            frame.parent.mkdir(exist_ok=True)
            frame.write_bytes(base64.b64decode(row.pop("image")))
            row["frame"] = frame.name
        with (self.dir / f"{msg['task_id']}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _write_index(self, record: TaskRecord) -> None:
        (self.dir / f"{record.id}.json").write_text(json.dumps(record.summary()), encoding="utf-8")

    def _load(self) -> None:
        for index in self.dir.glob("*.json"):
            if index.stem == contract.FEED:
                continue  # an old feed: open_feed starts a new one
            record = TaskRecord(**json.loads(index.read_text(encoding="utf-8")))
            interrupted = record.status in ("queued", "running", "waiting")
            self.tasks[record.id] = record
            self.events[record.id] = []
            log = self.dir / f"{record.id}.jsonl"
            for line in (log.read_text(encoding="utf-8").splitlines() if log.exists() else []):
                row = json.loads(line)
                if "frame" in row:
                    frame = self.dir / record.id / row.pop("frame")
                    row["image"] = base64.b64encode(frame.read_bytes()).decode() if frame.exists() else ""
                self.events[record.id].append(row)
            if interrupted:  # the server restarted under it: end its stream so the app shows an error card
                self.publish(contract.message("error", record.id, text="The server restarted while this task was running.",
                                              reason="server_restart", retryable=True))
