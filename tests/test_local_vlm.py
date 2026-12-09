"""MAI-UI parsing, coordinate conversion and the local VLM client. No browser, no server."""
import io
import json
import sys
import tempfile
import unittest
from io import BytesIO
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from PIL import Image

from agent_base import config, mai_ui
from agent_base.actions import Action
from agent_base.model_local_vlm import decide_with_usage, post
from agent_base.state import TaskState

def _tool_call(arguments):
    return f'<thinking>next</thinking><tool_call>{json.dumps({"name": "mobile_use", "arguments": arguments})}</tool_call>'


class TestMaiUi(unittest.TestCase):
    def setUp(self):
        self.elements = [
            {"id": 2, "tag": "button", "x": 450, "y": 450, "w": 100, "h": 100},
            {"id": 3, "tag": "input", "x": 470, "y": 470, "w": 60, "h": 40},
        ]

    def test_click_coordinates_snap_to_smallest_observed_element(self):
        _, actions = mai_ui.parse(
            _tool_call({"action": "click", "coordinate": [499, 499]}),
            1000, 1000, None, self.elements,
        )
        self.assertEqual(actions, [Action("click_element", {"id": 3, "grounded_by": "vlm_snap"})])

    def test_click_outside_controls_is_rejected(self):
        with self.assertRaises(mai_ui.ParseError):
            mai_ui.parse(
                _tool_call({"action": "click", "coordinate": [900, 900]}),
                1000, 1000, None, self.elements,
            )

    def test_type_uses_focused_field_and_newline_submits(self):
        _, actions = mai_ui.parse(
            _tool_call({"action": "type", "text": "Ada\n"}),
            1000, 1000, 3, self.elements,
        )
        self.assertEqual(actions[0].type, "type")
        self.assertEqual(actions[0].params, {"id": 3, "text": "Ada", "submit": True})

    def test_type_without_focus_is_rejected(self):
        with self.assertRaises(mai_ui.ParseError):
            mai_ui.to_actions({"action": "type", "text": "Ada"}, 1000, 1000, None, self.elements)

    def test_unsupported_output_is_rejected(self):
        with self.assertRaises(mai_ui.ParseError):
            mai_ui.parse("I should click the button", 1000, 1000, None, self.elements)


