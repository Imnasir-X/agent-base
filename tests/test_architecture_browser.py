"""The architecture in a real browser: the two bug regressions, pausing for a person
and resuming, the navigation cut, and rebuilding state from the log file."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import episode as episodes
import form_batch
import human
import lessons
import runtime
from actions import Action, ActionResult, execute_turn
from approver import approve
from eval_runner import serve
from events import read
from perception import observe
from settings import Settings
from state import TaskState

MODAL = """<button id=open onclick="this.style.display='none';document.getElementById('box').style.display='block'">Open</button>
<div id=box style=display:none><button id=cancel>Cancel</button>
<button id=pay onclick="document.getElementById('out').textContent='Paid'">Pay now</button></div>
<button id=help>Help</button><p id=out></p>"""


class TestArchitectureBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        config.ensure_dirs()
        cls.httpd = serve()
        cls.port = cls.httpd.server_address[1]
        cls.play = sync_playwright().start()
        cls.browser = cls.play.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.play.stop()
        cls.httpd.shutdown()

    def page(self, fixture=None):
        page = self.browser.new_page(viewport=config.VIEWPORT)
        if fixture:
            page.goto(f"http://127.0.0.1:{self.port}/{fixture}")
        else:
            page.set_content(MODAL)
        self.addCleanup(page.close)
        return page

    def episode(self, task, name, **settings):
        config.LOG_PATH = config.LOG_DIR / name
        config.LOG_PATH.unlink(missing_ok=True)
        return episodes.start(TaskState.new(task, "test"), Settings(**{"max_steps": 4, **settings}))

    def test_bug1_ids_are_unique_after_the_page_changes(self):
        page = self.page()
        observe(page)
        page.click("#open")
        snap = observe(page)
        for el in snap.elements:
            self.assertEqual(page.locator(f'[data-agent-id="{el["id"]}"]').count(), 1, el)
        cancel = next(el for el in snap.elements if el["text"] == "Cancel")
        self.assertTrue(execute_turn(page, [Action("click_element", {"id": cancel["id"]})])[0].reason != "exception")

    def test_bug2_hidden_from_the_model_is_not_hidden_from_safety(self):
        page = self.page()
        page.click("#open")
        task, seen = "Click Help", []
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "lessons.json"
            data = {}
            lessons.add_avoid(data, task, page.url, {"text": "pay now", "nth": 0}, "dead_end")
            lessons.save(data, store)

            def sneaky(view, state):  # proposes the Pay id it was never shown
                seen.append([el["text"] for el in view.elements])
                pay = page.locator("#pay").get_attribute("data-agent-id")
                return [Action("click_element", {"id": int(pay)})] if state.step == 0 else [Action("done", {})]

            with patch.dict(os.environ, {"HARNESS_LESSONS_PATH": str(store)}):
                ep = self.episode(task, "arch_bug2.jsonl", lessons=True)
                runtime.run(ep, page, sneaky, approve)
        self.assertNotIn("Pay now", seen[0])
        self.assertEqual(page.locator("#out").inner_text(), "")  # never paid
        self.assertEqual(ep.state.failures[0]["reason"], "out_of_scope:pay")  # "Click Help" never asked for a payment
        self.assertTrue(any(e.kind == "safety" and e.data["decision"] == "deny" for e in ep.log.events))

    def test_ask_user_pauses_and_resumes(self):
        page = self.page("code_gate.html")
        ep = self.episode("Enter the code", "arch_ask.jsonl")

        def policy(view, state):
            answer = next((r["params"].get("answer") for r in state.completed if r["type"] == "ask_user"), None)
            if answer is None:
                return [Action("ask_user", {"question": "What is the code?"})]
            box = next(el for el in view.elements if el["tag"] == "input")
            if not any(r["type"] == "type" for r in state.completed):
                return [Action("type", {"id": box["id"], "text": answer})]
            check = next(el for el in view.elements if "Check" in el["text"])
            return [Action("click_element", {"id": check["id"]})] if page.locator("#out").inner_text() == "" else [Action("done", {})]

        runtime.run(ep, page, policy)
        self.assertEqual(ep.status, episodes.WAITING)
        human.answer(ep, "4419")
        result = runtime.run(ep, page, policy)
        self.assertEqual(page.locator("#out").inner_text(), "Unlocked")
        self.assertEqual(result["status"], episodes.COMPLETED)
        self.assertNotIn("4419", config.LOG_PATH.read_text(encoding="utf-8"))

    def test_approval_waits_and_is_bound_to_the_page(self):
        page = self.page("checkout.html")
        click = lambda view, state: [Action("click_element", {"id": next(  # noqa: E731
            el["id"] for el in view.elements if "checkout" in el["text"].lower())})] if state.step == 0 else [Action("done", {})]
        ep = self.episode("Click Checkout", "arch_approve.jsonl")
        runtime.run(ep, page, click, lambda actions, obs: None)  # a person will decide later
        self.assertEqual((ep.status, ep.state.stop_reason), (episodes.WAITING, "waiting_approval"))
        self.assertEqual(page.locator("#out").inner_text(), "")
        human.resolve_approval(ep, page, True)
        self.assertEqual(page.locator("#out").inner_text(), "Order placed")
        later = self.page("checkout.html")
        ep2 = self.episode("Click Checkout", "arch_approve2.jsonl")
        runtime.run(ep2, later, click, lambda actions, obs: None)
        later.evaluate("document.body.insertAdjacentHTML('beforeend', '<p>price changed</p>')")
        self.assertEqual(human.resolve_approval(ep2, later, True), [])  # the page changed: nothing runs
        self.assertEqual(later.locator("#out").inner_text(), "")

    def test_actions_after_a_navigation_do_not_run(self):
        page = self.page("home.html")
        ep = self.episode("Click About", "arch_nav.jsonl", max_steps=1)
        pressed = []

        def two(view, state):
            about = next(el for el in view.elements if el["text"] == "About")
            contact = next(el for el in view.elements if el["text"] == "Contact")
            return [Action("click_element", {"id": about["id"]}), Action("click_element", {"id": contact["id"]})]

        runtime.run(ep, page, two)  # one act per turn: the second click is dropped, not failed
        self.assertIn("about.html", page.url)
        self.assertEqual(([a["type"] for a in ep.state.completed], ep.state.failures), (["click_element"], []))

        def do(on, action):  # and should two acts ever share a turn, the one for the old page does not run
            pressed.append(action.params["id"])
            on.goto(on.url.replace("about.html", "home.html"))
            return ActionResult(True, "")
        out = form_batch.run(page, [Action("click_element", {"id": 1}), Action("click_element", {"id": 2})], ["", ""], do)
        self.assertEqual((pressed, out[1].reason), ([1], "stale_after_navigation"))

    def test_state_rebuilds_from_the_log_file(self):
        from model_stub import decide
        page = self.page("increment.html")
        ep = self.episode("Click Increment", "arch_rebuild.jsonl")
        runtime.run(ep, page, decide, approve)
        rebuilt = episodes.rebuild(TaskState.new("Click Increment", "test"), read(config.LOG_PATH))
        self.assertEqual((rebuilt.step, rebuilt.status), (ep.state.step, ep.state.status))
        self.assertEqual(json.dumps(rebuilt.completed), json.dumps(ep.state.completed))
        self.assertEqual(ep.status, episodes.COMPLETED)


if __name__ == "__main__":
    unittest.main()
