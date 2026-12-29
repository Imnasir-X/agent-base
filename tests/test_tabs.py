"""New tabs in Chromium (browser_tabs.py), on local pages with words nobody can guess."""
import secrets
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import episode as episodes
import runtime
from actions import Action, execute_turn
from approver import is_risky
from browser_tabs import Tabs
from events import EventLog
from local_site import Site
from perception import observe
from server.runner import Translator
from settings import Settings
from state import TaskState

pytest.importorskip("playwright")
WORD = {name: "w" + secrets.token_hex(4) for name in ("next", "posted", "slow", "pop")}
KEYS = "<script>document.addEventListener('keydown', e => document.body.dataset.keys = (document.body.dataset.keys || '') + e.key)</script>"


@pytest.fixture(scope="module")
def world():
    from playwright.sync_api import sync_playwright
    site = Site()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield site, browser
        browser.close()
    site.stop()


@pytest.fixture
def tab(world, monkeypatch):
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "127.0.0.1")  # "localhost" is then a site off the list
    site, browser = world
    site.seen.clear()
    site.delay = {"/slow": 1.0}
    site.pages = {
        "/": f"""<a href="/next" target="_blank">Open next</a>
          <button onclick="window.open('/next')">Window</button>
          <form method="post" action="/posted" target="_blank"><input type="hidden" name="word" value="{WORD['posted']}">
            <button type="submit">Send it</button></form>
          <a href="{site.url('/next', 'localhost')}" target="_blank">Elsewhere</a>
          <a href="/slow" target="_blank">Slow link</a> <button onclick="window.open('/slow')">Slow window</button>
          <button onclick="window.open('/pop')">Sign in</button>""" + KEYS,
        "/next": f"<p>{WORD['next']}</p><a href='/posted'>More</a>",
        "/posted": "<p>Got {word}</p>",
        "/slow": f"<p>{WORD['slow']}</p>",
        "/pop": f"<p>{WORD['pop']}</p><button onclick='window.close()'>Allow</button>" + KEYS,
    }
    context = browser.new_context()
    page = Tabs(context.new_page())
    page.goto(site.url("/"))
    yield site, context, page
    context.close()


def _click(page, label):
    snap = observe(page)
    element = next(el for el in snap.elements if el["text"] == label)
    return execute_turn(page, [Action("click_element", {"id": element["id"]})])[0]


@pytest.mark.parametrize("label, word", [("Open next", "next"), ("Window", "next"), ("Send it", "posted"),
                                         ("Slow link", "slow"), ("Slow window", "slow")])
def test_a_new_tab_is_followed(tab, label, word):
    _, _, page = tab
    result = _click(page, label)
    assert result.success and result.reason.startswith("new_tab: now on ") and page.url in result.reason
    assert WORD[word] in observe(page).text


def test_an_off_list_tab_is_closed_and_the_task_goes_on(tab):
    site, context, page = tab
    result = _click(page, "Elsewhere")
    assert not result.success and result.reason == "new_tab_blocked:localhost is not an allowed site"
    assert page.url == site.url("/") and len(context.pages) == 1
    assert _click(page, "Open next").success and WORD["next"] in observe(page).text


def test_a_popup_that_closes_itself_returns_to_its_opener(tab):
    site, _, page = tab
    assert _click(page, "Sign in").success and WORD["pop"] in observe(page).text
    result = _click(page, "Allow")
    assert result.success and result.reason == f"tab_closed: back on {site.url('/')}"
    assert "Sign in" in observe(page).text


def test_a_tab_that_closes_between_steps_is_left_at_the_next_look(tab):
    site, _, page = tab
    _click(page, "Sign in")
    page.evaluate("() => setTimeout(() => window.close(), 0)")
    assert observe(page).url == site.url("/")


def test_back_closes_the_new_tab_and_returns(tab):
    site, context, page = tab
    _click(page, "Open next")
    result = execute_turn(page, [Action("back", {})])[0]
    assert result.success and page.url == site.url("/") and len(context.pages) == 1


def test_headers_and_routes_reach_the_first_request_of_a_new_tab(tab):
    site, context, page = tab
    routed = []
    page.set_extra_http_headers({"X-Actor": "agent"})
    page.route("**/*", lambda route: (routed.append(route.request.url), route.continue_()))
    _click(page, "Send it")
    posted = [seen for seen in site.seen if seen[1] == "/posted"]
    assert posted[0][2].get("X-Actor") == "agent" and site.url("/posted") in routed
    page.goto(site.url("/slow"))
    assert site.seen[-1][2].get("X-Actor") == "agent" and routed[-1] == site.url("/slow")
    page.close()
    assert not context.pages
    fresh = context.new_page()  # the context outlives the task: nothing of it is left behind
    count = len(routed)
    fresh.goto(site.url("/next"))
    assert "X-Actor" not in site.seen[-1][2] and len(routed) == count


def test_a_popup_queued_before_an_approved_key_press_never_gets_the_key(tab):
    _, context, page = tab
    opener = context.pages[0]
    page.evaluate("() => { window.open('/pop') }")
    for _ in range(30):
        if page._queued:
            break
        page.wait_for_timeout(100)
    popup = page._queued[0][0]
    popup.wait_for_load_state()
    assert page.url == opener.url  # queued, not switched
    result = execute_turn(page, [Action("key", {"key": "Enter"})])[0]
    assert opener.evaluate("() => document.body.dataset.keys") == "Enter"
    assert popup.evaluate("() => document.body.dataset.keys || ''") == ""
    assert result.reason.startswith("new_tab: ") and page.url == popup.url


def test_a_plain_page_is_left_alone(world):
    site, browser = world
    site.pages = {"/": "<button>Nothing</button>"}
    page = browser.new_page()
    page.goto(site.url("/"))
    assert not _click(page, "Nothing").reason.startswith("new_tab")
    page.close()


def test_an_approval_card_for_a_new_tab_shows_that_tabs_label(tab, tmp_path):
    """The server's Translator holds the stand-in: the label on the card must be read from the tab that is current."""
    site, _, page = tab
    site.pages["/"] = "<a href='/next' target='_blank'>Open next</a>"
    site.pages["/next"] = f"<button>Delete {WORD['next']}</button>"  # the same element id as the link in the old tab
    sent = []
    hub = SimpleNamespace(get=lambda ident: SimpleNamespace(read_only=False), publish=sent.append)
    log = EventLog(tmp_path / "episode.jsonl")
    log.subscribe(Translator(hub, "t1", page, {}))
    episode = episodes.start(TaskState.new(f"Open next and delete {WORD['next']}", "t"), Settings.from_env(4), log)
    runtime.run(episode, page, lambda view, state: [Action("click_element", {"id": view.elements[0]["id"]})],
                lambda actions, snapshot: None if is_risky(actions, snapshot) else True)
    card = next(message for message in sent if message["type"] == "approval")
    assert card["action"] == f"Delete {WORD['next']}" and card["url"] == site.url("/next")
