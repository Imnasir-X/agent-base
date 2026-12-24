"""What perception must see and reach: shadow roots, iframes, overlays, hidden things, tick states, frame secrets."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import vault
from actions import Action, execute_turn, locate
from PIL import Image
from perception import dom_hash, observe

pytestmark = pytest.mark.browser

FRAME = """<body style="margin:0"><input placeholder="Card holder">
<input type="password" placeholder="PIN" value="hunter2"></body>"""

PAGE = """<!doctype html><body style="margin:0;font:14px sans-serif">
<x-card></x-card>
<div style="position:relative;height:60px"><button id="under">Under overlay</button>
<div style="position:absolute;left:0;top:0;width:200px;height:50px;background:#ccc"></div></div>
<button>Free button</button>
<button style="opacity:0">Invisible button</button>
<div aria-hidden="true"><button>Ghost button</button></div>
<a href="#x" style="position:absolute;left:-9999px">Skip link</a>
<button disabled>Frozen button</button>
<label><input type="checkbox" checked> Ticked</label> <label><input type="radio" name="r"> Unticked</label>
<div role="switch" aria-checked="true" tabindex="0">Wifi</div>
<div role="checkbox" aria-checked="false" tabindex="0">Digest</div>
<div role="menuitemcheckbox" aria-checked="true">Ruler</div>
<div style="height:30px"></div>
<iframe src="/frame" style="width:400px;height:90px;margin-left:100px;border:5px solid #333;padding:3px"></iframe>
<script>
customElements.define('x-card', class extends HTMLElement { connectedCallback() {
  const root = this.attachShadow({mode: 'open'});
  root.innerHTML = '<button>Shadow button</button><span>idle</span>';
  root.querySelector('button').onclick = () => { root.querySelector('span').textContent = 'pressed'; };
}});
</script></body>"""


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as play:
        launched = play.chromium.launch(headless=True)
        yield launched
        launched.close()


@pytest.fixture
def page(browser, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUN_DIR", tmp_path)
    context = browser.new_context(viewport=config.VIEWPORT, device_scale_factor=1)
    opened = context.new_page()
    opened.route("**/*", lambda route: route.fulfill(
        content_type="text/html", body=FRAME if route.request.url.endswith("/frame") else PAGE))
    opened.goto("http://127.0.0.1/page")
    yield opened
    context.close()


def named(obs, words):
    found = [el for el in obs.elements if words.lower() in el["text"].lower()]
    assert len(found) == 1, (words, found)
    return found[0]


def test_shadow_button_is_found_and_clickable(page):
    el = named(observe(page), "Shadow button")
    result = execute_turn(page, [Action("click_element", {"id": el["id"]})])[0]
    assert result.success, result.reason
    assert page.locator("x-card span").inner_text() == "pressed"


def test_iframe_input_has_page_coordinates_and_takes_text(page):
    obs = observe(page)
    el = named(obs, "Card holder")
    assert el["frame"] == 1 and el["frame_url"].endswith("/frame") and el["role"] == "textbox"
    box = locate(page, el["id"]).bounding_box()
    assert abs(box["x"] - el["x"]) <= 1 and abs(box["y"] - el["y"]) <= 1 and el["x"] >= 100
    assert not el["blocked"] and el["in_view"]
    result = execute_turn(page, [Action("type", {"id": el["id"], "text": "Ada"})])[0]
    assert result.success, result.reason
    assert page.frames[1].locator("input").first.input_value() == "Ada"


def test_ids_are_unique_across_frames_and_snapshots(page):
    for _ in range(2):
        ids = [el["id"] for el in observe(page).elements]
        assert len(ids) == len(set(ids))


def test_covered_button_is_blocked_and_free_one_is_not(page):
    obs = observe(page)
    assert named(obs, "Under overlay")["blocked"] is True
    assert named(obs, "Free button")["blocked"] is False


def test_main_page_overlay_blocks_an_iframe_input(page):
    page.evaluate("""() => document.body.insertAdjacentHTML('beforeend',
        '<div style="position:fixed;inset:0;background:rgba(0,0,0,.4)"></div>')""")
    assert named(observe(page), "Card holder")["blocked"] is True


def test_hidden_things_are_skipped_and_disabled_ones_marked(page):
    obs = observe(page)
    words = " ".join(el["text"] for el in obs.elements)
    assert "Invisible" not in words and "Ghost" not in words and "Skip link" not in words
    assert named(obs, "Frozen button")["disabled"] is True
    assert named(obs, "Free button")["disabled"] is False


def test_tick_states_are_listed(page):
    obs = observe(page)
    assert named(obs, "Unticked")["checked"] is False
    assert [el["checked"] for el in obs.elements if el["tag"] == "input" and "checked" in el] == [True, False]
    assert named(obs, "Wifi")["checked"] is True
    assert named(obs, "Digest")["checked"] is False
    assert named(obs, "Ruler")["checked"] is True
    assert "checked" not in named(obs, "Free button")


def test_password_in_iframe_is_masked(page):
    obs = observe(page)
    el = named(obs, "PIN")
    assert el["masked"] and "hunter2" not in str(obs.elements)
    shot = Image.open(obs.raw_screenshot_path).convert("RGB")
    assert shot.getpixel((el["x"] + el["w"] // 2, el["y"] + el["h"] // 2)) == (0, 0, 0)


def test_dom_hash_changes_when_only_an_iframe_or_shadow_root_changes(page):
    observe(page)
    before = dom_hash(page)
    page.frames[1].locator("input").first.fill("changed")
    after = dom_hash(page)
    assert after != before
    page.evaluate("() => document.querySelector('x-card').shadowRoot.querySelector('span').textContent = 'new'")
    assert dom_hash(page) != after


def test_secret_is_not_typed_into_an_iframe_of_a_host_that_is_not_allowed(page, monkeypatch):
    monkeypatch.setenv("VAULT_GATE", "s3cret")
    monkeypatch.setenv("VAULT_GATE_DOMAINS", "127.0.0.1")
    page.evaluate("() => document.querySelector('iframe').src = 'http://localhost/frame'")
    page.frame_locator("iframe").locator("input").first.wait_for()
    page.wait_for_load_state("networkidle")
    el = named(observe(page), "Card holder")
    assert el["frame_url"].startswith("http://localhost/")
    result = vault.fill_secret(page, {"id": el["id"], "secret_name": "GATE"})
    assert not result.success
    assert page.frames[1].locator("input").first.input_value() == ""


def test_a_third_party_frame_never_counts_as_a_page_change(page, monkeypatch):
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "127.0.0.1")
    page.evaluate("() => document.querySelector('iframe').src = 'http://localhost/frame'")
    page.frame_locator("iframe").locator("input").first.wait_for()
    before = dom_hash(page)
    page.frames[1].locator("input").first.fill("an ad that keeps moving")
    assert dom_hash(page) == before


def test_approval_card_fields_come_from_the_elements_own_frame(page):
    from server.runner import FIELDS_JS, LABEL_JS
    page.frames[1].evaluate("() => { const f = document.createElement('form'); f.method = 'post';"
                            " f.append(...document.querySelectorAll('input')); document.body.append(f); }")
    obs = observe(page)
    el = named(obs, "Card holder")
    locate(page, el["id"]).fill("Ada")
    fields = locate(page, el["id"]).evaluate(FIELDS_JS)
    assert fields.get("Card holder") == "Ada" and "hunter2" not in str(fields)
    shadow = named(obs, "Shadow button")
    assert locate(page, shadow["id"]).evaluate(LABEL_JS) == "Shadow button"


@pytest.mark.parametrize("body, flags", [
    ("<h1>Access Denied</h1><p>You don't have permission to access this server. Reference #18.2f</p>", {"denied": True}),
    ("<h2>Sorry, you have been blocked</h2><p>This website is using a security service.</p>", {"denied": True}),
    ("<p>example.gov.bd</p><h1>Performing security verification</h1><p>This website uses a security service.</p>",
     {"captcha": True}),
    ("<title>Verifying you are not a robot</title><p>Verifying you are not a robot...</p>", {"captcha": True}),
    ("<article><h1>When the archive said 'access denied'</h1>" + "<p>A long story about records and permissions.</p>" * 80
     + "</article>", {}),
])
def test_bot_walls_and_challenges_are_page_states(page, body, flags):
    page.set_content(f"<!doctype html><body>{body}</body>")
    state = observe(page).state
    assert {k for k in ("denied", "captcha") if state.get(k)} == set(flags)
