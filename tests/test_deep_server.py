"""Found by testing the server hard: a double tap, a Stop while the browser opens, and odd start addresses."""
import queue
import threading
import time

import pytest

import areas
import config
from actions import Action
from loop_rig import click
from local_site import Site
from server.hub import Hub
from server.runner import RealRunner, start_address

TWO = """<h1>Orders</h1><form method=post action=/a><label for=m>Message to Ada</label><input id=m name=m value=hello><button>Send to Ada</button></form>
<form method=post action=/b><label for=n>Message to Bob</label><input id=n name=n value=secret><button>Send to Bob</button></form>"""


class Phone:
    def __init__(self, tmp_path, monkeypatch, turns, start_s=0.0):
        monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
        monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "127.0.0.1")
        self.site, self.opening, left = Site(), threading.Event(), list(turns)
        self.site.pages.update({"/": TWO, "/a": TWO, "/b": TWO})
        self.queue, self.all = queue.Queue(), []

        def context(playwright):
            self.opening.set()
            time.sleep(start_s)
            return playwright.chromium.launch().new_context(viewport=config.VIEWPORT)
        self.hub = Hub(tmp_path / "data")
        self.hub.observers.append(lambda msg: (self.all.append(msg), self.queue.put(msg)))
        self.runner = RealRunner(self.hub, tmp_path / "data", context_factory=context,
                                 policy=lambda view, state: [left.pop(0)(view) if left else Action("done", {"answer": "ok"})])

    def until(self, *kinds):
        while True:
            msg = self.queue.get(timeout=60)
            if msg["type"] in kinds:
                return msg

    def start(self, task, address):
        record = self.hub.create(task, address)
        self.runner.submit(record)
        return record

    def posts(self):
        return [path for method, path, _, _ in self.site.seen if method == "POST"]


@pytest.fixture
def phone(tmp_path, monkeypatch):
    made = []

    def make(turns=(), **options):
        made.append(Phone(tmp_path, monkeypatch, turns, **options))
        return made[-1]
    yield make
    for one in made:
        one.runner.close()
        one.site.httpd.shutdown()


def url(phone):
    return f"http://127.0.0.1:{phone.site.httpd.server_port}/"


def test_a_double_tap_approves_one_card_only(phone):
    p = phone([click("Send to Ada"), click("Send to Bob")])
    record = p.start("Send the message to Ada, then send the message to Bob", url(p))
    first = p.until("approval")
    tap = {"type": "approve", "task_id": record.id, "approval_id": first["id"]}
    assert p.runner.command(tap) is None
    assert "Nothing is waiting" in p.runner.command(tap)
    second = p.until("approval", "done", "error")
    assert second["type"] == "approval" and second["id"] != first["id"]
    time.sleep(1)
    assert p.posts() == ["/a"]  # Bob waits for a decision of its own
    p.runner.command({"type": "reject", "task_id": record.id, "approval_id": second["id"]})
    p.until("done", "error")
    assert p.posts() == ["/a"]


def test_stop_while_the_browser_opens_stops_the_task(phone, tmp_path):
    p = phone([click("Send to Ada")], start_s=1)
    areas.save(tmp_path / "data" / "areas.json", [{"name": "Shop", "sites": ["127.0.0.1"], "dial": "alone"}])
    record = p.start("Send the message to Ada", url(p))
    assert p.opening.wait(30)
    assert p.runner.command({"type": "stop", "task_id": record.id}) is None
    assert p.until("done", "error")["reason"] == "user_stop"
    time.sleep(3)
    assert p.posts() == [] and [m["type"] for m in p.all if m["type"] in ("done", "error")] == ["error"]


@pytest.mark.parametrize("given, opened", [
    ("jobs.example.com", "https://jobs.example.com"), ("jobs.example.com:8080/a", "https://jobs.example.com:8080/a"),
    (" https://x.test/a?b=1 ", "https://x.test/a?b=1"), ("localhost:8000", "http://localhost:8000"), ("", "about:blank")])
def test_an_address_is_read_as_meant(given, opened):
    assert start_address(given) == (opened, "")


@pytest.mark.parametrize("given", ["file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "view-source:http://x.test", "http://[bad",
                                   "ftp://x.test", "http://", "find me a job"])
def test_only_web_pages_are_opened(given):
    address, why = start_address(given)
    assert address == "" and "web address" in why


def test_a_site_that_does_not_answer_is_said_in_plain_words(phone):
    p = phone()
    p.start("Read the page", "http://127.0.0.1:9/")
    end = p.until("done", "error")
    assert end["reason"] == "site_unreachable" and "Page.goto" not in end["text"]
