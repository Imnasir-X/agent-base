"""Login and CAPTCHA handoff: when the harness asks the person, when it does not, and how the run resumes."""
import os
from types import SimpleNamespace

import pytest

import config
import episode as episodes
import handoff_rules
import logger
import runtime
import vault
from actions import Action
from events import EventLog
from settings import Settings
from state import TaskState
from test_server_browser import world  # noqa: F401  (the runner fixture)

URL = "https://shop.example.com/login"


@pytest.fixture(autouse=True)
def no_stored_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "config", SimpleNamespace(ROOT=tmp_path))  # no secrets.json but the one a test writes
    for name in [key for key in os.environ if key.startswith("VAULT_")]:
        monkeypatch.delenv(name)


def snap(url=URL, **flags):
    return SimpleNamespace(url=url, state=flags, raw_screenshot_path="")


def new_episode(tmp_path):
    return episodes.start(TaskState.new("Read my orders"), Settings(), EventLog(tmp_path / "log.jsonl"))


def test_captcha_and_login_ask(tmp_path):
    state = new_episode(tmp_path).state
    captcha = handoff_rules.needed(snap(captcha=True), state)
    assert captcha["blocker"] == "captcha" and "solve the CAPTCHA" in captcha["question"]
    login = handoff_rules.needed(snap(login=True), state)
    assert login["blocker"] == "login" and login["question"].startswith("Please log in to shop.example.com ")
    assert handoff_rules.needed(snap(modal=True), state) is None


def test_a_stored_secret_for_the_host_means_no_ask(tmp_path, monkeypatch):
    state = new_episode(tmp_path).state
    monkeypatch.setenv("VAULT_SHOP", "zz-secret")
    monkeypatch.setenv("VAULT_SHOP_DOMAINS", "other.example.com")
    assert handoff_rules.needed(snap(login=True), state) is not None
    monkeypatch.setenv("VAULT_SHOP_DOMAINS", "shop.example.com")
    assert handoff_rules.needed(snap(login=True), state) is None
    monkeypatch.delenv("VAULT_SHOP")
    (tmp_path / "secrets.json").write_text('{"PW": {"value": "zz-file", "domains": ["shop.example.com"]}}', encoding="utf-8")
    assert handoff_rules.needed(snap(login=True), state) is None


@pytest.mark.parametrize("replies, asks", [(["done"], 1), (["skip"], 1), (["Done."], 1), (["one moment please", "nearly there now"], 2)])
def test_repeat_rule(tmp_path, replies, asks):
    episode = new_episode(tmp_path)
    episode.move(episodes.RUNNING)
    said = iter(replies)
    for _ in range(4):  # the page keeps showing the CAPTCHA
        handoff_rules.hand_over(episode, snap(captcha=True), lambda actions, page: next(said))
    assert sum(e.kind == "handoff" for e in episode.log.events) == asks
    assert not episode.state.completed  # a handoff is not progress on the task
    assert handoff_rules.needed(snap("https://shop.example.com/other", captcha=True), episode.state)


def test_done_and_skip_are_not_held_as_secrets():
    logger.remember("done")
    logger.remember("Skip")
    assert logger.scrub("step_done Skip") == "step_done Skip"


@pytest.fixture
def fixtures_url():
    from eval_runner import serve
    httpd = serve()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


@pytest.mark.browser
def test_the_question_comes_before_any_policy_call(tmp_path, monkeypatch, fixtures_url):
    from playwright.sync_api import sync_playwright
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    order = []

    def answerer(actions, observation):
        order.append(actions[0].params["question"])
        return "done"

    def policy(view, state):
        order.append("policy")
        assert view.state["login"]
        return [Action("done", {})]

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport=config.VIEWPORT)
        page.goto(f"{fixtures_url}/login.html")
        episode = new_episode(tmp_path)
        result = runtime.run(episode, page, policy, None, answerer)
        browser.close()
    assert order == ["Please log in to 127.0.0.1 in the browser, then reply done.", "policy"]
    assert result["status"] == episodes.COMPLETED and result["num_turns"] == 1
    handoff = episode.log.last("handoff")
    assert handoff.data["blocker"] == "login" and handoff.data["host"] == "127.0.0.1"


@pytest.mark.browser
def test_the_app_gets_a_question_and_its_answer_resumes(world, fixtures_url):  # noqa: F811
    _, hub, inbox, make = world
    runner = make(lambda view, state: [Action("done", {"answer": "Looked."})])
    record = hub.create("Read my orders", f"{fixtures_url}/login.html")
    runner.submit(record)
    seen = inbox.until("question")
    assert "screenshot" in [m["type"] for m in seen]
    question = seen[-1]
    assert question["text"].startswith("Please log in to 127.0.0.1")
    runner.command({"type": "answer", "task_id": record.id, "question_id": question["id"], "text": "done"})
    assert inbox.until("done")[-1]["result"] == "Looked."



def test_a_held_answer_never_breaks_a_screenshot_path():
    import config
    import logger
    logger.remember("4419")
    shot = str(config.RUN_DIR / "1766574419_raw.png")
    out = logger.scrub({"raw": shot, "som": shot, "answer": "4419", "note": "code 4419", "raw_text": shot})
    assert out["raw"] == out["som"] == shot  # our own paths, made from the clock
    assert out["answer"] == "***" and out["note"] == "code ***" and "4419" not in out["raw_text"]


def test_a_bot_wall_is_handed_to_the_person(tmp_path):
    state = new_episode(tmp_path).state
    denied = handoff_rules.needed(snap("https://www.bank.example.bd/", denied=True), state)
    assert denied["blocker"] == "denied" and "www.bank.example.bd refused the agent's browser" in denied["question"]
