"""The spare model (model_spare.py) against a fake API: it helps a busy or slow main model and never hides its mistakes.
No key, no network."""
import json
import threading
import time
from collections import deque
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from test_attachments import png

import config
import eval_real
import eval_runner
import gemini_compat
import model_chat
import model_http
import model_spare
import models
from state import TaskState

DONE = json.dumps({"actions": [{"type": "done", "params": {"answer": "ok"}}]})
MAIN, SPARE = "deepseek-flash", "spare-model"
BUSY = (503, "overloaded", {}, 0)


@pytest.fixture
def api(monkeypatch):
    """replies[model]: (status, content, headers, delay) served in order, then DONE at once. seen: the models asked."""
    replies, seen, waits, release = {}, [], [], threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            model = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
            seen.append(model)
            queued = replies.get(model)
            status, content, headers, delay = queued.pop(0) if queued else (200, DONE, {}, 0)
            release.wait(delay)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            body = {"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 10, "completion_tokens": 2}}
            self.wfile.write(json.dumps(body).encode() if status == 200 else content.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    monkeypatch.setitem(model_chat.HOSTS, "deepseek", replace(model_chat.HOSTS["deepseek"], url=url))
    monkeypatch.setitem(config.CHAT_MODELS, "deepseek", MAIN)
    monkeypatch.setattr(gemini_compat, "URL", url)
    monkeypatch.setattr(model_http, "sleep", waits.append)
    monkeypatch.setattr(model_spare, "SENT", deque())
    for name in ("DEEPSEEK_EFFORT", "GEMINI_EFFORT", "HARNESS_FALLBACK_PER_HOUR", "HARNESS_MODEL_WAIT", "HARNESS_PLANNER"):
        monkeypatch.delenv(name, raising=False)
    for name, value in (("DEEPSEEK_API_KEY", "sk-test"), ("GEMINI_API_KEY", "sk-test"), ("DEEPSEEK_FALLBACK", SPARE),
                        ("HARNESS_HEDGE_S", "0.2"), ("NO_PROXY", "127.0.0.1"), ("no_proxy", "127.0.0.1")):
        monkeypatch.setenv(name, value)
    yield SimpleNamespace(replies=replies, seen=seen, waits=waits)
    release.set()
    server.shutdown()


@pytest.fixture
def screen(tmp_path):
    path = tmp_path / "som.png"
    path.write_bytes(png())
    return SimpleNamespace(som_screenshot_path=str(path), url="http://shop/", elements=[], text="", state={}, hints={})


def ask(screen, name="deepseek"):
    adapter = models.load(name)
    actions = adapter(screen, TaskState.new("Check it", "t"))
    assert actions[0].type == "done"
    return adapter.last_usage


def test_a_busy_main_model_is_answered_by_the_spare_which_is_named(api, screen):
    api.replies[MAIN] = [BUSY]
    used = ask(screen)
    assert api.seen == [MAIN, SPARE] and api.waits == []
    assert (used["model"], used["fallback_for"]) == (SPARE, MAIN) and "503" in used["fallback_why"]
    assert [t[:2] for t in used["tries"]] == [[MAIN, "503"], [SPARE, "ok"]]


def test_a_slow_main_model_is_raced_after_the_hedge(api, screen):
    api.replies[MAIN] = [(200, DONE, {}, 8)]
    started = time.monotonic()
    used = ask(screen)
    assert 0.2 <= time.monotonic() - started < 3 and api.seen == [MAIN, SPARE]
    assert used["model"] == SPARE and used["fallback_why"].startswith("slow")


def test_with_thinking_on_slow_is_not_a_reason(api, screen, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_EFFORT", "high")
    api.replies[MAIN] = [(200, DONE, {}, 0.6)]
    assert ask(screen)["model"] == MAIN and api.seen == [MAIN]


@pytest.mark.parametrize("reply, error", [((401, "bad key", {}, 0), RuntimeError), ((402, "", {}, 0), model_http.ModelUnavailable)])
def test_a_wrong_key_or_an_empty_account_is_not_hidden(api, screen, reply, error):
    api.replies[MAIN] = [reply]
    adapter = models.load("deepseek")
    with pytest.raises(error):
        adapter(screen, TaskState.new("t", "t"))
    assert api.seen == [MAIN]
    assert adapter.last_usage["tries"][0][:2] == [MAIN, str(reply[0])] and adapter.last_usage["model"] == ""


def test_an_unreadable_reply_is_not_hidden(api, screen):
    api.replies[MAIN] = [(200, "nope", {}, 0), (200, "nope", {}, 0)]
    with pytest.raises(ValueError):
        ask(screen)
    assert api.seen == [MAIN, MAIN]  # asked again once, as without a spare


def test_when_both_are_busy_both_are_asked_again(api, screen):
    api.replies.update({MAIN: [BUSY, BUSY], SPARE: [BUSY]})
    used = ask(screen)
    assert api.seen == [MAIN, SPARE, MAIN, SPARE] and api.waits == [1.5]
    assert (used["model"], used["fallback_for"]) == (SPARE, MAIN)


def test_when_both_stay_busy_the_main_model_is_waited_for(api, screen):
    api.replies.update({MAIN: [BUSY] * 3 + [(503, "busy", {"Retry-After": "7"}, 0)], SPARE: [BUSY] * 3})
    used = ask(screen)
    assert api.seen == [MAIN, SPARE] * 3 + [MAIN, MAIN] and api.waits == [1.5, 3, 7.0]
    assert used["model"] == MAIN and used["fallback_for"] is None


def test_a_silent_main_model_and_a_busy_spare(api, screen, monkeypatch):
    """Google held one request for 150 s; the spare was busy once and was not asked again."""
    monkeypatch.setattr(model_spare, "AGAIN_S", 0.1)
    api.replies.update({MAIN: [(200, DONE, {}, 5)], SPARE: [BUSY, BUSY]})
    started = time.monotonic()
    assert ask(screen)["model"] == SPARE and api.seen == [MAIN, SPARE, SPARE, SPARE]
    assert time.monotonic() - started < 3


def test_a_request_that_hangs_is_given_up_and_asked_afresh(api, screen, monkeypatch):
    monkeypatch.setattr(model_spare, "GIVE_UP", 0.5)
    api.replies.update({MAIN: [(200, DONE, {}, 5)], SPARE: [BUSY] * 9})
    started = time.monotonic()
    assert ask(screen)["model"] == MAIN and api.seen == [MAIN, SPARE, MAIN] and time.monotonic() - started < 3


def test_the_spare_is_capped_per_hour(api, screen, monkeypatch):
    monkeypatch.setenv("HARNESS_FALLBACK_PER_HOUR", "1")
    api.replies[MAIN] = [BUSY]
    assert ask(screen)["model"] == SPARE
    api.replies[MAIN] = [BUSY]
    assert ask(screen)["model"] == MAIN and api.seen == [MAIN, SPARE, MAIN, MAIN]


def test_without_the_setting_it_is_one_plain_call(api, screen, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_FALLBACK")
    api.replies[MAIN] = [(200, DONE, {}, 0.4)]
    used = ask(screen)
    assert api.seen == [MAIN] and used["model"] == MAIN and used["fallback_for"] is None


def test_gemini_asks_its_spare_by_name(api, screen, monkeypatch):
    monkeypatch.setenv("GEMINI_ENDPOINT", "openai")
    monkeypatch.setenv("GEMINI_FALLBACK", SPARE)
    api.replies[config.GEMINI_MODEL] = [BUSY]
    assert ask(screen, "gemini")["model"] == SPARE and api.seen == [config.GEMINI_MODEL, SPARE]


def test_retry_after_zero_ends(api, monkeypatch):
    monkeypatch.setenv("HARNESS_MODEL_WAIT", "2")
    api.replies[MAIN] = [(503, "busy", {"Retry-After": "0"}, 0)] * 10
    with pytest.raises(model_http.ModelUnavailable):
        model_chat.chat("deepseek", "json")
    assert api.waits == [0.5] * 4


def test_results_say_that_a_spare_may_have_answered(api, monkeypatch):
    monkeypatch.setattr(config, "MODEL", "deepseek")
    assert eval_real.model_label() == eval_runner.model_label() == f"{MAIN}+or-{SPARE}"
    events = [{"kind": "outcome", "usage": {"model": m}} for m in (MAIN, SPARE, SPARE, "")] + [{"kind": "task"}]
    assert eval_real.answered_by(events) == {MAIN: 1, SPARE: 2}
    monkeypatch.delenv("DEEPSEEK_FALLBACK")
    assert eval_real.model_label() == MAIN
