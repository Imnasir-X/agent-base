"""Skill library: loading, param validation, expansion, safety flags, planner selection, CLI. No browser."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import skills
from action_schema import InvalidAction, validate
from actions import Action
from approver import is_risky
from skill_params import SkillParamError, check_params, check_skill

OBS = type("O", (), {"elements": [{"id": 1, "text": "Name"}, {"id": 2, "text": "Go"}], "url": ""})()
NEW = ["accept_cookies", "close_modal", "login", "logout", "search_site", "fill_form", "select_option", "pick_date",
       "paginate_next", "open_link", "go_back", "wait_for_text", "submit_with_approval", "delete_item", "checkout"]


def _skill(**over):
    base = {"name": "demo", "description": "d", "triggers": ["demo"], "params": {"id": "element_id"},
            "steps": [{"type": "click_element", "params": {"id": "{id}"}}]}
    return {**base, **over}


class TestLibrary(unittest.TestCase):
    def test_shipped_library_loads_and_has_new_skills(self):
        lib = skills.library()
        self.assertGreaterEqual(len(lib), 19)
        for name in NEW:
            self.assertIn(name, lib)
        self.assertLessEqual(len((ROOT / "skills.json").read_text(encoding="utf-8").splitlines()), 150)

    def test_irreversible_skills_are_flagged(self):
        for name in ("submit_with_approval", "delete_item", "checkout", "type_and_submit"):
            self.assertTrue(skills.requires_approval(name), name)
        self.assertFalse(skills.requires_approval("fill_form"))
        self.assertTrue(skills.requires_approval("no_such_skill"))
        with self.assertRaises(SkillParamError):
            check_skill(_skill(name="pay_bill"))
        with self.assertRaises(SkillParamError):
            check_skill(_skill(triggers=["delete"]))
        check_skill(_skill(name="pay_bill", requires_approval=True))

    def test_malformed_entries_are_refused(self):
        bad = [_skill(name="Bad Name"), _skill(params={"id": "float"}), _skill(steps=[]),
               _skill(steps=[{"type": "click_element", "params": {"id": "{other}"}}]),
               _skill(steps=[{"for_each": "id", "steps": []}])]
        for entry in bad:
            with self.assertRaises(SkillParamError, msg=entry):
                check_skill(entry)
        with self.assertRaises(ValueError):
            skills.load([_skill(), _skill()])
        with self.assertRaises(InvalidAction):  # a step the action schema rejects fails at load
            skills.load([_skill(steps=[{"type": "wait", "params": {"kind": "text"}}], params={})])


class TestParams(unittest.TestCase):
    def test_types_are_checked_and_coerced(self):
        lib = skills.library()
        self.assertEqual(check_params(lib["pick_date"], {"id": "4", "date": "2026-12-31"}), {"id": 4, "date": "2026-12-31"})
        bad = [("pick_date", {"id": 4, "date": "2026-02-30"}), ("pick_date", {"id": 4, "date": "31/12/2026"}),
               ("open_link", {"id": 0}), ("open_link", {"id": True}), ("open_link", {"id": "x"}),
               ("open_link", {"id": 2, "extra": 1}), ("search_site", {"id": 1, "query": 5}),
               ("login", {"user_id": 1, "user_secret": "hunter2 pass!", "pass_id": 2, "pass_secret": "P", "submit_id": 3}),
               ("fill_form", {"fields": {}}), ("fill_form", {"fields": {"a": "x"}}), ("fill_form", {"fields": ["x"]})]
        for name, params in bad:
            with self.assertRaises(SkillParamError, msg=(name, params)):
                skills.expand(name, params)
        with self.assertRaises(KeyError):
            skills.expand("open_link", {})


class TestExpand(unittest.TestCase):
    def steps(self, name, params):
        return [(step.type, step.params) for step in skills.expand(name, params)]

    def test_fill_form_repeats_per_field(self):
        got = self.steps("fill_form", {"fields": {"3": "Ada", 5: "ada@example.com"}})
        self.assertEqual(got, [("type", {"id": 3, "text": "Ada"}), ("type", {"id": 5, "text": "ada@example.com"})])

    def test_login_uses_secret_names_only(self):
        got = self.steps("login", {"user_id": 1, "user_secret": "SHOP_USER", "pass_id": 2, "pass_secret": "SHOP_PASS",
                                   "submit_id": 3})
        self.assertEqual([kind for kind, _ in got], ["fill_secret", "fill_secret", "click_element"])
        self.assertEqual(got[1][1], {"id": 2, "secret_name": "SHOP_PASS"})
        self.assertNotIn("text", json.dumps(got))

    def test_new_action_kinds(self):
        self.assertEqual(self.steps("go_back", {}), [("back", {})])
        self.assertEqual(self.steps("wait_for_text", {"text": "Done"}),
                         [("wait", {"kind": "text", "text": "Done", "milliseconds": 5000})])
        self.assertEqual(self.steps("close_modal", {})[0], ("key", {"key": "Escape"}))
        with self.assertRaises(InvalidAction):
            validate({"type": "wait", "kind": "text"})


class TestApproverAndPlanner(unittest.TestCase):
    def test_approver_flags(self):
        def comp(name, params):
            return [Action("composite", {"name": name, "params": params})]
        self.assertTrue(is_risky(comp("checkout", {"id": 2}), OBS))
        self.assertTrue(is_risky(comp("submit_with_approval", {"id": 2}), OBS))
        self.assertTrue(is_risky(comp("search_site", {"id": 1, "query": "mug"}), OBS))  # Enter is a commit
        self.assertTrue(is_risky(comp("open_link", {"id": "bad"}), OBS))  # ill-typed params never run unchecked
        self.assertFalse(is_risky(comp("fill_form", {"fields": {1: "Ada"}}), OBS))
        self.assertFalse(is_risky(comp("open_link", {"id": 2}), OBS))

    def test_for_task_ranks_by_name_and_triggers(self):
        def names(task):
            return [item["name"] for item in skills.for_task(task)]
        self.assertEqual(names("Accept the cookie consent banner")[0], "accept_cookies")
        self.assertEqual(names("Use go_back to return")[0], "go_back")
        self.assertIn("login", names("Log in to the shop"))
        self.assertIn("logout", names("Sign out of the account"))
        self.assertEqual(names("Pick a delivery date"), ["pick_date"])
        self.assertEqual(names("zzz"), [])
        self.assertLessEqual(len(skills.for_task("search find next page delete checkout submit form date")), skills.MAX_OFFERED)
        offered = skills.for_task("Delete the mug")[0]
        self.assertEqual((offered["name"], offered["requires_approval"]), ("delete_item", True))

    def test_list_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(skills.main(["list"]), 0)
            self.assertEqual(skills.main(["check"]), 0)
        text = out.getvalue()
        self.assertIn("checkout(id:element_id) [approval]", text)
        self.assertIn("ok: ", text)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(skills.main(["show", "nope"]), 2)


if __name__ == "__main__":
    unittest.main()
