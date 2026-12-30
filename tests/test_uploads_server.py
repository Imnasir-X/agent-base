"""A whole task through the real runner: export a file from one app, send it from another. No model."""
import pytest

pytest.importorskip("fastapi")
import attachments
import config
from actions import Action
from apps.mail import Mail
from apps.shop import Shop
from apps.web import AppServer
from server.hub import Hub
from server.runner import RealRunner
from specialists import router
from test_server_browser import Inbox

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("uploads")
    patch = pytest.MonkeyPatch()
    for name in ("runs", "logs"):
        (tmp / name).mkdir()
    patch.setattr(config, "RUN_DIR", tmp / "runs")
    patch.setattr(config, "LOG_DIR", tmp / "logs")
    patch.setenv("HARNESS_MAX_STEPS", "30")
    server = AppServer([Mail(), Shop()]).start()
    hub, turns = Hub(tmp / "data"), []
    inbox = Inbox(hub)

    def policy(view, state):
        return [turns.pop(0)(view)] if turns else [Action("done", {"answer": "Sent"})]

    def context(playwright):
        return playwright.chromium.launch().new_context(viewport=config.VIEWPORT, device_scale_factor=1)
    runner = RealRunner(hub, tmp / "data", policy=policy, context_factory=context)

    def play(task, start, steps, files=(), read_only=False):
        turns[:] = steps
        record = hub.create(task, server.url(start), files=list(files), read_only=read_only)
        runner.submit(record)
        seen = []
        while not seen or seen[-1]["type"] not in ("done", "error"):
            seen.append(inbox.messages.get(timeout=60))
            if seen[-1]["type"] == "approval":
                runner.command({"type": "approve", "task_id": record.id, "approval_id": seen[-1]["id"]})
        return seen
    yield server, runner, play
    runner.close()
    runner.thread.join(timeout=30)
    server.stop()
    patch.undo()


def _at(words, make):
    return lambda view: make(next(el["id"] for el in view.elements if words in (el.get("label") or "") + (el.get("text") or "")))


def click(words):
    return _at(words, lambda eid: Action("click_element", {"id": eid}))


def fill(words, text):
    return _at(words, lambda eid: Action("type", {"id": eid, "text": text}))


def put(words, name):
    return _at(words, lambda eid: Action("upload", {"id": eid, "files": [name]}))


def test_a_download_reaches_the_app_and_can_be_mailed(world):
    server, runner, play = world
    go = lambda view: Action("goto", {"url": server.url("/mail/compose")})  # noqa: E731
    seen = play("Export the orders and send them to ada@example.com", "/shop/orders",
                [click("Export all"), go, fill("To", "ada@example.com"), fill("Subject", "Orders"),
                 put("Attach a file", "orders.csv"), click("Send")])
    kept = next(m for m in seen if m["type"] == "file")
    assert (kept["name"], kept["kind"], kept["downloaded"]) == ("orders.csv", "text", True)
    upload, send = [m for m in seen if m["type"] == "approval"]
    assert upload["action"] == "Upload orders.csv" and upload["fields"]["Goes to"] == "127.0.0.1"
    assert upload["fields"]["File"].startswith("orders.csv (") and str(runner.files_dir) not in repr(seen)
    assert send["action"] == "Send" and send["fields"]["Attach a file"] == "orders.csv"
    assert seen[-1]["type"] == "done", seen[-1]
    mail = server.state()["tables"]["mail"]["messages"][-1]
    assert mail["to"] == "ada@example.com" and mail["attached"].startswith("orders.csv (")


def test_a_file_the_task_names_need_not_be_attached(world):
    server, runner, play = world
    attachments.store(runner.files_dir, "cv.pdf", b"%PDF-1.4 cv")
    seen = play("Send cv.pdf to hr@example.com", "/mail/compose", [])
    assert any(m.get("text") == "From your files folder: cv.pdf" for m in seen)


def test_a_watch_keeps_no_download(world):
    server, runner, play = world
    before = sorted(p.name for p in runner.files_dir.iterdir())
    seen = play("Read the orders", "/shop/orders", [click("Export all")], read_only=True)
    assert not [m for m in seen if m["type"] == "file"] and sorted(p.name for p in runner.files_dir.iterdir()) == before


def test_a_task_that_sends_a_word_file_stays_in_the_browser(tmp_path):
    (tmp_path / "cv.docx").write_bytes(b"x")
    for task in ("Apply for the designer job with cv.docx", "Upload cv.docx to the form", "Apply with cv.docx"):
        assert [leg.specialist for leg in router.route(task, tmp_path, "")] == ["browser"], task
