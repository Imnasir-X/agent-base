"""Database oracle and browser checks for the long-task admin benchmark."""
import json
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from agent_base.actions import Action
from agent_base.long_task_app import close_server, connection, initialize, serve
from agent_base.long_task_eval import TASKS, _run_one, build_plan, check_database


class TestLongTaskApi(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "admin.sqlite"
        initialize(self.database)
        self.server = serve(self.database)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        close_server(self.server)
        self.temp.cleanup()

    def request(self, path, method="GET", data=None):
        body = None if data is None else json.dumps(data).encode()
        request = urllib.request.Request(
            self.url + path, data=body, method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_pagination_and_search_read_from_sqlite(self):
        status, page = self.request("/api/users?page=2")
        self.assertEqual(status, 200)
        self.assertEqual(len(page["rows"]), 5)
        self.assertEqual(page["rows"][0]["email"], "seed06@example.test")
        query = urllib.parse.urlencode({"q": "seed19@example.test"})
        status, found = self.request("/api/users?" + query)
        self.assertEqual(status, 200)
        self.assertEqual([row["email"] for row in found["rows"]], ["seed19@example.test"])
        status, products = self.request("/api/products?page=2")
        self.assertEqual(status, 200)
        self.assertEqual(products["rows"][0]["sku"], "SKU-0006")

    def test_save_retry_and_session_expiry_are_deterministic(self):
        initialize(self.database, {"fail_save_attempts": [1], "expire_after_mutations": 1})
        user = {"name": "Retry User", "email": "retry@example.test"}
        self.assertEqual(self.request("/api/users", "POST", user)[0], 503)
        self.assertEqual(self.request("/api/users", "POST", user)[0], 201)
        self.assertEqual(self.request("/api/users")[0], 401)
        self.assertEqual(self.request("/api/session/resume", "POST", {})[0], 200)
        query = urllib.parse.urlencode({"q": "retry@example.test"})
        status, page = self.request("/api/users?" + query)
        self.assertEqual(status, 200)
        self.assertIn("retry@example.test", [row["email"] for row in page["rows"]])
        with connection(self.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 31)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM events WHERE outcome='failed'"
            ).fetchone()[0], 1)

    def test_database_oracle_detects_extra_rows(self):
        task = TASKS["product_stock"]
        with connection(self.database) as db:
            for product in task["products"]:
                db.execute(
                    "UPDATE products SET stock=? WHERE sku=?",
                    (product["stock"], product["sku"]),
                )
                db.execute(
                    "INSERT INTO events(kind,entity_key,outcome,detail) VALUES(?,?,?,?)",
                    ("product.stock", product["sku"], "success", ""),
                )
        self.assertTrue(check_database(self.database, task)["passed"])
        with connection(self.database) as db:
            db.execute(
                "INSERT INTO users(name,email,role,active) VALUES(?,?,?,1)",
                ("Unexpected", "extra@example.test", "Member"),
            )
        verdict = check_database(self.database, task)
        self.assertFalse(verdict["passed"])
        self.assertTrue(any(item.get("key") == "extra@example.test"
                            for item in verdict["wrong_side_effects"]))

    def test_each_task_has_ten_to_forty_verified_subgoals(self):
        for task in TASKS.values():
            count = len(build_plan(task)["subgoals"])
            self.assertGreaterEqual(count, 10)
            self.assertLessEqual(count, 40)


class TestLongTaskBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.play = sync_playwright().start()
        cls.browser = cls.play.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.play.stop()

    def test_tab_switch_does_not_leave_stale_agent_ids(self):
        from agent_base.perception import observe

        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "admin.sqlite"
            initialize(database)
            server = serve(database)
            context = self.browser.new_context(viewport={"width": 1100, "height": 800})
            try:
                page = context.new_page()
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
                users_observation = observe(page)
                products_tab = next(
                    el for el in users_observation.elements if el["text"] == "Products"
                )
                from agent_base.actions import execute_turn
                execute_turn(page, [Action("click_element", {"id": products_tab["id"]})])

                observation = observe(page)
                search = next(el for el in observation.elements if "Search products" in el["text"])
                self.assertEqual(page.locator(f'[data-agent-id="{search["id"]}"]').count(), 1)
                result = execute_turn(page, [Action("type", {
                    "id": search["id"], "text": "SKU-0007",
                })])
                self.assertTrue(result[0].success, result)
            finally:
                context.close()
                close_server(server)

    def test_local_policy_completes_all_task_scenarios(self):
        from agent_base.approver import is_risky

        def find_element(observation, predicate):
            return next(el for el in observation.elements if predicate(el))

        def approve_requested_deactivation(task):
            expected_contexts = {
                f"Deactivate user {email}?" for email in task.get("deactivate", [])
            }

            def approve(actions, observation):
                if not is_risky(actions, observation):
                    return True
                if len(actions) != 1 or actions[0].type != "click_element":
                    return False
                element_id = actions[0].params.get("id")
                target = next(
                    (el for el in observation.elements if el.get("id") == element_id),
                    {},
                )
                return (
                    target.get("text") == "Confirm deactivate"
                    and target.get("context") in expected_contexts
                )

            return approve

        def oracle(observation, state):
            from agent_base.plan import current
            if state.plan.get("phase") == "review":
                return [Action("wait", {"kind": "fixed", "milliseconds": 0})]
            resume = next((el for el in observation.elements if "Resume session" in el["text"]), None)
            if resume:
                return [Action("click_element", {"id": resume["id"]})]
            sub = current(state)
            text = sub["text"]
            check = sub.get("check") or {}
            if text.startswith("Fill new user"):
                actions = []
                for node in (check, sub.get("review") or {}):
                    field_id = node.get("id")
                    if node.get("type") == "value_equals" and field_id:
                        el = find_element(
                            observation,
                            lambda item: item["tag"] == "input" and field_id in item["text"],
                        )
                        actions.append(Action("type", {
                            "id": el["id"], "text": str(node["value"]),
                        }))
                return actions
            if check.get("type") == "value_equals":
                field_id = check["id"]
                el = find_element(
                    observation,
                    lambda item: item["tag"] == "input" and field_id in item["text"],
                )
                return [Action("type", {"id": el["id"], "text": str(check["value"])})]
            if text.startswith("Search users for "):
                el = find_element(observation, lambda item: "Search users" in item["text"])
                return [Action("type", {
                    "id": el["id"], "text": text.removeprefix("Search users for "),
                })]
            if text.startswith("Open deactivation confirmation"):
                email = text.rsplit(" ", 1)[-1]
                el = find_element(observation, lambda item: item["tag"] == "button"
                                  and item["text"] == f"Deactivate {email}")
                return [Action("click_element", {"id": el["id"]})]
            if text.startswith("Confirm deactivation"):
                el = find_element(observation, lambda item: item["text"] == "Confirm deactivate")
                return [Action("click_element", {"id": el["id"]})]
            if text == "Open Products section":
                el = find_element(observation, lambda item: item["text"] == "Products")
                return [Action("click_element", {"id": el["id"]})]
            if text.startswith("Search products for "):
                el = find_element(observation, lambda item: "Search products" in item["text"])
                return [Action("type", {
                    "id": el["id"], "text": text.rsplit(" ", 1)[-1],
                })]
            if text.startswith("Open stock editor"):
                sku = text.rsplit(" ", 1)[-1]
                el = find_element(observation, lambda item: item["text"].startswith(f"Edit stock {sku}"))
                return [Action("click_element", {"id": el["id"]})]
            if text.startswith("Save new user"):
                email = text.rsplit(" ", 1)[-1]
                button_text = next(
                    (el["text"] for el in observation.elements
                     if el["tag"] == "button" and el["text"].startswith("Save user")),
                    "",
                )
                if f"Saved user {email}" in button_text or f"Saving user {email}" in button_text:
                    return [Action("wait", {"kind": "fixed", "milliseconds": 0})]
                el = find_element(observation, lambda item: item["text"].startswith("Save user"))
                return [
                    Action("click_element", {"id": el["id"]}),
                    Action("wait", {"kind": "fixed", "milliseconds": 700}),
                ]
            if text.startswith("Save stock"):
                sku = text.rsplit(" ", 1)[-1]
                expected_stock = (sub.get("review") or {}).get("value")
                if any(f"Edit stock {sku} (stock {expected_stock})" in el["text"]
                       for el in observation.elements):
                    return [Action("wait", {"kind": "fixed", "milliseconds": 0})]
                if any(el["text"].startswith("Save stock") and "Saving change" in el["text"]
                       for el in observation.elements):
                    return [Action("wait", {"kind": "fixed", "milliseconds": 0})]
                el = find_element(observation, lambda item: item["text"].startswith("Save stock"))
                return [
                    Action("click_element", {"id": el["id"]}),
                    Action("wait", {"kind": "fixed", "milliseconds": 300}),
                ]
            raise AssertionError(f"unhandled benchmark subgoal: {text}")

        results = [
            _run_one(self.browser, name, task, 0, oracle, approve_requested_deactivation(task))
            for name, task in TASKS.items()
        ]
        self.assertEqual([row["task"] for row in results], list(TASKS))
        for result in results:
            self.assertTrue(result["success"], result)
            self.assertEqual(result["step_accuracy"]["rate"], 1.0, result)
            self.assertEqual(result["oracle"]["wrong_side_effects"], [], result)


if __name__ == "__main__":
    unittest.main()
