"""The most important skills, run end to end on local fixtures (tests/fixtures/skills). Needs Chromium."""
import os
import sys
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import skills
import vault
from actions import Action, execute_turn
from agent import run_episode
from approver import approve
from perception import observe
from state import TaskState

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "skills"


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.mark.browser
class TestSkillsBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        config.ensure_dirs()
        vault.install()
        skills.install()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(FIXTURES)))
        Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.play = sync_playwright().start()
        cls.browser = cls.play.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.play.stop()
        cls.httpd.shutdown()

    def page(self, fixture):
        ctx = self.browser.new_context(viewport=config.VIEWPORT, device_scale_factor=1)
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.goto(f"{self.base}/{fixture}")
        return page

    def run_skill(self, page, name, params=None):
        return execute_turn(page, [Action("composite", {"name": name, "params": params or {}})])[0]

    @staticmethod
    def eid(obs, text):
        return next(el["id"] for el in obs.elements if text.lower() in (el.get("text") or "").lower())

    def test_accept_cookies_then_fill_form_select_and_date(self):
        page = self.page("shop.html")
        obs = observe(page)
        self.assertTrue(self.run_skill(page, "accept_cookies", {"id": self.eid(obs, "Accept all")}).success)
        self.assertEqual(page.locator("#cookies").count(), 0)
        obs = observe(page)
        fields = {self.eid(obs, "Name"): "Ada", self.eid(obs, "Email"): "ada@example.com"}
        self.assertTrue(self.run_skill(page, "fill_form", {"fields": fields}).success)
        self.assertTrue(self.run_skill(page, "select_option", {"id": self.eid(obs, "City"), "option": "Dhaka"}).success)
        when = self.eid(obs, "Delivery date")
        self.assertTrue(self.run_skill(page, "pick_date", {"id": when, "date": "2026-12-31"}).success)
        self.assertEqual(page.locator("#name").input_value(), "Ada")
        self.assertEqual(page.locator("#email").input_value(), "ada@example.com")
        self.assertEqual(page.locator("#city").input_value(), "dhk")
        self.assertEqual(page.locator("#when").input_value(), "2026-12-31")

    def test_wait_for_text_waits_for_slow_content(self):
        page = self.page("shop.html")
        obs = observe(page)
        page.locator("#slow").click()
        self.assertTrue(self.run_skill(page, "wait_for_text", {"text": "In stock: 7"}).success)
        self.assertFalse(self.run_skill(page, "wait_for_text", {"text": "Never shown"}).success)
        self.assertTrue(obs.elements)

    def test_close_modal_paginate_and_go_back(self):
        page = self.page("modal.html")
        observe(page)
        self.assertTrue(self.run_skill(page, "close_modal").success)
        self.assertEqual(page.locator("#modal").count(), 0)
        obs = observe(page)
        self.assertTrue(self.run_skill(page, "open_link", {"id": self.eid(obs, "All products")}).success)
        obs = observe(page)
        self.assertTrue(self.run_skill(page, "paginate_next", {"id": self.eid(obs, "Next page")}).success)
        self.assertTrue(page.url.endswith("/list2.html"))
        self.assertTrue(self.run_skill(page, "go_back").success)
        self.assertTrue(page.url.endswith("/list.html"))

    def test_login_from_vault_then_logout(self):
        page = self.page("signin.html")
        obs = observe(page)
        params = {"user_id": self.eid(obs, "Username"), "user_secret": "SKILL_USER",
                  "pass_id": self.eid(obs, "Password"), "pass_secret": "SKILL_PASS", "submit_id": self.eid(obs, "Sign in")}
        env = {"VAULT_SKILL_USER": "ada", "VAULT_SKILL_USER_DOMAINS": "127.0.0.1",
               "VAULT_SKILL_PASS": "zz-skill-pass-9", "VAULT_SKILL_PASS_DOMAINS": "127.0.0.1"}
        with patch.dict(os.environ, env):
            self.assertTrue(self.run_skill(page, "login", params).success)
        self.assertEqual(page.locator("#out").inner_text(), "Welcome ada")
        obs = observe(page)
        self.assertNotIn("zz-skill-pass-9", str(obs.elements))
        self.assertTrue(self.run_skill(page, "logout", {"id": self.eid(obs, "Log out")}).success)
        self.assertEqual(page.locator("#out").inner_text(), "Signed out")

    def test_login_refuses_a_secret_bound_to_another_host(self):
        page = self.page("signin.html")
        obs = observe(page)
        params = {"user_id": self.eid(obs, "Username"), "user_secret": "SKILL_USER",
                  "pass_id": self.eid(obs, "Password"), "pass_secret": "SKILL_USER", "submit_id": self.eid(obs, "Sign in")}
        with patch.dict(os.environ, {"VAULT_SKILL_USER": "ada", "VAULT_SKILL_USER_DOMAINS": "example.com"}):
            self.assertFalse(self.run_skill(page, "login", params).success)
        self.assertEqual(page.locator("#user").input_value(), "")

    def test_delete_skill_pauses_for_approval(self):
        page = self.page("shop.html")
        obs = observe(page)
        delete = self.eid(obs, "Delete")
        config.LOG_PATH = config.LOG_DIR / "skills_delete.jsonl"
        state = TaskState("Delete the mug", "Delete the mug", 0, [], [], None, "stub", None)

        def policy(obs, state):
            if state.step:
                return [Action("done", {})]
            return [Action("composite", {"name": "delete_item", "params": {"id": delete}})]

        with patch.dict(os.environ, {"HARNESS_APPROVER": "eval"}):
            run_episode(page, state, policy, approve, 2)
        self.assertTrue(state.pending_approval)
        self.assertEqual(page.locator("#item").count(), 1)
        self.assertEqual(page.locator("[role=dialog]").count(), 0)


if __name__ == "__main__":
    unittest.main()
