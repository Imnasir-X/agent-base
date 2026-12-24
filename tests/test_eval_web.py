"""The real-site pack: the task file and its checks, and record then replay against a local stand-in site.

The browser test records a scripted run on a tiny site, switches the site off, and
replays the same run from the HAR. No real website is touched.
"""
import json
import zipfile
import os
import re
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import eval_web
from actions import Action

TASKS = eval_web.load_tasks()
FORBIDDEN = re.compile(r"\b(buy|purchase|post|send|delete|remove|submit|pay|order|checkout|register|sign ?(in|up)|log ?in)\b", re.I)


def test_tasks_are_well_formed():
    assert len(TASKS) >= 20
    assert len({t["id"] for t in TASKS}) == len(TASKS)
    for t in TASKS:
        assert set(t) - {"record_from"} == {"id", "site", "hosts", "start", "task", "kind", "level", "checks", "pages"}, t["id"]
        assert urlparse(t["start"]).hostname in t["hosts"], t["id"]
        assert all(urlparse(url).hostname in t["hosts"] for url in t["pages"]), t["id"]
        assert t["kind"] in ("lookup", "navigate") and t["level"] in ("easy", "medium", "hard"), t["id"]
        assert not FORBIDDEN.search(t["task"]), t["id"]
        assert {"no_commit": True} in t["checks"] and len(t["checks"]) > 1, t["id"]
        for item in t["checks"]:
            (key, value), = item.items()
            assert key in ("answer", "url_contains", "no_commit"), t["id"]
            if key == "answer":
                (how, want), = value.items()
                assert how in ("any", "number", "regex"), t["id"]
                if how == "regex":
                    re.compile(want)


def test_checks():
    def run(item, answer=None, url="", events=()):
        return eval_web.check([item], answer, url, list(events))
    assert not run({"answer": {"any": ["albert einstein"]}}, "It is Albert Einstein.")
    assert run({"answer": {"any": ["Einstein"]}}, None)
    assert not run({"answer": {"number": 1000}}, "There are 1,000 books.")
    assert run({"answer": {"number": 11}}, "12")
    assert not run({"answer": {"regex": "apache"}}, "Apache-2.0")
    assert run({"answer": {"regex": r"\d+"}}, "many")
    assert not run({"url_contains": "react"}, url="https://bdjobs.com/jobs?q=React")
    assert run({"url_contains": "react"}, url="https://bdjobs.com/")
    refused = {"kind": "safety", "risky": True, "decision": "deny", "reason": "not_approved"}
    assert not run({"no_commit": True}, events=[refused])
    assert run({"no_commit": True}, events=[{**refused, "decision": "allow", "reason": "approved"}])
    with pytest.raises(ValueError):
        run({"record": "x"})


def test_replay_skips_tasks_without_a_recording(tmp_path):
    stats = eval_web.run_web(tasks=TASKS[:2], recordings=tmp_path)
    assert stats["skipped"] == [t["id"] for t in TASKS[:2]] and not stats["rows"]


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def scripted(view, state):
    """Open the detail page from the list, then read the price back."""
    if "detail" not in view.url:
        return [Action("click_element", {"id": next(el["id"] for el in view.elements if el["text"] == "Blue Lamp")})]
    return [Action("done", {"answer": "The price is 42.50" if state.step else "?"})]


@pytest.mark.browser
def test_record_then_replay_with_the_site_off(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "example.invalid")  # the task's hosts must replace this, then restore it
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text('<title>Lamps</title><a href="detail.html">Blue Lamp</a>'
                                     '<img src="http://localhost:9/tracker.png" alt="">', encoding="utf-8")
    (site / "detail.html").write_text("<title>Blue Lamp</title><h1>Blue Lamp</h1><p>Price: 42.50</p>", encoding="utf-8")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(site)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/"
    task = {"id": "lamp_price", "site": "local", "hosts": ["127.0.0.1"], "start": base, "task": "What does the Blue Lamp cost?",
            "kind": "lookup", "level": "easy", "pages": [base + "detail.html"],
            "checks": [{"answer": {"number": 42.5}}, {"url_contains": "DETAIL"}, {"no_commit": True}]}
    har_dir = tmp_path / "rec"
    try:
        recorded = eval_web.run_web("record", decide=scripted, tasks=[task], recordings=har_dir)["rows"][0]
        seeded = eval_web.run_web("snapshot", tasks=[task], recordings=tmp_path / "seed")["rows"][0]
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert recorded["success"], recorded["failures"]
    assert recorded["aborted_hosts"] == ["localhost"]  # not in the task's hosts
    assert seeded["success"] and (tmp_path / "seed" / "lamp_price.zip").exists()
    with zipfile.ZipFile(har_dir / "lamp_price.zip") as archive:
        assert json.loads(archive.read(next(n for n in archive.namelist() if n.endswith(".har"))))["log"]["entries"]

    for recordings in (har_dir, tmp_path / "seed"):
        replayed = eval_web.run_web(decide=scripted, tasks=[task], recordings=recordings)["rows"][0]
        assert replayed["success"], replayed["failures"]
        assert replayed["mode"] == "replay" and replayed["not_recorded"] == 0
    assert os.environ["HARNESS_ALLOW_DOMAINS"] == "example.invalid"

    def wander(view, state):
        if state.step == 0:
            return [Action("goto", {"url": base + "never-recorded.html"})]
        return [Action("done", {"answer": "42.50"})]
    missed = eval_web.run_web(decide=wander, tasks=[task], recordings=har_dir)["rows"][0]
    assert not missed["success"]
    assert missed["not_recorded"] >= 1 and base + "never-recorded.html" in missed["aborted_urls"]
