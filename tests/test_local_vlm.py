import json
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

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


if __name__ == "__main__":
    unittest.main()
