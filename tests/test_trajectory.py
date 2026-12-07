"""Trajectory log lines and the static HTML replay. No browser."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import replay_html
from actions import ActionResult
from logger import log_episode, log_turn_end, log_turn_start
from PIL import Image


class TestTrajectory(unittest.TestCase):
    def test_log_and_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            shot = Path(tmp) / "som.png"
            Image.new("RGB", (40, 30), (255, 255, 255)).save(shot)
            old = config.LOG_PATH
            config.LOG_PATH = Path(tmp) / "ep.jsonl"
            try:
                state = type("S", (), {"step": 0, "task": "Click <About>", "subgoal": "x", "model_name": "stub"})()
                obs = type("O", (), {"raw_screenshot_path": str(shot), "som_screenshot_path": str(shot),
                                     "url": "http://127.0.0.1/home.html"})()
                from actions import Action
                log_episode("episode_start", {"task": "t", "goal": "Click <About>", "model": "stub"})
                log_turn_start("abc", state, obs, [Action("click_xy", {"x": 5, "y": 6, "grounded_by": "vlm_xy"})])
                log_turn_end("abc", 0, [ActionResult(False, "no_dom_change")], 12, 1, None,
                             {"latency_ms": 3, "input_tokens": 100, "output_tokens": 7})
                log_episode("episode_end", {"success": False, "reward": -0.01})
                rows = [json.loads(line) for line in config.LOG_PATH.read_text().splitlines()]
                self.assertEqual([r["kind"] for r in rows], ["episode_start", "intent", "outcome", "episode_end"])
                self.assertEqual(rows[0]["schema"], 1)
                self.assertEqual(rows[2]["usage"]["input_tokens"], 100)
                page = replay_html.render(config.LOG_PATH)
            finally:
                config.LOG_PATH = old
        self.assertIn("data:image/png;base64,", page)
        self.assertIn("Click &lt;About&gt;", page)
        self.assertIn("no_dom_change", page)
        self.assertIn("vlm_xy", page)
        self.assertIn("class=dot", page)


if __name__ == "__main__":
    unittest.main()
