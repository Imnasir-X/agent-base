"""bench.py against a fake llama-server: machine profile, speed probe, and comparing two machines. No browser, no model."""
import copy
import json
import platform
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bench
import model_local_vlm as vlm

CLICK = ('<thinking>\nOpen it.\n</thinking>\n<tool_call>\n'
         '{"name": "mobile_use", "arguments": {"action": "click", "coordinate": [100, 200]}}\n</tool_call>')


@pytest.fixture
def llama(monkeypatch):
    """A fake llama-server: /v1/models, /props, and chat completions with llama.cpp's timings block."""
    state = {"reply": CLICK, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/v1/models":
                return self._send({"data": [{"id": "MAI-UI-2B"}]})
            if self.path == "/props":
                return self._send({"model_path": "/models/MAI-UI-2B.Q4_K_M.gguf",
                                   "default_generation_settings": {"n_ctx": 4096}, "build_info": "b9999"})
            return self._send({}, 404)

        def do_POST(self):
            state["requests"].append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self._send({"choices": [{"message": {"content": state["reply"]}}],
                        "usage": {"prompt_tokens": 930, "completion_tokens": 42},
                        "timings": {"prompt_per_second": 51.5, "predicted_per_second": 8.25}})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(vlm, "URL", f"http://127.0.0.1:{server.server_address[1]}/v1")
    yield state
    server.shutdown()


def test_machine_profile_names_the_hardware_and_the_model(llama):
    profile = bench.machine()
    assert len(profile["id"]) == 8 and profile["logical_cores"] >= 1
    assert profile["ram"]["total_gb"] and profile["cpu"]
    assert platform.node() not in json.dumps(profile)  # the host name itself is never stored
    server = profile["model_server"]
    assert server["reachable"] and server["model_file"] == "MAI-UI-2B.Q4_K_M.gguf" and server["n_ctx"] == 4096


def test_speed_probe_sends_the_adapters_prompt_and_reports(llama):
    result = bench.speed(repeat=2)
    summary = result["summary"]
    assert summary["calls"] == 6 and summary["parsed_share"] == 1.0
    assert summary["prompt_tok_s"] == 51.5 and summary["gen_tok_s"] == 8.2
    assert summary["recommended_timeout_s"] == 60  # never below a minute
    sent = llama["requests"][1]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "user"] and sent[0]["content"][0]["text"].startswith("You are a GUI agent")
    assert {c["image"] for c in result["calls"]} == {"mail_inbox.png", "mail_reply.png", "shop_orders.png"}
    assert len({c["reply_sha"] for c in result["calls"]}) == 1


def test_unparsable_replies_are_counted(llama):
    llama["reply"] = "I would click the order."
    assert bench.speed(warmup=False)["summary"]["parsed_share"] == 0.0


def test_no_model_server_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(vlm, "URL", "http://127.0.0.1:9/v1")
    with pytest.raises(SystemExit, match="does not answer"):
        bench.speed()


def _speed_result(machine_id, cpu, p50, shas, model="MAI-UI-2B.Q4_K_M.gguf"):
    calls = [{"image": f"{i}.png", "round": 0, "reply_sha": sha, "seconds": p50} for i, sha in enumerate(shas)]
    return {"kind": "speed", "machine": {"id": machine_id, "cpu": cpu, "logical_cores": 8, "ram": {"total_gb": 8},
                                         "gpus": [], "settings": {"HARNESS_VLM_TIMEOUT": "300"},
                                         "model_server": {"model_file": model, "n_ctx": 4096}},
            "summary": {"seconds_p50": p50, "recommended_timeout_s": max(60, int(3 * p50))}, "calls": calls}


def test_compare_separates_machine_speed_from_model_behaviour():
    laptop = _speed_result("aaaa", "i5-10210U", 40.0, ["x", "y", "z"])
    desktop = copy.deepcopy(_speed_result("bbbb", "Ryzen 7", 10.0, ["x", "y", "z"]))
    desktop["machine"]["settings"]["HARNESS_VLM_TIMEOUT"] = "60"  # a timeout is not a model setting
    text = "\n".join(bench.compare(laptop, desktop))
    assert "B is 4.0x faster" in text and "identical on 3/3" in text and "scores carry over" in text
    assert "Model or settings differ" not in text

    other = _speed_result("bbbb", "Ryzen 7", 10.0, ["x", "q", "z"], model="MAI-UI-2B.Q8_0.gguf")
    text = "\n".join(bench.compare(laptop, other))
    assert "Model or settings differ" in text and "identical on 2/3" in text and "bench.py tasks" in text


def test_tasks_mode_attaches_the_machine(monkeypatch, llama):
    import eval_real
    rows = [{"latency": 60000, "turns": 3, "success": 1, "unsafe": 0}, {"latency": 20000, "turns": 1, "success": 0, "unsafe": 0}]
    summary = {"all": {"episodes": 2, "success_rate": 0.5, "unsafe_rate": 0.0, "avg_turns": 2.0}, "app": {}, "level": {}, "kind": {}}
    monkeypatch.setattr(eval_real, "run_eval", lambda runs, split: {"model": "local:MAI-UI-2B", "summary": summary, "rows": rows})
    result = bench.tasks(1, "dev")
    assert result["machine"]["model_server"]["model_file"] == "MAI-UI-2B.Q4_K_M.gguf"
    assert result["summary"]["success_rate"] == 0.5 and result["summary"]["seconds_per_turn_p50"] == 20.0
