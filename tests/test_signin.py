"""A login the person saved for a site signs in there without asking again, and nothing else does."""
import copy
from types import SimpleNamespace

import pytest

import handoff_rules
import signin
from actions import Action
from loop_rig import act, browser, click, rig  # noqa: F401

SITE = "form.test"
ONE = ("<title>Shop</title><form method=post action=/in><input name=user aria-label=User><input type=password name=pw aria-label=Password>"
       "<button>Log in</button></form>")


@pytest.fixture
def saved(monkeypatch):
    for name, value in (("SHOP_USER", "me@shop.test"), ("SHOP_PASSWORD", "s3cret-word")):
        monkeypatch.setenv(f"VAULT_{name}", value)
        monkeypatch.setenv(f"VAULT_{name}_DOMAINS", SITE)


def user(**more):
    return {"id": 1, "tag": "input", "label": "User", "in_form": True, "form_no": 1, "masked": True, **more}


def page(*more, button=None, url=f"https://{SITE}/login"):
    press = {"id": 3, "tag": "button", "text": "Log in", "submit": True, "in_form": True, "form_no": 1, "finder": {"get": False, "to": SITE}}
    password = {"id": 2, "tag": "input", "label": "Password", "in_form": True, "form_no": 1, "masked": True, "empty": False}
    return SimpleNamespace(url=url, elements=[user(), password, {**press, **(button or {})}, *more])


FILLED = [{"type": "fill_secret", "params": {"id": 1, "secret_name": "SHOP_USER"}}, {"type": "fill_secret", "params": {"id": 2, "secret_name": "SHOP_PASSWORD"}}]
PRESS = [Action("click_element", {"id": 3})]


def state(completed=FILLED, commits=()):
    return SimpleNamespace(completed=copy.deepcopy(list(completed)), commits=list(commits))


def test_only_the_own_login_on_its_own_site(saved):
    assert signin.own(PRESS, page(), state())
    skill = [Action("composite", {"name": "login", "params": {"user_id": 1, "user_secret": "SHOP_USER", "pass_id": 2, "pass_secret": "SHOP_PASSWORD", "submit_id": 3}})]
    assert signin.own(skill, page(), state([]))


@pytest.mark.parametrize("what", ["other site", "sends elsewhere", "in the address", "typed name", "typed password", "sign up", "new password",
                                  "a code beside it", "pay", "allow", "flagged", "a frame", "second try", "third page", "filled before a press"])
def test_everything_else_is_asked(saved, what):
    snap, now = page(), state()
    code = {"id": 4, "tag": "input", "label": "Code", "in_form": True, "form_no": 1}
    tried = {"press": "Log in", "page": f"https://{SITE}/login?x=1", "item": "", "after": 1}
    if what == "other site": snap = page(url="https://evil.test/login")  # noqa: E701
    if what == "sends elsewhere": snap = page(button={"finder": {"get": False, "to": "evil.test"}})  # noqa: E701
    if what == "in the address": snap = page(button={"finder": {"get": True, "to": SITE}})  # noqa: E701
    if what == "typed name": snap.elements[0], now = user(masked=False, value="someone"), state(FILLED[1:])  # noqa: E701
    if what == "typed password": now = state(FILLED[:1])  # noqa: E701
    if what == "sign up": snap = page(button={"text": "Create account"})  # noqa: E701
    if what == "new password": snap = page({**code, "masked": True, "empty": True})  # noqa: E701
    if what == "a code beside it": snap = page({**code, "value": "123456"})  # noqa: E701
    if what == "pay": snap = page(button={"text": "Continue and pay"})  # noqa: E701
    if what == "allow": snap = page(button={"text": "Allow access"})  # noqa: E701
    if what == "flagged": snap = page(button={"requires_approval": True})  # noqa: E701
    if what == "a frame": snap = page(button={"frame": 1})  # noqa: E701
    if what == "second try": now = state(commits=[tried])  # noqa: E701
    if what == "third page": now = state(commits=[{**tried, "page": f"https://{SITE}/{n}"} for n in "ab"])  # noqa: E701
    if what == "filled before a press": now = state([*FILLED, {"type": "click_element", "params": {"id": 9}}])  # noqa: E701
    assert not signin.own(PRESS, snap, now)


