"""Runs watches (proactive/watch.py) through the server's runner and turns new entries into cards.

A run is an ordinary task, marked read_only: the runner refuses every risky step
and never asks the app anything. When it is done, the answer is compared with
what was seen before; new entries go out as one "suggestion" card with kind
"watch" on the feed stream, which the server's feed must have opened already.
A thread starts the due watches; clock and interval are injectable for tests.
"""
import threading
import time

from server import contract

SUFFIX = "List every result, one per line."


class WatchService:
    def __init__(self, hub, submit, path, clock=time.time, interval: float = 60.0):
        from proactive.watch import Watches
        self.hub, self.submit, self.clock = hub, submit, clock
        self.watches, self.lock = Watches(path), threading.RLock()
        self.runs: dict[str, str] = {}  # task_id -> watch_id, while it runs
        self.cards: dict[int, dict] = {}
        hub.observers.append(self._observe)
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._schedule, args=(interval,), daemon=True)
        self.thread.start()

    def _schedule(self, interval: float) -> None:
        while not self.stop_event.wait(interval):
            for watch in self.watches.due(self.clock()):
                self.run(watch.id)

    def run(self, watch_id: str) -> str | None:
        """Start a run now. Returns its task id, or None when it cannot start (unknown, stopped, already running)."""
        with self.lock:
            watch = self.watches.all.get(watch_id)
            if not watch or watch.status != "active" or watch_id in self.runs.values():
                return None
            record = self.hub.create(f"{watch.task.strip().rstrip('.')}. {SUFFIX}", watch.start_url, read_only=True)
            self.runs[record.id] = watch_id
            self.watches.started(watch_id, self.clock())
            self.submit(record)
            return record.id

    def _observe(self, msg: dict) -> None:
        if msg.get("task_id") not in self.runs or msg["type"] not in ("done", "error"):
            return
        with self.lock:
            watch_id = self.runs.pop(msg["task_id"], None)
            # a failed run, or one that finished without an answer, says nothing about the page
            if not watch_id or msg["type"] == "error" or msg.get("result") in ("", "Done."):
                return
            new = self.watches.record(watch_id, msg["result"])
            watch = self.watches.all[watch_id]
            if not new or watch.status != "active":
                return
            ident = contract.WATCH_CARDS + self.watches.next_card()
            text = f"{len(new)} new result{'' if len(new) == 1 else 's'} for: {watch.task}"
            self.cards[ident] = {"id": ident, "kind": "watch", "watch_id": watch_id, "text": text, "new_items": new,
                                 "status": "open", "why": "You asked to be told about this.", "warning": "",
                                 "auto": False, "run_task_id": msg["task_id"]}
            self._publish(ident)

    def _publish(self, ident: int) -> None:
        self.hub.publish(contract.message("suggestion", contract.FEED, **self.cards[ident]))

    def stop(self, watch_id: str) -> bool:
        with self.lock:
            if not self.watches.stop(watch_id):
                return False
            for ident, card in self.cards.items():
                if card["watch_id"] == watch_id and card["status"] != "stopped":
                    card["status"] = "stopped"
                    self._publish(ident)
            return True

    def command(self, msg: dict) -> tuple[bool, str, dict]:
        """watch, watch_stop, watch_run, or a suggestion_reply to a watch card: (ok, notice text, notice extras)."""
        with self.lock:
            kind = msg["type"]
            if kind == "watch":
                watch = self.watches.add(msg["task"], msg["start_url"], msg["every_hours"], self.clock(), msg["report_first"])
                return True, "Watching. The first look starts within a minute.", {"watch_id": watch.id}
            if kind == "watch_run":
                task_id = self.run(msg["id"])
                if not task_id:
                    return False, "No such active watch, or it is running now.", {}
                return True, "Looking now.", {"watch_id": msg["id"], "run_task_id": task_id}
            if kind == "watch_stop":
                done = self.stop(msg["id"])
                return done, "Stopped watching." if done else "No such active watch.", {}
            card = self.cards.get(msg["id"])
            if not card:
                return False, "No such suggestion.", {}
            if msg["reply"] == "stop":
                done = self.stop(card["watch_id"])
                return done, "Stopped watching." if done else "No such active watch.", {}
            if msg["reply"] != "dismiss":
                return False, "A watch card can only be dismissed, or its watch stopped.", {}
            if card["status"] != "open":
                return False, f"That suggestion is already {card['status']}.", {}
            card["status"] = "dismissed"
            self._publish(msg["id"])
            return True, "Dismissed.", {}

    def list(self) -> list[dict]:
        with self.watches.lock:
            keys = ("id", "task", "start_url", "every_hours", "status", "last_run", "created")
            return [{**{k: getattr(w, k) for k in keys}, "seen": len(w.items)} for w in self.watches.all.values()]

    def close(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=5)
