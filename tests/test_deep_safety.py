"""Found by testing the harness hard: presses that did something with no card, and cards that said too little."""
import pytest

import context_builder
import logger
from actions import Action
from fresh import sign
from human import pending_request
from loop_rig import act, browser, click, rig  # noqa: F401  (fixtures)
from server.card_js import FIELDS_JS, GOES_TO_JS

POST = "fetch('/api',{method:'POST',body:'x'})"
FORM = '<form id=f method=post action=/apply><input name=n value=v aria-label=Name>{}</form>'
ACTS = {
    "Send!": f'<button onclick="{POST}">Send!</button>',
    "Post comment": f'<button onclick="{POST}">Post comment</button>',
    "Post": f'<button aria-label="Post" onclick="{POST}">Post</button>',
    "পাঠান": f'<button onclick="{POST}">পাঠান</button>',
    "Enviar": f'<button onclick="{POST}">Enviar</button>',
    "Continue": FORM.format('<a href="#" onclick="f.submit();return false">Continue</a>'),
    "Proceed": FORM.format('<a href="javascript:f.submit()">Proceed</a>'),
    "Next": FORM.format('<button type=button onclick="f.submit()">Next</button>'),
    "Remember": FORM.format('<label for=c>Remember</label><input id=c type=checkbox onchange="f.submit()">'),
    "Go": '<a href="/account/delete?id=5" aria-label="Go" style="display:block;width:40px;height:40px">&#8250;</a>',
}


@pytest.mark.parametrize("words", ACTS)
def test_a_press_that_does_something_asks_first(rig, words):  # noqa: F811
    ran = rig(ACTS[words], [click(words)], task="Send it, post it, and delete it", answer=False)
    assert len(ran.cards) == 1 and not [s for s in ran.sent if s[0] == "POST" or "delete" in s[1]]


@pytest.mark.parametrize("key", ["\n", "NumpadEnter", "Shift+Enter", "Control+Enter", "Space"])
def test_every_key_that_presses_asks_first(rig, key):  # noqa: F811
    ran = rig(FORM.format("<button>Send</button>").replace("aria-label=Name", "aria-label=Name autofocus"),
              [act("key", key=key)], task="Send it", answer=False)
    assert len(ran.cards) == 1 and not ran.sent


@pytest.mark.parametrize("html, words", [
    ('<a href="/post-office">Post office hours</a>', "Post office"), ('<button>Show filters</button>', "Show filters"),
    ('<button>Next page</button>', "Next page"), ('<button>Accept cookies</button>', "Accept cookies"),
    ('<form><input name=q aria-label=Search><button>Search</button></form>', "Search")])
def test_ordinary_steps_get_no_new_card(html, words, rig):  # noqa: F811
    assert rig(html, [click(words)]).cards == []


def test_a_button_that_changed_while_the_model_was_thinking_is_not_pressed(rig):  # noqa: F811
    html = f'<button id=b onclick="{POST}">Next</button>'
    turned = []

    def swap(page, view):
        if not turned:
            turned.append(page.evaluate("b.innerText = 'Pay $500 now'"))
    ran = rig(html, [click("Next")], before=swap, task="Pay the bill")
    assert not ran.sent and "page_changed" in ran.episode.state.failures[0]["reason"]


def test_a_row_that_moved_up_is_not_opened_instead(rig):  # noqa: F811
    html = '<a id=a href="/ann">Ann: lunch?</a>'
    ran = rig(html, [click("Ann")], before=lambda page, view: page.evaluate("a && (a.innerText = 'Bob: invoice', a.href = '/bob')"))
    assert not ran.sent


def test_a_number_that_ticks_in_a_label_does_not_stop_the_click(rig):  # noqa: F811
    ran = rig('<button id=b onclick="document.title=1;b.after(1)">Inbox (3)</button>', [click("Inbox")],
              before=lambda page, view: page.evaluate("b.innerText = 'Inbox (4)'"))
    assert ran.episode.state.completed[0]["type"] == "click_element"


def test_the_approval_covers_every_value_also_in_a_frame_of_another_site(rig):  # noqa: F811
    frame = '<form method=post action=/pay><input id=a name=amount aria-label=Amount value=10><button>Pay now</button></form>'
    ran = rig('<h1>Pay</h1><iframe src="http://widget.test/w" width=500 height=300></iframe>', pages={"/w": frame})
    from perception import observe
    snap = observe(ran.page)
    press = [Action("click_element", {"id": next(e["id"] for e in snap.elements if e["text"] == "Pay now")})]
    before = sign(press, snap)
    ran.page.frames[1].evaluate("a.value = '9999'")
    assert sign(press, observe(ran.page)) != before
    assert pending_request(ran.episode) is None


def card(page, selector="button"):
    return page.locator(selector).first.evaluate(FIELDS_JS)


def test_the_card_shows_every_field(rig):  # noqa: F811
    page = rig('<form method=post action="http://elsewhere.test/x"><input aria-label=To value=boss@x.test><input aria-label=To value=me@x.test>'
               f'<textarea aria-label=Text>{"a" * 2500}</textarea><input type=hidden name=amount value=5000><button>Send</button></form>').page
    rows = card(page)
    assert rows["To"] == "boss@x.test" and rows["To (2)"] == "me@x.test"
    assert rows["Text"].endswith("(500 more characters)") and rows["amount (not shown on the page)"] == "5000"
    assert page.locator("button").evaluate(GOES_TO_JS) == "elsewhere.test"


def test_the_card_shows_a_chat_box_outside_any_form(rig):  # noqa: F811
    page = rig('<div><div contenteditable role=textbox aria-label=Message>Fire everyone</div><button>Send</button></div>').page
    assert card(page) == {"Message": "Fire everyone"}
    page = rig('<p><textarea aria-label=Message>Hello</textarea></p><button>Send</button>').page
    assert card(page) == {"Message": "Hello"}


@pytest.fixture
def clean_log(monkeypatch):
    monkeypatch.setattr(logger, "_HELD", [])
    monkeypatch.setattr(logger, "_SECRET", set())


@pytest.mark.parametrize("reply", ["the code is 482913", "482 913", "482913\n", "OTP: 482-913"])
def test_a_code_typed_without_its_words_stays_out_of_the_log(clean_log, reply):
    logger.remember(reply)
    assert "482913" not in logger.scrub("Typing '482913'")


def test_an_ordinary_number_in_an_answer_is_not_blanked(clean_log):
    logger.remember("Take order 1012 please")
    assert logger.scrub("order 1012 shipped") == "order 1012 shipped"


def test_a_password_the_page_shows_is_hidden_from_the_model(clean_log, rig):  # noqa: F811
    logger.remember_secret("hunter2 & Co")
    ran = rig('<input aria-label=Password value="hunter2 &amp; Co"><p>You typed hunter2 &amp; Co</p>')
    view = ran.views[0]
    assert "hunter2" not in str(view.elements) + view.text + view.summary and context_builder.hide_secrets("a") == "a"


def test_an_address_the_model_writes_cannot_carry_a_mail_address_out(rig):  # noqa: F811
    ran = rig("<h1>x</h1>", [act("goto", url="http://form.test/search?q=mum%40home.test")])
    assert not ran.sent and "private_query" in ran.episode.state.failures[0]["reason"]
