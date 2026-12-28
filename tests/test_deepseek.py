"""The DeepSeek adapter against a fake API that refuses what the real one refuses, then a whole Shop task through it
in Chromium. No key, no network."""
import base64
import json
import re
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
from test_attachments import png

import attachments
import config
import doctor
import model_deepseek
import model_http
import models
import plan_model
import policy_prompt
import worklist
from office import text_model
from state import TaskState

DONE = json.dumps({"actions": [{"type": "done", "params": {"answer": "ok"}}]})


@pytest.fixture
def api(monkeypatch):
    """replies: (status, content) in order, or a function of the request body; then DONE. seen: the request bodies."""
    replies, seen = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            status, content = replies.pop(0) if replies and not callable(replies[0]) else (200, replies[0](body) if replies else DONE)
            texts, images = [], []
            for message in body["messages"]:
                parts = message["content"] if isinstance(message["content"], list) else [{"type": "text", "text": message["content"]}]
                texts += [p["text"] for p in parts if p["type"] == "text"]
                images += [message["role"] for p in parts if p["type"] == "image_url"]
            if self.headers.get("Authorization") != "Bearer sk-test":
                status = 401
            elif set(images) - {"user"} or (body.get("response_format") and "json" not in " ".join(texts).lower()):
                status = 400
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}], "usage": {
                "prompt_tokens": 3000, "completion_tokens": 20, "prompt_cache_hit_tokens": 700}}).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(model_deepseek, "URL", f"http://127.0.0.1:{server.server_address[1]}/chat/completions")
    monkeypatch.setattr(model_http, "sleep", lambda seconds: None)
    monkeypatch.setattr(config, "MODEL", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.delenv("DEEPSEEK_EFFORT", raising=False)
    monkeypatch.delenv("HARNESS_PLANNER_MODEL", raising=False)
    yield replies, seen
    server.shutdown()


@pytest.fixture
def screen(tmp_path):
    path = tmp_path / "som.png"
    path.write_bytes(png())
    return SimpleNamespace(som_screenshot_path=str(path), url="http://shop/", elements=[
        {"id": 7, "tag": "input", "text": "Price", "value": "9.35", "saved": "8.50"}], text="Darjeeling", state={}, hints={})


def test_it_sends_the_shared_rules_first_then_the_pictures_and_this_turn(api, screen, tmp_path):
    _, seen = api
    item = attachments.store(tmp_path / "files", "receipt.png", png((1, 2, 3)))
    given = attachments.for_model([tmp_path / "files" / item["name"]])
    adapter = models.load("deepseek")
    assert adapter(screen, replace(TaskState.new("Check it", "t"), attachments=given))[0].type == "done"
    system, user = seen[0]["messages"]
    assert system == {"role": "system", "content": policy_prompt.RULES}  # the same bytes every turn: cached
    assert [part["type"] for part in user["content"]] == ["image_url", "image_url", "text"]
    urls = [part["image_url"]["url"] for part in user["content"][:2]]
    assert base64.b64decode(urls[0].split(",")[1]) == png() and urls[1].startswith("data:image/jpeg;base64,")
    assert '"value": "9.35", "saved": "8.50"' in user["content"][2]["text"]
    assert seen[0]["model"] == "deepseek-flash" and seen[0]["reasoning_effort"] == "none" and seen[0]["max_tokens"] == 400
    used = adapter.last_usage
    assert (used["input_tokens"], used["output_tokens"], used["cached_tokens"], used["model"]) == (3000, 20, 700, "deepseek-flash")


def test_thinking_gets_room_and_a_wrong_effort_is_named(api, monkeypatch):
    _, seen = api
    monkeypatch.setenv("DEEPSEEK_EFFORT", "high")
    model_deepseek.chat("json", max_tokens=400)
    assert seen[0]["reasoning_effort"] == "high" and seen[0]["max_tokens"] == 400 + model_deepseek.THINKING_TOKENS
    monkeypatch.setenv("DEEPSEEK_EFFORT", "medium")
    with pytest.raises(RuntimeError, match="none, low, high, max"):
        model_deepseek.chat("json")


def test_a_blank_reply_is_asked_again_once(api, screen):
    replies, seen = api
    replies += [(200, "   "), (200, DONE)]
    actions, usage = model_deepseek.decide_with_usage(screen, TaskState.new("t", "t"))
    assert actions[0].type == "done" and usage["input_tokens"] == 6000 and usage["fallback"].startswith("asked again")
    replies += [(200, ""), (200, '{"actions": [')]
    with pytest.raises(ValueError):
        model_deepseek.decide_with_usage(screen, TaskState.new("t", "t"))
    assert len(seen) == 4  # never a third try


def test_an_empty_account_stops_the_run_and_is_not_the_agent_failing(api, screen, monkeypatch):
    replies, seen = api
    replies.append((402, ""))
    with pytest.raises(model_http.ModelUnavailable, match="no balance left"):
        model_deepseek.decide(screen, TaskState.new("t", "t"))
    assert len(seen) == 1
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-wrong")
    with pytest.raises(RuntimeError, match="deepseek 401"):
        model_deepseek.decide(screen, TaskState.new("t", "t"))
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY is not set"):
        model_deepseek.decide(screen, TaskState.new("t", "t"))


def test_the_rest_of_the_harness_knows_it(api, monkeypatch, capsys):
    replies, _ = api
    assert worklist.enabled("Archive every newsletter email in the inbox.") and config.model_name() == "deepseek-flash"
    assert plan_model.transport() is plan_model._deepseek
    monkeypatch.setenv("HARNESS_TEXT_MODEL", "deepseek")
    replies += [(200, ""), (200, '{"done": "json"}')]
    assert text_model.configured()("Reply in JSON.", "hello") == '{"done": "json"}'
    monkeypatch.setattr(doctor, "RESULTS", [])
    doctor.model()
    doctor.ping()
    out = str(doctor.RESULTS) + capsys.readouterr().out
    assert "Model: DeepSeek (deepseek-flash)" in out and "Model answered" in out and "sk-test" not in out


def test_a_whole_shop_task_runs_through_the_adapter(api, monkeypatch, tmp_path):
    pytest.importorskip("playwright")
    import eval_real
    replies, seen = api

    def play(body):  # reads the elements the harness sent and picks like a model: open orders, open #1007, ship it
        text = body["messages"][1]["content"][-1]["text"]
        elements = json.loads(re.search(r"Elements: (\[.*?\])\. Page text", text, re.S).group(1))
        for label in ("Mark as shipped", "#1007", "Next page", "Orders"):
            hit = next((el for el in elements if el["text"].strip() == label), None)
            if hit:
                kind = "approval_needed" if hit["requires_approval"] else "click_element"
                return json.dumps({"actions": [{"type": kind, "params": {"id": hit["id"]}}]})
        return DONE
    replies.append(play)
    for name in ("LOG_DIR", "RUN_DIR", "RESULTS_DIR", "SESSION_DIR"):
        monkeypatch.setattr(config, name, tmp_path / name)
    monkeypatch.setattr(config, "LOG_PATH", tmp_path / "turns.jsonl")
    monkeypatch.setenv("HARNESS_MAX_STEPS", "30")
    stats = eval_real.run_eval(1, "all", None, "shop_ship_1007")
    row = stats["rows"][0]
    assert stats["model"] == "deepseek-flash" and row["success"], row
    assert row["tokens"] == {"input": 3000 * len(seen), "cached": 700 * len(seen), "output": 20 * len(seen)}