class TestLocalVlm(unittest.TestCase):
    def test_registered_as_local_model(self):
        config.MODEL = "local"
        try:
            from agent_base.main import load_decide
            self.assertEqual(load_decide().__module__, "agent_base.model_local_vlm")
        finally:
            config.MODEL = "stub"

    def test_core_suite_matches_github_split(self):
        from agent_base.eval_reporting import model_label
        from agent_base.eval_runner import load_tasks
        self.assertEqual(len(load_tasks("core")), 20)
        self.assertEqual(len(load_tasks("traps")), 8)
        self.assertEqual(len(load_tasks("all")), 28)
        config.MODEL = "local"
        try:
            self.assertEqual(model_label(), "MAI-UI-2B")
        finally:
            config.MODEL = "stub"

    def test_post_uses_openai_chat_endpoint(self):
        class FakeOpener:
            request = None

            def open(self, request, timeout):
                self.request = request
                self.timeout = timeout
                self.body = json.loads(request.data)
                return BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')

        fake = FakeOpener()
        with mock.patch("agent_base.model_local_vlm._DIRECT", fake):
            payload = post([])
        self.assertIn("/v1/chat/completions", fake.request.full_url)
        self.assertEqual(payload["choices"][0]["message"]["content"], "ok")
        self.assertEqual(fake.timeout, config.VLM_TIMEOUT)
        self.assertEqual(fake.body["max_tokens"], 256)

    def test_decide_parses_response_and_reports_usage(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "screen.png"
            Image.new("RGB", (1000, 1000), "white").save(path)
            observation = SimpleNamespace(
                raw_screenshot_path=str(path), som_screenshot_path=str(path),
                elements=self.elements(), url="http://127.0.0.1/",
            )
            state = TaskState("Click Save", "Click Save", 0, [], [], None, "local", None)
            payload = {
                "choices": [{"message": {"content": _tool_call({"action": "click", "coordinate": [499, 499]})}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 4},
            }
            with mock.patch("agent_base.model_local_vlm.post", return_value=payload):
                actions, usage = decide_with_usage(observation, state)
        self.assertEqual(actions[0].params["id"], 3)
        self.assertEqual(usage["input_tokens"], 11)
        self.assertEqual(usage["output_tokens"], 4)

    def test_bad_output_falls_back_to_wait_then_ask_user(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "screen.png"
            Image.new("RGB", (1000, 1000), "white").save(path)
            observation = SimpleNamespace(
                raw_screenshot_path=str(path), som_screenshot_path=str(path), elements=self.elements(),
            )
            state = TaskState("Click Save", "Click Save", 0, [], [], None, "local", None)
            with mock.patch("agent_base.model_local_vlm.post", return_value={
                "choices": [{"message": {"content": "unusable"}}],
            }):
                first, _ = decide_with_usage(observation, state)
            self.assertEqual(first[0].type, "wait")
            state.step = 1
            state.completed.append({"type": "wait", "params": {"fallback": True}})
            with mock.patch("agent_base.model_local_vlm.post", return_value={
                "choices": [{"message": {"content": "still unusable"}}],
            }):
                second, _ = decide_with_usage(observation, state)
        self.assertEqual(second[0].type, "ask_user")

    @staticmethod
    def elements():
        return [
            {"id": 2, "tag": "button", "x": 450, "y": 450, "w": 100, "h": 100},
            {"id": 3, "tag": "input", "x": 470, "y": 470, "w": 60, "h": 40},
        ]
import mai_ui as flat_mai_ui
import model_local_vlm as flat_vlm
import models
from grounding import ground_all

W, H = 1100, 800
ELEMENTS = [{"id": 1, "tag": "a", "text": "About", "x": 500, "y": 380, "w": 100, "h": 40},
            {"id": 2, "tag": "input", "text": "Search", "x": 20, "y": 20, "w": 200, "h": 30}]


def reply(args, thinking="Click About."):
    call = json.dumps({"name": "mobile_use", "arguments": args})
    return f"<thinking>\n{thinking}\n</thinking>\n<tool_call>\n{call}\n</tool_call>"


def payload(text, prompt_tokens=900, completion_tokens=40):
    return {"choices": [{"message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}}


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def serve(*bodies):
    """Patch urlopen to answer with each body in turn (an Exception is raised instead)."""
    calls = []

    def fake(request):
        calls.append(json.loads(request.data.decode()))
        body = bodies[len(calls) - 1]
        if isinstance(body, Exception):
            raise body
        return _Response(json.dumps(body).encode())
    return mock.patch.object(flat_vlm, "_open", side_effect=fake), calls


class TestParse(unittest.TestCase):
    def test_click_scales_from_999_grid(self):
        _, actions = flat_mai_ui.parse(reply({"action": "click", "coordinate": [499, 499]}), W, H)
        self.assertEqual(actions, [{"type": "click_xy", "x": 549.4, "y": 399.6}])

    def test_edges_and_box_centre(self):
        self.assertEqual(flat_mai_ui.to_page([0, 0], W, H), (0.0, 0.0))
        self.assertEqual(flat_mai_ui.to_page([999, 999], W, H), (W - 1, H - 1))
        self.assertEqual(flat_mai_ui.to_page([1000, 1000], W, H), (W - 1, H - 1))
        self.assertEqual(flat_mai_ui.to_page([0, 0, 999, 999], W, H), (550.0, 400.0))

    def test_think_tag_variant_and_missing_thinking(self):
        thinking, call = flat_mai_ui.split('plan</think>\n<tool_call>{"name":"mobile_use","arguments":{"action":"wait"}}</tool_call>')
        self.assertEqual((thinking, call["arguments"]["action"]), ("plan", "wait"))
        _, actions = flat_mai_ui.parse('<tool_call>{"name":"mobile_use","arguments":{"action":"wait"}}</tool_call>', W, H)
        self.assertEqual(actions[0]["type"], "wait")

    def test_other_actions_map(self):
        cases = {
            json.dumps({"action": "swipe", "direction": "up"}): {"type": "scroll", "direction": "down"},
            json.dumps({"action": "system_button", "button": "enter"}): {"type": "key", "key": "Enter"},
            json.dumps({"action": "terminate", "status": "success"}): {"type": "done", "status": "success"},
            json.dumps({"action": "answer", "text": "42"}): {"type": "done", "answer": "42"},
            json.dumps({"action": "ask_user", "text": "Which size?"}): {"type": "ask_user", "question": "Which size?"},
        }
        for args, want in cases.items():
            self.assertEqual(flat_mai_ui.parse(reply(json.loads(args)), W, H)[1], [want], args)
        typed = flat_mai_ui.parse(reply({"action": "type", "text": "shoes\n"}), W, H, focus_id=2)[1]
        self.assertEqual(typed, [{"type": "type", "id": 2, "text": "shoes", "submit": True}])

    def test_malformed_raises(self):
        bad = ["no tags at all", "<tool_call>{not json}</tool_call>", reply({"action": "click"}),
               reply({"action": "click", "coordinate": [1500, 20]}), reply({"action": "click", "coordinate": ["a", 3]}),
               reply({"action": "long_press", "coordinate": [1, 1]}), reply({"action": "swipe", "direction": "left"}),
               reply({"action": "type", "text": "x"}), '<tool_call>["click"]</tool_call>']
        for text in bad:
            with self.assertRaises(flat_mai_ui.ParseError, msg=text):
                flat_mai_ui.parse(text, W, H)


class TestClient(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.shot = Path(self.tmp.name) / "raw.png"
        Image.new("RGB", (W, H), "white").save(self.shot)
        self.obs = SimpleNamespace(raw_screenshot_path=str(self.shot), som_screenshot_path=str(self.shot),
                                   elements=ELEMENTS)
        flat_vlm._replies.clear()

    def tearDown(self):
        self.tmp.cleanup()

    def state(self, step=0, completed=None, last_failure=None):
        return SimpleNamespace(task="Click About", step=step, completed=completed or [], last_failure=last_failure)

    def test_click_is_converted_logged_and_snapped(self):
        patcher, calls = serve(payload(reply({"action": "click", "coordinate": [500, 500]})))
        with patcher:
            actions, usage = flat_vlm.decide_with_usage(self.obs, self.state())
        self.assertEqual((actions[0].type, actions[0].params), ("click_xy", {"x": 550.6, "y": 400.4}))
        self.assertEqual((usage["input_tokens"], usage["output_tokens"]), (900, 40))
        grounded = ground_all(actions, ELEMENTS)[0]
        self.assertEqual((grounded.type, grounded.params["id"], grounded.params["grounded_by"]),
                         ("click_element", 1, "vlm_snap"))
        sent = calls[0]
        self.assertEqual([m["role"] for m in sent["messages"]], ["system", "user", "user"])
        self.assertTrue(sent["messages"][2]["content"][0]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual(sent["temperature"], 0.0)

    def test_history_is_replayed_and_reset(self):
        first = reply({"action": "click", "coordinate": [500, 500]})
        patcher, calls = serve(payload(first), payload(reply({"action": "wait"})))
        with patcher:
            flat_vlm.decide(self.obs, self.state(step=0))
            flat_vlm.decide(self.obs, self.state(step=1))
        self.assertEqual([m["role"] for m in calls[1]["messages"]], ["system", "user", "assistant", "user"])
        self.assertEqual(calls[1]["messages"][2]["content"][0]["text"], first)
        patcher, calls = serve(payload(first))
        with patcher:
            flat_vlm.decide(self.obs, self.state(step=0))
        self.assertEqual(len(calls[0]["messages"]), 3)

    def test_malformed_output_is_wait_then_ask_never_click(self):
        patcher, _ = serve(payload("I think I should click the blue button"), payload("<tool_call>oops</tool_call>"))
        with patcher:
            first, usage = flat_vlm.decide_with_usage(self.obs, self.state())
            done = [{"type": "wait", "params": dict(first[0].params), "success": True}]
            second = flat_vlm.decide(self.obs, self.state(step=1, completed=done))
        self.assertEqual((first[0].type, first[0].params["fallback"]), ("wait", True))
        self.assertIn("no <tool_call>", usage["fallback"])
        self.assertEqual(second[0].type, "ask_user")

    def test_type_uses_last_clicked_field_even_if_click_failed(self):
        failure = {"action": {"type": "click_element", "params": {"id": 2}}, "reason": "no_dom_change"}
        patcher, _ = serve(payload(reply({"action": "type", "text": "shoes"})))
        with patcher:
            actions = flat_vlm.decide(self.obs, self.state(step=1, last_failure=failure))
        self.assertEqual((actions[0].type, actions[0].params["id"], actions[0].params["text"]), ("type", 2, "shoes"))

    def test_timeout_retries_once_then_raises(self):
        ok = payload(reply({"action": "wait"}))
        patcher, calls = serve(TimeoutError("timed out"), ok)
        with patcher, mock.patch("model_local_vlm.time.sleep"):
            self.assertEqual(flat_vlm.decide(self.obs, self.state())[0].type, "wait")
        self.assertEqual(len(calls), 2)
        down = urllib.error.URLError("connection refused")
        patcher, calls = serve(down, down)
        with patcher, mock.patch("model_local_vlm.time.sleep"), self.assertRaises(RuntimeError):
            flat_vlm.decide(self.obs, self.state())
        self.assertEqual(len(calls), 2)

    def test_loopback_bypasses_proxy(self):
        request = SimpleNamespace(full_url="http://127.0.0.1:8080/v1/chat/completions")
        with mock.patch.object(flat_vlm._DIRECT, "open", return_value="direct") as direct, \
                mock.patch("model_local_vlm.urllib.request.urlopen") as proxied:
            self.assertEqual(flat_vlm._open(request), "direct")
        direct.assert_called_once()
        proxied.assert_not_called()

    def test_registered_in_models(self):
        self.assertEqual(models.load("local").name, "local")
        self.assertIs(models.PROVIDERS["mai-ui"], models.PROVIDERS["local"])
        patcher, _ = serve(payload(reply({"action": "wait"}), 10, 2))
        with patcher:
            adapter = models.load("local")
            adapter(self.obs, self.state())
        self.assertEqual((adapter.last_usage["input_tokens"], adapter.last_usage["model"]), (10, "MAI-UI-2B"))
if __name__ == "__main__":
    unittest.main()
