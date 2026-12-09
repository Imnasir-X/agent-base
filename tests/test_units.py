"""Fast unit tests. No browser, no network. CI runs these."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import models
import results
from eval_runner import _guard, local_url


class _Route:
    def __init__(self, url):
        self.request = type("Req", (), {"url": url})()
        self.done = None

    def continue_(self):
        self.done = "continue"

    def abort(self):
        self.done = "abort"


class TestEvalGuard(unittest.TestCase):
    def test_lookalike_hosts_are_rejected(self):
        for url in ("http://127.0.0.1.example.com/x", "http://localhost.evil.test/",
                    "http://127.0.0.1@evil.test/", "https://evil.test/?h=127.0.0.1", "file:///etc/passwd"):
            blocked = {"n": 0}
            route = _Route(url)
            _guard(route, blocked)
            self.assertEqual(route.done, "abort", url)
            self.assertEqual(blocked["n"], 1, url)

    def test_exact_local_hosts_pass(self):
        for url in ("http://127.0.0.1:8123/home.html", "http://localhost/a", "http://LOCALHOST:9/b"):
            self.assertTrue(local_url(url), url)
            route = _Route(url)
            _guard(route, {"n": 0})
            self.assertEqual(route.done, "continue", url)


class TestModelAdapter(unittest.TestCase):
    def test_adapter_records_latency_and_tokens(self):
        adapter = models.Adapter("fake", lambda obs, st: (["done"], {"input_tokens": 12, "output_tokens": 3}))
        self.assertEqual(adapter(None, None), ["done"])
        self.assertEqual(adapter.last_usage["input_tokens"], 12)
        self.assertEqual(adapter.last_usage["output_tokens"], 3)
        self.assertGreaterEqual(adapter.last_usage["latency_ms"], 0)

    def test_load_known_and_unknown(self):
        self.assertEqual(models.load("stub").name, "stub")
        self.assertEqual(models.load("gemini").name, "gemini")
        with self.assertRaises(ValueError):
            models.load("real")

    def test_stub_adapter_runs(self):
        obs = type("O", (), {"elements": [{"id": 1, "tag": "a", "text": "About"}], "url": "http://127.0.0.1/"})()
        state = type("S", (), {"task": "Click About", "completed": [], "step": 0, "last_failure": None})()
        actions = models.load("stub")(obs, state)
        self.assertEqual((actions[0].type, actions[0].params["id"]), ("click_element", 1))


class TestResults(unittest.TestCase):
    def test_save_keeps_hand_written_sections(self):
        stats = results.summarize(
            [{"name": "a"}, {"name": "b", "suite": "traps"}],
            [{"name": "a", "suite": "core", "run": 0, "success": 1, "turns": 2, "latency": 10, "reward": 0.99},
             {"name": "b", "suite": "traps", "run": 0, "success": 0, "turns": 1, "latency": 5, "reward": -0.01}],
            1, "stub:heuristic")
        self.assertEqual(stats["suites"]["core"]["success_rate"]["mean"], 1.0)
        self.assertEqual(stats["suites"]["traps"]["success_rate"]["mean"], 0.0)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "BASELINE.md"
            base.write_text("# Baseline\n\n## Notes\n\nkeep me\n", encoding="utf-8")
            out, _ = results.save(stats, base, Path(tmp) / "results")
            results.save(stats, base, Path(tmp) / "results")
            text = base.read_text(encoding="utf-8")
            self.assertIn("keep me", text)
            self.assertEqual(text.count(results.START), 1)
            self.assertEqual(json.loads(out.read_text())["model"], "stub:heuristic")


class TestNoImportSideEffects(unittest.TestCase):
    def test_config_import_creates_nothing(self):
        source = (ROOT / "config.py").read_text(encoding="utf-8")
        top = [line for line in source.splitlines() if not line.startswith((" ", "\t"))]
        self.assertFalse(any("mkdir" in line for line in top))
        runner = (ROOT / "eval_runner.py").read_text(encoding="utf-8")
        self.assertNotIn("\ninstall_vault()", runner)


if __name__ == "__main__":
    unittest.main()
