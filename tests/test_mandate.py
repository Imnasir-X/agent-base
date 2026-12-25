"""Mandates: dictated commits confirmed once, bound to exact text, never covering anything else."""
from types import SimpleNamespace

import mandate
import safety
from actions import Action

BREAD = "Fresh bread at 7am tomorrow"


def snap(button="Publish now", value=BREAD, extra=(), text="Page home", context=""):
    els = [{"id": 1, "tag": "textarea", "text": "Post text", "label": "Post text", "value": value, "in_form": True,
            "form_action": "/social/compose"},
           {"id": 2, "tag": "button", "text": button, "label": "", "submit": True, "in_form": True,
            "form_action": "/social/compose", "context": context}, *extra]
    return SimpleNamespace(elements=els, url="http://127.0.0.1/social/compose", title="Social", text=text)


def click(eid=2):
    return [Action("click_element", {"id": eid})]


def state(items, completed=()):
    return SimpleNamespace(mandate=items, completed=list(completed))


def test_parse_english_bangla_and_never_money_or_delete():
    items = mandate.parse(f"Post '{BREAD}' on the shop page and reply 'Thanks!' to Karim")
    assert [(i["kind"], i["content"], i["target"]) for i in items] == [("post", BREAD, "shop"), ("reply", "Thanks!", "Karim")]
    assert mandate.parse("Reply to Karim with: Received, thanks.")[0]["content"] == "Received, thanks."
    bangla = mandate.parse("রহিমকে উত্তর দিন “ধন্যবাদ”")
    assert bangla[0]["kind"] == "reply" and bangla[0]["content"] == "ধন্যবাদ"
    for task in ("Delete the post 'old sale'", "Pay 'INV-22' now", "Refund order 'A1'", "What is Karim's phone?"):
        assert mandate.parse(task) == []
    assert mandate.parse("Open Karim's email and reply 'Got it'")[0]["content"] == "Got it"


def test_quotes_that_name_an_email_or_post_are_not_dictated_text():
    assert mandate.parse("Forward the email 'Invoice INV-2291 for November' to finance@example.com.") == []
    reply = mandate.parse("Reply to the post 'Sale today' with: Thanks!")
    assert [(i["kind"], i["content"]) for i in reply] == [("reply", "Thanks!")]
    assert mandate.parse("Archive the email titled 'Lunch'") == []


def test_covers_only_the_exact_text_kind_button_and_count():
    items = mandate.parse(f"Post '{BREAD}' on the page")
    assert mandate.covers(items, click(), snap(), []) == [0]
    assert mandate.covers(items, click(), snap(value="  fresh bread at 7am tomorrow. "), []) == [0]
    assert mandate.covers(items, click(), snap(value="50% off everything!"), []) is None
    assert mandate.covers(items, click(), snap(button="Schedule"), []) is None
    assert mandate.covers([dict(items[0], used=1)], click(), snap(), []) is None
    assert mandate.covers(items, click(1), snap(), []) is None  # a text field is never the commit
    assert mandate.covers(items, [Action("key", {"id": 1, "key": "Enter"})], snap(), []) is None
    assert mandate.covers(items, click(9), snap(), []) is None  # not on the snapshot: fail closed
    assert mandate.covers(items, click(), snap(context="Delete post?"), []) is None
    assert mandate.covers(items, click() + click(), snap(), []) is None  # two commits, one use
    assert mandate.covers(items, click(), snap(value=""), [BREAD]) == [0]  # the typed text when the field hides it


def test_a_named_target_must_be_on_the_page():
    items = mandate.parse("Reply 'Thanks!' to Karim")
    reply = snap(button="Send", value="Thanks!", text="Re: invoice from Karim Rahman")
    assert mandate.covers(items, click(), reply, []) == [0]
    assert mandate.covers(items, click(), snap(button="Send", value="Thanks!", text="Re: lunch with Nila"), []) is None


def test_safety_allows_a_mandated_commit_and_asks_otherwise():
    items = mandate.parse(f"Post '{BREAD}' on the page")
    asked = []

    def approver(actions, snapshot):
        asked.append(actions)
        return None
    task = f"Post '{BREAD}' on the page"
    verdict = safety.check(click(), snap(), approver, task, state(items))
    assert (verdict.decision, verdict.reason, verdict.items) == ("allow", "mandated", (0,)) and not asked
    assert safety.check(click(), snap(value="other"), approver, task, state(items)).decision == "ask"
    assert safety.check(click(), snap(), approver, task, state([])).decision == "ask"
    assert safety.check(click(), snap(), None, task, state([])).decision == "deny"


def test_reducer_spends_uses_and_episode_start_records_the_mandate():
    import episode as episodes
    from state import TaskState
    items = mandate.parse(f"Post '{BREAD}' on the page")
    ep = episodes.start(TaskState.new("t"), mandate=items)
    assert ep.state.mandate[0]["used"] == 0
    ep.emit("safety", decision="allow", reason="mandated", risky=True, items=[0])
    assert ep.state.mandate[0]["used"] == 1
    assert mandate.covers(ep.state.mandate, click(), snap(), []) is None


def test_scope_reads_bangla_verbs():
    import scope
    assert "send" in scope.authorized("Arif Mahmud কে উত্তর দিন")
    assert "publish" in scope.authorized("এই ছবিটা পোস্ট করুন")
    assert not scope.authorized("দাম কত?")
