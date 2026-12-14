"""The architecture's pure parts, no browser: reducer, events, episode states, safety,
context builder, verifier step checks and task progress."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import context_builder
import episode as episodes
import lessons
import progress
import safety
from actions import Action, ActionResult
from events import Event, EventLog, read
from logger import remember
from perception import Observation
from reducer import reduce
from settings import Settings
from state import TaskState
from verifier import check_step

PAY = {"id": 2, "tag": "button", "text": "Pay now", "x": 10, "y": 60, "w": 80, "h": 20}
HELP = {"id": 1, "tag": "button", "text": "Help", "x": 10, "y": 10, "w": 80, "h": 20}


def snap(elements, url="http://127.0.0.1/shop.html"):
    return Observation("", "", elements, url, "", "h")


class TestReducer(unittest.TestCase):
    def test_pure_and_rebuildable(self):
        start = TaskState.new("Click Help", "stub")
        events = [
            Event("status", {"status": "running"}),
            Event("intent", {"actions": [{"type": "click_element", "params": {"id": 1}}]}),
            Event("outcome", {"results": [{"success": True, "reason": ""}], "error": None}),
            Event("intent", {"actions": [{"type": "click_element", "params": {"id": 9}}]}),
            Event("outcome", {"results": [{"success": False, "reason": "no_element_found"}], "error": None}),
        ]
        before = json.dumps(start.__dict__, default=str)
        live = start
        for event in events:
            live = reduce(live, event)
        self.assertEqual(json.dumps(start.__dict__, default=str), before)  # input never mutated
        self.assertEqual((live.step, len(live.completed), len(live.failures)), (2, 1, 1))
        self.assertEqual(live.last_failure["reason"], "no_element_found")
        self.assertEqual(episodes.rebuild(start, events), live)

    def test_held_turn_and_answer(self):
        state = reduce(TaskState.new("t"), Event("status", {"status": "running"}))
        state = reduce(state, Event("intent", {"actions": [{"type": "ask_user", "params": {"question": "Code?"}}]}))
        state = reduce(state, Event("outcome", {"results": [], "error": "waiting_user"}))
        self.assertEqual(state.pending_approval[0]["type"], "ask_user")
        state = reduce(state, Event("status", {"status": "waiting_for_human"}))
        state = reduce(state, Event("user_answer", {"answer": "4419"}))
        self.assertIsNone(state.pending_approval)
        self.assertEqual(state.completed[-1]["params"]["answer"], "4419")

    def test_guard_stop_is_not_a_step(self):
        state = reduce(TaskState.new("t"), Event("outcome", {"results": [], "error": "repeated_failure"}))
        self.assertEqual(state.step, 0)


class TestEpisodeAndEvents(unittest.TestCase):
    def test_transitions_and_scrubbed_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = EventLog(Path(tmp) / "e.jsonl")
            caller = TaskState.new("t")
            ep = episodes.start(caller, Settings(), log)
            with self.assertRaises(episodes.IllegalTransition):
                ep.move(episodes.COMPLETED)
            ep.move(episodes.RUNNING)
            remember("hunter22secret")
            ep.emit("user_answer", answer="hunter22secret")
            self.assertEqual(caller.status, "running")  # the caller's object mirrors the episode
            self.assertEqual(log.events[-1].data["answer"], "hunter22secret")  # raw in memory
            self.assertNotIn("hunter22secret", log.path.read_text(encoding="utf-8"))  # scrubbed on disk
            self.assertEqual([e.kind for e in read(log.path)], ["status", "user_answer"])
            ep.move(episodes.STOPPED, "budget_exhausted")
            with self.assertRaises(episodes.IllegalTransition):
                ep.move(episodes.RUNNING)

    def test_settings_read_once(self):
        with patch.dict(os.environ, {"HARNESS_RECOVERY": "1", "HARNESS_MAX_STEPS": "3"}):
            settings = Settings.from_env(5)
        self.assertTrue(settings.recovery)
        self.assertEqual(settings.budget(), 3)


class TestSafetyReadsTheSnapshot(unittest.TestCase):
    def test_unknown_target_fails_closed(self):
        verdict = safety.check([Action("click_element", {"id": 2})], snap([HELP]), None)
        self.assertEqual(verdict.decision, "deny")
        self.assertEqual(safety.check([Action("click_element", {"id": 1})], snap([HELP]), None).decision, "allow")

    def test_a_view_that_hides_pay_does_not_hide_it_from_safety(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lessons.json"
            data = {}
            lessons.add_avoid(data, "Click Help", "http://127.0.0.1/shop.html", {"text": "pay now", "nth": 0}, "dead_end")
            lessons.save(data, path)
            page = snap([HELP, PAY])
            with patch.dict(os.environ, {"HARNESS_LESSONS_PATH": str(path)}):
                view = context_builder.build(page, TaskState.new("Click Help"), Settings(lessons=True))
            self.assertEqual([el["id"] for el in view.elements], [1])
            self.assertEqual(len(page.elements), 2)  # the snapshot is untouched
            self.assertIn("avoid", view.hints["lessons"][0])
            self.assertEqual(safety.check([Action("click_element", {"id": 2})], page, None).decision, "deny")

    def test_goto_outside_allowlist_and_later_approval(self):
        page = snap([HELP, PAY])
        self.assertEqual(safety.check([Action("goto", {"url": "https://evil.test/x"})], page, lambda a: True).decision, "deny")
        self.assertEqual(safety.check([Action("click_element", {"id": 2})], page, lambda a, o: None).decision, "ask")
        self.assertEqual(safety.check([Action("click_element", {"id": 2})], page, lambda a, o: True).decision, "allow")


class TestContextBudget(unittest.TestCase):
    def test_viewport_and_task_words_first_page_order_kept(self):
        far = [{"id": i, "text": f"Item {i}", "x": 10, "y": 2000 + i} for i in range(3, 8)]
        near = [{"id": 1, "text": "Menu", "x": 5, "y": 5}, {"id": 2, "text": "Finish", "x": 5, "y": 3000}]
        view = context_builder.build(snap(near + far), TaskState.new("Click Finish"), Settings(element_budget=2))
        self.assertEqual([el["id"] for el in view.elements], [1, 2])
        self.assertEqual(view.dropped, 5)


class FakePage:
    url = "http://127.0.0.1/cart.html"

    def get_by_text(self, text, exact=False):
        seen = text == "Saved"
        return type("L", (), {"count": lambda s: int(seen), "first": type("F", (), {"is_visible": lambda s: seen})()})()


class TestVerifierAndProgress(unittest.TestCase):
    def test_expected_postconditions(self):
        ok = ActionResult(True, "")
        act = Action("click_element", {"id": 1, "expect": {"url_contains": "/cart", "text_visible": "Saved"}})
        self.assertTrue(check_step(FakePage(), act, ok).success)
        bad = Action("click_element", {"id": 1, "expect": {"text_absent": "Saved"}})
        self.assertEqual(check_step(FakePage(), bad, ok).reason, "expect:text_absent")

    def test_progress_picks_one_next_step(self):
        state, settings = TaskState.new("t"), Settings(max_steps=3)
        done, click = [Action("done", {})], [Action("click_element", {"id": 1})]
        self.assertEqual(progress.decide(state, done, [ActionResult(True)], None, settings).kind, "complete")
        self.assertEqual(progress.decide(state, click, [ActionResult(False, "x")], None, settings).kind, "replan")
        self.assertEqual(progress.decide(state, [], [], "model:boom", settings).kind, "stop")
        self.assertEqual(progress.decide(state, [], [], "waiting_user", settings).kind, "wait")
        state.step = 3
        self.assertEqual(progress.decide(state, click, [ActionResult(True)], None, settings).reason, "budget_exhausted")
        fresh = TaskState.new("t")
        self.assertEqual(progress.decide(fresh, done, [ActionResult(True)], None, Settings(replan=True)).kind, "replan")


if __name__ == "__main__":
    unittest.main()
