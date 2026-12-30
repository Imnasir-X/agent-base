"""Drive the real loop over a page given as a string, in Chromium. Used by the test_deep_*.py files.

    rig(html, turns, task=..., pages={url: html}, before=fn(page, view), answer=True) -> Ran(episode, cards, sent, views, page)
turns are functions of the view (click("Send"), act("type", id="Name", text="x")); done follows when they run out.
"""
from collections import namedtuple

import pytest

import browser_tabs
import config
import episode as episodes
import runtime
from actions import Action
from approver import is_risky
from events import EventLog
from settings import Settings
from state import TaskState
from test_form_batch import browser  # noqa: F401  (fixture)

HOST = "http://form.test"
Ran = namedtuple("Ran", "episode cards sent views page")


def find(view, words: str) -> int:
    return next(e["id"] for e in view.elements if words.lower() in f"{e.get('text') or ''} {e.get('label') or ''}".lower())


def click(words):
    return lambda view: Action("click_element", {"id": find(view, words)})


def act(kind, **params):
    return lambda view: Action(kind, {**params, **({"id": find(view, params["id"])} if isinstance(params.get("id"), str) else {})})


@pytest.fixture
def rig(browser, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "form.test")
    opened = []

    def run(html, turns=(), task="Look at the page", pages=None, before=None, answer=True, steps=8, folder=None, slow=None):
        sent, views, cards, left = [], [], [], list(turns)

        def serve(route):
            request = route.request
            path = "/" + request.url.split("/", 3)[-1].split("?")[0]
            sent.append((request.method, path, request.post_data))
            body = (pages or {}).get(path, html if path == "/" else "<h1>ok</h1>")
            if slow and path in slow:
                raw.wait_for_timeout(slow[path])
            if isinstance(body, tuple):  # (file name, bytes)
                return route.fulfill(body=body[1], headers={"Content-Disposition": f'attachment; filename="{body[0]}"'})
            route.fulfill(content_type="text/html; charset=utf-8", body=body)
        raw = browser.new_page(viewport=config.VIEWPORT)
        raw.context.route("**/*", serve)
        page = browser_tabs.Tabs(raw, folder)
        opened.append((raw.context, page))
        page.goto(HOST + "/")
        sent.clear()

        def policy(view, state):
            views.append(view)
            if before:
                before(page, view)
            return [left.pop(0)(view)] if left else [Action("done", {})]

        def owner(actions, snap):
            if not is_risky(actions, snap):
                return True
            cards.append(actions[0])
            return answer
        episode = episodes.start(TaskState.new(task, "t"), Settings(max_steps=steps, ceiling=steps), EventLog())
        runtime.run(episode, page, policy, owner)
        return Ran(episode, cards, sent, views, page)
    yield run
    for context, page in opened:
        context.unroute("**/*")
        page.close()
