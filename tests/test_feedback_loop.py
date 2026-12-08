"""Feedback loop units: dead-end check, lesson signatures, failure classes, proposals."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import failure_analysis
import improve
import lessons
import recovery
from perception import Observation


def _obs(labels, url="http://127.0.0.1/dup_save.html"):
    els = [{"id": i + 1, "text": t, "tag": "button"} for i, t in enumerate(labels)]
    return Observation("", "", els, url, "", "")


class TestRecovery(unittest.TestCase):
    def test_dead_end_needs_navigation_and_no_task_words(self):
        self.assertTrue(recovery.dead_end("http://h/a.html", "http://h/gone.html", "Gone No further actions", "Click Save"))
        self.assertFalse(recovery.dead_end("http://h/a.html", "http://h/a.html", "", "Click Save"))
        self.assertFalse(recovery.dead_end("http://h/a.html", "http://h/docs.html", "Documentation", "Click Documentation"))


class TestLessons(unittest.TestCase):
    def test_signatures_count_same_labels(self):
        sigs = lessons.signatures(_obs(["Save", "Save", "Leave 1"]).elements)
        self.assertEqual(sigs[2], {"text": "save", "nth": 1})

    def test_apply_drops_only_the_avoided_twin(self):
        data = {}
        lessons.add_avoid(data, "Click Save", "http://127.0.0.1/dup_save.html", {"text": "save", "nth": 0}, "dead_end")
        kept = lessons.apply(_obs(["Save", "Save"]), "Click Save", data).elements
        self.assertEqual([el["id"] for el in kept], [2])
        self.assertIn("avoid the 1st", lessons.hints("Click Save", "http://127.0.0.1/dup_save.html", data)[0])

    def test_add_avoid_is_idempotent(self):
        data = {}
        sig = {"text": "save", "nth": 0}
        self.assertTrue(lessons.add_avoid(data, "t", "http://h/", sig, "x"))
        self.assertFalse(lessons.add_avoid(data, "t", "http://h/", sig, "x"))


class TestAnalysis(unittest.TestCase):
    def _log(self, *rows):
        return [{"kind": "episode_start", "goal": "Click Save", "start": "http://h/dup_save.html"}, *rows]

    def test_dead_end_from_navigation(self):
        rows = self._log(
            {"kind": "intent", "actions": [{"type": "click_element", "params": {"id": 1}}]},
            {"kind": "outcome", "results": [{"success": True}], "error": None},
            {"kind": "targets", "targets": [{"type": "click_element", "sig": {"text": "save", "nth": 0}}],
             "url_before": "http://h/dup_save.html", "url_after": "http://h/gone.html"},
            {"kind": "episode_end", "success": False, "final_url": "http://h/gone.html"})
        verdict = failure_analysis.classify(rows)
        self.assertEqual(verdict["category"], "dead_end")
        self.assertEqual(verdict["evidence"]["avoid"], [{"text": "save", "nth": 0}])

    def test_no_candidate(self):
        rows = self._log({"kind": "intent", "actions": [{"type": "done", "params": {}}]},
                         {"kind": "outcome", "results": [{"success": True}], "error": None},
                         {"kind": "episode_end", "success": False, "final_url": "http://h/dup_save.html"})
        self.assertEqual(failure_analysis.classify(rows)["category"], "no_candidate")

    def test_model_error_first(self):
        rows = self._log({"kind": "outcome", "results": [], "error": "model:bad json"},
                         {"kind": "episode_end", "success": False})
        self.assertEqual(failure_analysis.classify(rows)["category"], "model_error")


class TestPropose(unittest.TestCase):
    def test_dead_end_turns_on_recovery_and_writes_a_lesson(self):
        verdicts = [{"task": "dup_save", "category": "dead_end", "evidence": {"avoid": [{"text": "save", "nth": 0}]}}]
        data = {}
        flags, changes = improve.propose(verdicts, {}, data)
        self.assertTrue(flags["HARNESS_RECOVERY"] and flags["HARNESS_LESSONS"])
        self.assertTrue(any(c.startswith("memory:") for c in changes))
        self.assertEqual(len(next(iter(data.values()))["avoid"]), 1)

    def test_unfixable_failures_propose_nothing(self):
        flags, changes = improve.propose([{"task": "x", "category": "step_limit", "evidence": {}}], {}, {})
        self.assertEqual(changes, [])


if __name__ == "__main__":
    unittest.main()
