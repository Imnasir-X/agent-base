"""Typed action schema and grounding. No browser."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from actions import Action
from action_schema import InvalidAction, json_schema, validate
from approver import is_risky
from grounding import ground, snap

ELEMENTS = [
    {"id": 1, "tag": "a", "text": "About", "x": 10, "y": 10, "w": 80, "h": 30},
    {"id": 2, "tag": "button", "text": "Save", "x": 200, "y": 100, "w": 60, "h": 30},
    {"id": 3, "tag": "div", "text": "Panel", "x": 180, "y": 80, "w": 300, "h": 200},
]


class TestSchema(unittest.TestCase):
    def test_valid_actions(self):
        self.assertEqual(validate({"type": "click_element", "params": {"id": "2"}}).params, {"id": 2})
        self.assertEqual(validate({"type": "press", "key": "Tab"}).type, "key")
        self.assertEqual(validate(Action("click_xy", {"x": 5, "y": 6})).params, {"x": 5, "y": 6})
        self.assertEqual(validate({"type": "done"}).type, "done")
        typed = validate({"type": "type", "params": {"id": 4, "text": "Ada", "field": "Name"}})
        self.assertEqual(typed.params["field"], "Name")

    def test_invalid_actions(self):
        bad = [
            {"type": "click_element", "params": {}},
            {"type": "click_element", "params": {"id": 0}},
            {"type": "click_xy", "params": {"x": -1, "y": 3}},
            {"type": "type", "params": {"id": 1}},
            {"type": "scroll", "params": {"direction": "sideways"}},
            {"type": "wait", "params": {"milliseconds": 999999}},
            {"type": "rm_rf"},
            "click 3",
        ]
        for raw in bad:
            with self.assertRaises(InvalidAction, msg=str(raw)):
                validate(raw)

    def test_the_type_written_as_the_key_is_read(self):  # what a small model returned in a real run
        self.assertEqual(validate({"done": {"answer": "8 unread"}}), Action("done", {"answer": "8 unread"}))
        self.assertEqual(validate({"click": {"id": 3}}).type, "click_element")
        for bad in ({"done": "8"}, {"nope": {}}, {"done": {}, "extra": 1}, {"click_element": {}}):
            with self.assertRaises(InvalidAction):
                validate(bad)

    def test_registered_extension_passes(self):
        from vault import install
        install()
        self.assertEqual(validate({"type": "fill_secret", "params": {"id": 1}}).type, "fill_secret")

    def test_schema_lists_types(self):
        text = str(json_schema())
        for kind in ("click_element", "click_xy", "type", "key", "scroll", "wait", "done"):
            self.assertIn(kind, text)


class TestGrounding(unittest.TestCase):
    def test_dom_first(self):
        out = ground(Action("click_element", {"id": 2}), ELEMENTS)
        self.assertEqual((out.params["id"], out.params["grounded_by"]), (2, "dom"))

    def test_stale_id_rematched_by_label(self):
        out = ground(Action("click_element", {"id": 9, "text": "save"}), ELEMENTS)
        self.assertEqual((out.params["id"], out.params["grounded_by"]), (2, "dom_text"))

    def test_point_snaps_to_smallest_containing_box(self):
        self.assertEqual(snap(210, 110, ELEMENTS)["id"], 2)
        out = ground(Action("click_xy", {"x": 210, "y": 110}), ELEMENTS)
        self.assertEqual((out.type, out.params["id"], out.params["grounded_by"]), ("click_element", 2, "vlm_snap"))

    def test_point_snaps_to_nearest_within_radius(self):
        self.assertEqual(snap(100, 20, ELEMENTS)["id"], 1)
        self.assertIsNone(snap(700, 700, ELEMENTS))

    def test_unsnapped_point_stays_xy_and_is_risky(self):
        out = ground(Action("click_xy", {"x": 700, "y": 700}), ELEMENTS)
        self.assertEqual((out.type, out.params["grounded_by"]), ("click_xy", "vlm_xy"))
        obs = type("O", (), {"elements": ELEMENTS, "url": "http://127.0.0.1/"})()
        self.assertTrue(is_risky([out], obs))


if __name__ == "__main__":
    unittest.main()