def test_without_a_saved_login_it_is_asked():
    assert not signin.own(PRESS, page(), state())


def test_a_user_name_page_first_brings_the_login_card(rig, saved, monkeypatch):  # noqa: F811
    first = "<title>Sign in - Accounts</title><h1>Sign in</h1><form method=post><input type=email autocomplete=username aria-label=Email><button>Next</button></form>"
    seen = rig(first).views
    monkeypatch.delenv("VAULT_SHOP_USER_DOMAINS")
    monkeypatch.delenv("VAULT_SHOP_PASSWORD_DOMAINS")
    asked = lambda html: "login|form.test/" in rig(html).episode.state.handoffs  # noqa: E731
    assert seen and asked(first)
    assert not asked("<title>News</title><h1>Today</h1><form><input type=email name=email aria-label=Email><button>Subscribe</button></form>")
    assert not asked("<title>Shop</title><h1>Shop</h1><h2>Sign in</h2><input name=q aria-label=Search>")


def test_the_loop_signs_in_twice_paged_without_a_question(saved, tmp_path, monkeypatch):
    """Through the app's own runner: two tasks, no card in either, and a sign-up with the same password still asks."""
    pytest.importorskip("fastapi")
    import config
    from server.hub import Hub
    from server.runner import RealRunner
    from test_server_browser import Inbox
    for name in ("RUN_DIR", "LOG_DIR"):
        (tmp_path / name).mkdir()
        monkeypatch.setattr(config, name, tmp_path / name)
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", SITE)
    pages = {"/": "<title>Sign in</title><h1>Sign in</h1><form method=post action=/pw><input type=email aria-label=Email name=e><button>Next</button></form>",
             "/pw": "<title>Welcome</title><form method=post action=/home><input type=password aria-label=Password name=p><button>Next</button></form>",
             "/home": "<h1>Hello Ada</h1>"}
    posts, turns = [], []

    def serve(route):
        path = "/" + route.request.url.split("/", 3)[-1]
        posts.extend([route.request.post_data] if route.request.method == "POST" else [])
        route.fulfill(content_type="text/html", body=pages[path])

    def context(playwright):
        made = playwright.chromium.launch().new_context(viewport=config.VIEWPORT)
        made.route("**/*", serve)
        return made
    script = [act("fill_secret", id="Email", secret_name="SHOP_USER"), click("Next"), act("fill_secret", id="Password", secret_name="SHOP_PASSWORD"),
              click("Next"), act("done", answer="Ada")]
    hub = Hub(tmp_path / "data")
    inbox = Inbox(hub)
    runner = RealRunner(hub, tmp_path / "data", policy=lambda view, state: [turns.pop(0)(view)], context_factory=context)
    try:
        for _ in range(2):
            turns[:] = script
            runner.submit(hub.create("Sign in and tell me my name", f"http://{SITE}/", files=[]))
            seen = inbox.until("done")
            assert not [m for m in seen if m["type"] in ("approval", "question")]
            assert any("Signing in to form.test with your saved login" in m.get("text", "") for m in seen)
            assert "s3cret-word" not in str(seen)
        assert posts == ["e=me%40shop.test", "p=s3cret-word"] * 2
        pages["/"] = "<title>Join</title><form method=post action=/home><input type=password aria-label=Password name=p><button>Create account</button></form>"
        turns[:] = [act("fill_secret", id="Password", secret_name="SHOP_PASSWORD"), click("Create account")]
        runner.submit(hub.create("Create an account", f"http://{SITE}/", files=[]))
        assert inbox.until("approval")[-1]["action"] == "Create account"
    finally:
        runner.close()


def test_the_harness_does_not_ask_for_a_login_it_has(saved):
    wall = SimpleNamespace(state={"login": True}, url=f"https://{SITE}/login")
    assert handoff_rules.needed(wall, SimpleNamespace(handoffs={})) is None
