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

from agent_base import config
from agent_base.actions import Action
from agent_base.model_ollama import decide
from agent_base.state import TaskState


class TestOllama(unittest.TestCase):
    def test_posts_screenshot_and_bounded_context_to_local_api(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "screen.png"
            Image.new("RGB", (20, 20), "white").save(image_path)
            observation = SimpleNamespace(
                som_screenshot_path=str(image_path), elements=[], url="http://127.0.0.1/",
            )
            state = TaskState("Click About", "Click About", 0, [], [], None, "ollama", None)
            fake = mock.MagicMock()
            fake.__enter__.return_value = BytesIO(json.dumps({
                "message": {"content": '{"actions":[{"type":"done","params":{}}]}'},
            }).encode())
            with mock.patch.object(config, "OLLAMA_URL", "http://127.0.0.1:11434"):
                with mock.patch("agent_base.model_ollama.urllib.request.urlopen", return_value=fake) as opener:
                    actions = decide(observation, state)

        request = opener.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(body["model"], config.OLLAMA_MODEL)
        self.assertFalse(body["think"])
        self.assertEqual(body["options"]["num_ctx"], 4096)
        self.assertEqual(len(body["messages"][0]["images"]), 1)
        self.assertEqual(actions, [Action("done", {})])

    def test_ollama_label_is_model_tag(self):
        from agent_base.eval_reporting import model_label
        previous = config.MODEL
        config.MODEL = "ollama"
        try:
            self.assertEqual(model_label(), config.OLLAMA_MODEL)
        finally:
            config.MODEL = previous


if __name__ == "__main__":
    unittest.main()
