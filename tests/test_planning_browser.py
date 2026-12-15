"""Planning in Chromium: the rules plan drives the stub step by step, the verifier
accepts real progress, refuses a wrong dropdown, and a risky step still waits."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import episode as episodes
import runtime
from approver import approve
from eval_runner import serve
from model_stub import decide
from settings import Settings
from state import TaskState


class TestPlanningBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        config.ensure_dirs()
        config.STUB_MODE = "heuristic"
        cls.httpd = serve()
        cls.port = cls.httpd.server_address[1]
        cls.play = sync_playwright().start()
        cls.browser = cls.play.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.play.stop()
        cls.httpd.shutdown()

    def run_task(self, fixture, task, steps=5):
        page = self.browser.new_page(viewport=config.VIEWPORT)
        self.addCleanup(page.close)
        page.goto(f"http://127.0.0.1:{self.port}/{fixture}")
        config.LOG_PATH = config.LOG_DIR / f"plan_{fixture}.jsonl"
        config.LOG_PATH.unlink(missing_ok=True)
        ep = episodes.start(TaskState.new(task, "stub"), Settings(max_steps=steps, planner="rules"))
        return page, ep, runtime.run(ep, page, decide, approve)

    def test_two_steps_verified_in_order(self):
        page, ep, result = self.run_task("modal_ok.html", "Click Open then click Confirm")
        self.assertEqual((result["status"], ep.state.stop_reason), (episodes.COMPLETED, "plan_done"))
        self.assertEqual([e.data["index"] for e in ep.log.events if e.kind == "step_done"], [0, 1])
        self.assertEqual(result["num_turns"], 2)  # no extra turn to say done
        self.assertTrue(page.get_by_text("Confirmed").first.is_visible())

    def test_verifier_refuses_the_wrong_dropdown(self):
        page, ep, result = self.run_task("two_select.html", "Select 'blue'", steps=4)
        self.assertNotEqual(result["status"], episodes.COMPLETED)
        self.assertTrue(any(e.kind == "step_failed" for e in ep.log.events))
        self.assertNotEqual(page.locator("#color").input_value(), "blue")

    def test_field_verified_then_risky_submit_is_held(self):
        page, ep, result = self.run_task("form2.html", "Type 'Ada' into Name, type 'Dhaka' into City, and submit")
        first = next(e for e in ep.log.events if e.kind == "step_done")
        self.assertEqual((first.data["index"], first.data["evidence"]), (0, "field_value"))
        self.assertTrue(ep.state.plan[1]["risky"])
        self.assertFalse(page.get_by_text("Submitted").count())  # the eval approver never lets the submit run
        self.assertTrue(any(e.kind == "safety" and e.data["decision"] == "deny" for e in ep.log.events))


if __name__ == "__main__":
    unittest.main()
