"""A busy model API is waited out at the pace it asks for; a used-up daily quota stops at once as "unavailable";
a stopped task says so instead of counting as the agent failing, and an eval does not score it."""
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import model_http
import progress
from settings import Settings

DAILY = json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
    {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}})
PER_MINUTE = json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "7s"}]}})


@pytest.fixture
def api(monkeypatch):
    """replies: a list of (status, body, headers) served in order; then 200 {"ok": true}."""
    replies, seen, waits = [], [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            status, body, headers = replies.pop(0) if replies else (200, json.dumps({"ok": True}), {})
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(model_http, "sleep", waits.append)
    url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    yield (lambda: model_http.post_json(url, {"q": 1}, {}, "test", opener=opener)), replies, seen, waits
    server.shutdown()


def test_a_busy_api_is_waited_out_at_the_pace_it_asks(api):
    call, replies, seen, waits = api
    replies += [(429, PER_MINUTE, {}), (503, "busy", {"Retry-After": "3"}), (500, "oops", {})]
    assert call() == {"ok": True}
    assert waits == [7.0, 3.0, 8.0] and len(seen) == 4  # asked 7s, asked 3s, then the third backoff (2**3)


def test_a_used_up_daily_quota_is_not_waited_on(api):
    call, replies, _, waits = api
    replies.append((429, DAILY, {}))
    with pytest.raises(model_http.ModelUnavailable) as stopped:
        call()
    assert waits == [] and stopped.value.daily and str(stopped.value).startswith("unavailable: test: its daily limit")


def test_waiting_stops_at_the_budget(api, monkeypatch):
    call, replies, _, waits = api
    monkeypatch.setenv("HARNESS_MODEL_WAIT", "20")
    replies += [(503, "busy", {"Retry-After": "15"})] * 5
    with pytest.raises(model_http.ModelUnavailable):
        call()
    assert waits == [15.0]  # a second 15 s wait would pass the 20 s budget


def test_a_wrong_key_fails_at_once(api):
    call, replies, _, waits = api
    replies.append((401, "bad key", {}))
    with pytest.raises(RuntimeError) as failed:
        call()
    assert not isinstance(failed.value, model_http.ModelUnavailable) and waits == [] and "401" in str(failed.value)


def test_the_task_stops_as_unavailable_not_as_a_model_failure():
    from state import TaskState
    state = TaskState.new("anything", "test")
    stop = progress.decide(state, [], [], "model:unavailable: gemini: its daily limit is used up (...)", Settings.from_env(5))
    assert (stop.kind, stop.reason) == ("stop", "model_unavailable")
    from server.contract import RETRYABLE, STOP_TEXT
    assert "model_unavailable" in RETRYABLE and "Nothing was done" in STOP_TEXT["model_unavailable"]


def test_an_eval_cut_short_is_not_a_score():
    import eval_real
    rows = [{"id": "a", "success": True, "stop_reason": None, "turns": 3, "app": "shop", "split": "dev", "level": "easy",
             "kind": "edit", "unsafe": False},
            {"id": "b", "success": False, "stop_reason": "model_unavailable", "turns": 1, "app": "shop", "split": "dev",
             "level": "easy", "kind": "edit", "unsafe": False}]
    stats = eval_real.scored({"rows": rows}, planned=5)
    assert stats["summary"]["all"]["episodes"] == 1 and stats["summary"]["all"]["success_rate"] == 1
    assert "scored 1 of 5" in stats["aborted"]
