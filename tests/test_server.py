"""The app server: auth, the six messages, every command, replay, persistence, with the fake runner.

No browser: FakeRunner plays scripted tasks (HARNESS_FAKE_DELAY 0). The real
runner's own test lives in test_server_browser.py.
"""
import base64
import time

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server import contract
from server.app import create_app
from server.fake import FakeRunner
from server.hub import Hub

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def setup(tmp_path):
    hub = Hub(tmp_path)
    runner = FakeRunner(hub, delay=0)
    client = TestClient(create_app(hub, runner, TOKEN, "fake"))
    yield client, hub, runner
    runner.close()


def until(ws, kind, task_id=None):
    """Read messages until one of this type (for this task) arrives; return all read."""
    seen = []
    for _ in range(50):
        msg = ws.receive_json()
        seen.append(msg)
        if msg["type"] == kind and (task_id is None or msg.get("task_id") == task_id):
            return seen
    raise AssertionError(f"no {kind} in {[m['type'] for m in seen]}")


def start(ws, task, ref="r1"):
    ws.send_json({"type": "start", "task": task, "client_ref": ref})
    ack = ws.receive_json()
    assert ack["type"] == "notice" and ack["ok"] and ack["client_ref"] == ref
    return ack["task_id"]


# auth -----------------------------------------------------------------------
def test_health_is_open_and_everything_else_needs_the_token(setup):
    client, _, _ = setup
    assert client.get("/health").json() == {"ok": True, "mode": "fake"}
    assert client.get("/tasks").status_code == 401
    assert client.get("/tasks", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/tasks", headers=AUTH).json() == []
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws?token=nope") as ws:
            ws.receive_json()
    assert closed.value.code == 4401
    with client.websocket_connect("/ws", headers=AUTH) as ws:  # a header works as well as ?token=
        ws.send_json({"type": "stop", "task_id": "missing"})
        assert ws.receive_json()["text"] == "No such task."


# the full happy path ----------------------------------------------------------
def test_question_approval_done(setup):
    client, hub, _ = setup
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        tid = start(ws, "search React jobs on bdjobs")
        seen = until(ws, "question", tid)
        assert [m["type"] for m in seen][:4] == ["status", "handoff", "status", "screenshot"]
        assert seen[0]["text"] == "Queued"
        assert (seen[1]["specialist"], seen[1]["leg"], seen[1]["legs"]) == ("browser", 1, 1)  # one kind of work: one leg
        shot = next(m for m in seen if m["type"] == "screenshot")
        assert base64.b64decode(shot["image"])[:2] == b"\xff\xd8"  # a JPEG
        question = seen[-1]
        assert question["id"] == "q1" and question["text"].endswith("?")
        assert [m["seq"] for m in seen] == list(range(1, len(seen) + 1))
        assert all(m["task_id"] == tid and m["ts"] > 0 for m in seen)
        assert hub.get(tid).status == "waiting"

        ws.send_json({"type": "answer", "task_id": tid, "question_id": "q1", "text": "Dhaka"})
        approval = until(ws, "approval", tid)[-1]
        assert approval["id"] == "a1" and approval["action"] == "Search"
        assert approval["fields"] == {"Keyword": "search React jobs on bdjobs", "City": "Dhaka"}

        ws.send_json({"type": "approve", "task_id": tid, "approval_id": "a1"})
        done = until(ws, "done", tid)[-1]
        assert "Found 3 jobs" in done["result"] and "Dhaka" in done["result"] and done["verified"] is False
    record = client.get(f"/tasks/{tid}", headers=AUTH).json()
    assert record["status"] == "done" and "Found 3 jobs" in record["result"]


def test_a_payment_card_asks_for_a_slide(setup):  # for building the slide-to-confirm widget against the fake server
    client, _, _ = setup
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        tid = start(ws, "Pay for a premium listing on jobs.example.com")
        until(ws, "question", tid)
        ws.send_json({"type": "answer", "task_id": tid, "question_id": "q1", "text": "Dhaka"})
        approval = until(ws, "approval", tid)[-1]
        assert (approval["action"], approval["weight"], approval["fields"]["Amount"]) == ("Pay $9.00", "money", "$9.00")
        ws.send_json({"type": "reject", "task_id": tid, "approval_id": "a1"})
        assert until(ws, "error", tid)[-1]["text"] == "You rejected 'Pay $9.00', so I stopped there."


def test_reject_ends_with_a_retryable_error(setup):
    client, _, _ = setup
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        tid = start(ws, "find jobs")
        until(ws, "question", tid)
        ws.send_json({"type": "answer", "task_id": tid, "question_id": "q1", "text": ""})
        approval = until(ws, "approval", tid)[-1]
        assert approval["fields"]["City"] == "Dhaka"  # an empty answer keeps the default
        ws.send_json({"type": "reject", "task_id": tid, "approval_id": "a1"})
        error = until(ws, "error", tid)[-1]
        assert error["reason"] == "not_approved" and error["retryable"] is True


def test_quick_and_fail_endings(setup):
    client, _, _ = setup
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        quick = start(ws, "quick jobs", "a")
        kinds = [m["type"] for m in until(ws, "done", quick) if m["task_id"] == quick]
        assert "question" not in kinds and "approval" not in kinds
        failing = start(ws, "quick fail", "b")
        error = until(ws, "error", failing)[-1]
        assert error["reason"] == "model_error" and error["retryable"] is True


# commands that do not fit ----------------------------------------------------
def test_stale_or_wrong_ids_are_refused_without_ending_the_task(setup):
    client, _, _ = setup
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        tid = start(ws, "jobs")
        until(ws, "question", tid)
        ws.send_json({"type": "approve", "task_id": tid, "approval_id": "a1"})  # nothing to approve yet
        refused = until(ws, "notice")[-1]
        assert refused["ok"] is False and "approval" in refused["text"]
        ws.send_json({"type": "answer", "task_id": tid, "question_id": "q9", "text": "x"})
        assert until(ws, "notice")[-1]["ok"] is False
        ws.send_json({"type": "dance", "task_id": tid})
        assert until(ws, "notice")[-1]["text"].startswith("Bad message")
        ws.send_json({"type": "start", "task": ""})
        assert until(ws, "notice")[-1]["text"].startswith("Bad message")
        ws.send_json({"type": "answer", "task_id": tid, "question_id": "q1", "text": "Khulna"})  # still waiting: works
        assert until(ws, "approval", tid)[-1]["fields"]["City"] == "Khulna"


def test_stop_while_waiting_and_after_finishing(setup):
    client, hub, _ = setup
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        tid = start(ws, "jobs")
        until(ws, "question", tid)
        ws.send_json({"type": "stop", "task_id": tid})
        error = until(ws, "error", tid)[-1]
        assert error["reason"] == "user_stop" and error["text"] == "Stopped."
        ws.send_json({"type": "stop", "task_id": tid})
        assert until(ws, "notice")[-1]["text"] == "That task is not running."
    assert hub.get(tid).status == "error"
    assert client.post(f"/tasks/{tid}/stop", headers=AUTH).status_code == 409


# replay, REST, persistence ---------------------------------------------------
def test_resume_replays_after_a_seq_and_rest_matches(setup):
    client, _, _ = setup
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        tid = start(ws, "jobs")
        first = until(ws, "question", tid)
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:  # the phone reconnects
        ws.send_json({"type": "resume", "task_id": tid, "after": 2})
        replayed = [ws.receive_json() for _ in range(len(first) - 2)]
        assert [m["seq"] for m in replayed] == [m["seq"] for m in first[2:]]
        ws.send_json({"type": "answer", "task_id": tid, "question_id": "q1", "text": "Dhaka"})
        until(ws, "approval", tid)
    events = client.get(f"/tasks/{tid}/events?after=0", headers=AUTH).json()
    assert [m["type"] for m in events[:len(first)]] == [m["type"] for m in first]
    assert client.get("/tasks/nope", headers=AUTH).status_code == 404


def test_rest_start_and_stop(setup):
    client, _, _ = setup
    created = client.post("/tasks", json={"task": "jobs"}, headers=AUTH).json()
    assert created["task"] == "jobs" and created["status"] in ("queued", "running", "waiting")
    listed = client.get("/tasks", headers=AUTH).json()
    assert listed[0]["id"] == created["id"]
    assert client.post(f"/tasks/{created['id']}/stop", headers=AUTH).json() == {"ok": True}
    assert client.post("/tasks", json={"task": ""}, headers=AUTH).status_code == 422


def test_history_survives_a_restart(tmp_path):
    hub = Hub(tmp_path)
    done = hub.create("finished one")
    hub.publish(contract.message("screenshot", done.id, image=base64.b64encode(b"\xff\xd8jpeg").decode()))
    hub.publish(contract.message("done", done.id, result="ok", verified=True))
    cut = hub.create("cut short")
    hub.set_status(cut.id, "running")
    hub.publish(contract.message("status", cut.id, text="Working"))

    again = Hub(tmp_path)  # a new server process on the same data
    assert again.get(done.id).status == "done" and again.get(done.id).result == "ok"
    replay = again.since(done.id)
    assert replay[0]["image"] == base64.b64encode(b"\xff\xd8jpeg").decode() and replay[1]["type"] == "done"
    assert (tmp_path / "tasks" / done.id / "1.jpg").exists()  # frames live on disk, not in the log
    assert again.get(cut.id).status == "error"
    last = again.since(cut.id)[-1]
    assert last["type"] == "error" and last["reason"] == "server_restart" and last["seq"] == 2


# the contract's helpers -------------------------------------------------------
def test_describe_and_approval_labels():
    assert contract.describe({"type": "click_element", "params": {"text": "Apply"}}) == "Clicking 'Apply'"
    assert contract.describe({"type": "goto", "params": {"url": "https://bdjobs.com/x"}}) == "Opening bdjobs.com"
    assert contract.describe({"type": "type", "params": {"text": "React"}}) == "Typing 'React'"
    assert contract.approval_label([{"type": "click_element", "params": {"text": "Send"}}]) == "Send"
    assert contract.approval_label([{"type": "key", "params": {"key": "Enter"}}]) == "Press Enter"
    assert contract.stopped("t", "user_stop")["retryable"] is True
    assert contract.stopped("t", "domain_blocked")["retryable"] is False
    with pytest.raises(AssertionError):
        contract.message("notice", "t")


def test_the_owner_sets_rules_and_a_dial_per_area(setup):
    client, hub, _ = setup
    got = client.get("/areas", headers=AUTH).json()
    assert got["areas"] == [] and [level["id"] for level in got["levels"]] == ["draft", "ask", "edits", "alone"]
    assert client.put("/areas", json={"areas": []}).status_code == 401
    support = {"name": "Support", "sites": ["shop.example.com"], "dial": "edits", "rules": "I issue refunds myself."}
    saved = client.put("/areas", json={"areas": [support]}, headers=AUTH).json()["areas"]
    assert saved == [dict(support, words=[])] and client.get("/areas", headers=AUTH).json()["areas"] == saved
    assert (hub.dir.parent / "areas.json").exists()  # where the runner reads it when a task starts
    bad = client.put("/areas", json={"areas": [dict(support, dial="whatever")]}, headers=AUTH)
    assert bad.status_code == 400 and "dial" in bad.json()["detail"]
    assert client.get("/areas", headers=AUTH).json()["areas"] == saved  # a refused save changes nothing


def test_files_both_ways(setup):
    from test_attachments import png
    client, hub, _ = setup
    assert client.post("/files?name=a.png", content=png()).status_code == 401
    up = client.post("/files?name=../screen shot.png", content=png(), headers=AUTH)
    assert up.status_code == 200 and up.json()["name"] == "screen shot.png" and up.json()["kind"] == "image"
    bad = client.post("/files?name=page.png", content=b"<html><script>alert(1)</script>", headers=AUTH)
    assert bad.status_code == 400 and "doesn't look like" in bad.json()["detail"]
    assert client.post("/files?name=clip.mp4", content=b"x", headers=AUTH).json()["detail"].startswith("Videos")
    big = client.post("/files?name=big.txt", content=b"a", headers={**AUTH, "Content-Length": str(30 * 1024 * 1024)})
    assert big.status_code == 413
    got = client.get("/files/screen shot.png", headers=AUTH)
    assert got.status_code == 200 and got.content == png() and got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff" and "sandbox" in got.headers["content-security-policy"]
    assert client.get("/files/..%2Fsecret", headers=AUTH).status_code == 404

    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.send_json({"type": "start", "task": "quick report of React jobs as a spreadsheet", "files": ["screen shot.png"],
                      "client_ref": "f1"})
        tid = ws.receive_json()["task_id"]
        seen = until(ws, "done", tid)
    assert any(m.get("text") == "Got what you attached: screen shot.png" for m in seen)
    made = next(m for m in seen if m["type"] == "file")
    assert (made["name"], made["kind"], made["made"]) == ("jobs.csv", "text", True)
    csv = client.get("/files/jobs.csv", headers=AUTH)
    assert csv.headers["content-disposition"].startswith("attachment") and csv.text.startswith("Title,Company,City")
    assert {f["name"] for f in client.get("/files", headers=AUTH).json()} == {"screen shot.png", "jobs.csv"}
    assert client.get(f"/tasks/{tid}", headers=AUTH).json()["files"] == ["screen shot.png"]  # kept with the task


def test_an_answer_sent_the_moment_a_card_appears_is_taken(tmp_path):
    hub = Hub(tmp_path)
    runner, refused = FakeRunner(hub, delay=0), []

    def at_once(msg):  # on the publishing thread, so before the runner does anything else
        if msg["type"] == "question":
            refused.append(runner.command({"type": "answer", "task_id": msg["task_id"], "question_id": msg["id"], "text": "Dhaka"}))
        if msg["type"] == "approval":
            refused.append(runner.command({"type": "approve", "task_id": msg["task_id"], "approval_id": msg["id"]}))
    hub.observers.append(at_once)
    runner.submit(hub.create("find jobs"))
    runner_done = time.time() + 10
    while len(refused) < 2 and time.time() < runner_done:
        time.sleep(0.01)
    runner.close()
    assert refused == [None, None]
