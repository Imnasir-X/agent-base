"""Episodic memory and the skill library. No browser."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import agent_memory
import planner
import skills
from actions import COMPOSITES, Action
from approver import is_risky
from logger import remember

URL = "http://127.0.0.1:8123/form2.html"


class TestMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "episodes.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_recall_only_successes_for_same_task_and_site(self):
        ok = [{"type": "type", "params": {"id": 1, "text": "Ada", "field": "Name"}, "success": True},
              {"type": "click_element", "params": {"id": 3, "text": "Submit"}, "success": True}]
        agent_memory.record("Fill the form", URL, ok, True, self.path)
        agent_memory.record("Fill the form", URL, [{"type": "done", "params": {}}], False, self.path)
        agent_memory.record("Fill the form", "http://127.0.0.1:9/other.html", ok, True, self.path)
        found = agent_memory.recall("fill  the FORM", "http://127.0.0.1:1/form2.html", 5, self.path)
        self.assertEqual(len(found), 1)
        self.assertEqual(agent_memory.hints("Fill the form", URL, self.path), ["type 'Ada' into Name", "click_element 'Submit'"])
        self.assertEqual(agent_memory.recall("Other task", URL, 1, self.path), [])

    def test_secrets_are_scrubbed(self):
        remember("zz-secret-77")
        agent_memory.record("Log in", URL, [{"type": "type", "params": {"id": 1, "text": "zz-secret-77"}}], True, self.path)
        self.assertNotIn("zz-secret-77", self.path.read_text(encoding="utf-8"))

    def test_off_by_default_and_planner_context(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HARNESS_MEMORY", None)
            self.assertFalse(agent_memory.enabled())
            self.assertEqual(planner.context("Type 'Ada' into Name and submit", URL)["memory"], [])
        agent_memory.record("Click Save", URL, [{"type": "click_element", "params": {"id": 2, "text": "Save"}}], True, self.path)
        env = {"HARNESS_MEMORY": "1", "HARNESS_MEMORY_PATH": str(self.path)}
        with patch.dict(os.environ, env):
            self.assertEqual(planner.context("Click Save", URL)["memory"], ["click_element 'Save'"])


class TestSkills(unittest.TestCase):
    def test_expand_and_install(self):
        steps = skills.expand("type_and_submit", {"id": 3, "text": "Ada"})
        self.assertEqual([(s.type, s.params) for s in steps], [("type", {"id": 3, "text": "Ada", "submit": True})])
        names = skills.install()
        self.assertIn("scroll_and_click", names)
        self.assertIn("scroll_and_click", COMPOSITES)
        self.assertEqual(len(COMPOSITES["scroll_and_click"](None, {"id": 4})), 2)
        with self.assertRaises(KeyError):
            skills.expand("type_and_submit", {"id": 3})

    def test_planner_offers_matching_skills_only(self):
        names = [item["name"] for item in skills.for_task("Type 'x' into Query and submit")]
        self.assertIn("type_and_submit", names)
        self.assertNotIn("check_then_click", names)

    def test_approver_checks_inside_a_skill(self):
        obs = type("O", (), {"elements": [{"id": 3, "text": "Query"}], "url": URL})()
        submit = Action("composite", {"name": "type_and_submit", "params": {"id": 3, "text": "x"}})
        fill = Action("composite", {"name": "fill_two_fields",
                                    "params": {"id1": 3, "text1": "a", "id2": 3, "text2": "b"}})
        self.assertTrue(is_risky([submit], obs))
        self.assertFalse(is_risky([fill], obs))
        self.assertTrue(is_risky([Action("composite", {"name": "not_a_skill"})], obs))


if __name__ == "__main__":
    unittest.main()
