"""Batched cards and follow-up reminders."""
from apps.mail import deliver
from proactive import gate
from proactive.cards import batches, text, view
from proactive.handoff import achieved, gui_task
from tests.test_proactive import INVOICE, _forward_by_hand, _mail, _store

NEWS = {"from_name": "Weekly", "from_addr": "news@weekly.example.com", "body": "This week."}


def _habit(tmp_path, verb="delete"):
    """An agent that has seen the person do the same to three newsletters, and three new ones in one hour."""
    store, agent = _store(tmp_path)
    folder = {"delete": "trash", "archive": "archive"}[verb]
    for hour in ("09:00", "09:05", "09:10"):
        mid = _mail(store, f"Issue {hour}", NEWS, hour=hour)
        agent.tick()
        store.act_as("mail", "user").change("messages", mid, folder=folder)
        agent.tick()
    mids = [_mail(store, f"Issue {n}", NEWS, hour="11:00") for n in (3, 4, 5)]
    made = agent.tick()
    return store, agent, mids, made


def _folder(store, mid):
    return store.tables["mail"]["messages"][mid]["folder"]


def test_like_suggestions_are_one_card(tmp_path):
    _, agent, _, made = _habit(tmp_path)
    assert len(made) == 3 and {s.batch for s in made} == {made[0].id}
    [group] = batches(agent.suggestions.values()).values()
    status, shown = view(group)
    assert status == "open" and text(shown) == "Delete 3 emails from Weekly?" and len({s.what for s in shown}) == 3


def test_accept_acts_on_every_item_still_as_it_was(tmp_path):
    store, agent, mids, made = _habit(tmp_path)
    store.act_as("mail", "user").change("messages", mids[1], folder="archive")  # dealt with before the answer
    assert agent.feedback(made[0].id, "accept")
    assert [_folder(store, m) for m in mids] == ["trash", "archive", "trash"]
    assert [s.status for s in made] == ["accepted", "expired", "accepted"]


def test_items_that_joined_after_the_person_looked_are_not_answered(tmp_path):
    store, agent, mids, made = _habit(tmp_path)  # the person saw a card of 3; a 4th joined before they pressed accept
    late = _mail(store, "Issue 6", NEWS, hour="11:00")
    [joined] = agent.tick()
    assert joined.batch == made[0].id
    assert agent.feedback(made[0].id, "accept", seen=3)
    assert [_folder(store, m) for m in mids] == ["trash"] * 3 and _folder(store, late) == "inbox"
    assert joined.status == "open" and joined.batch == joined.id  # it comes back on a card of its own


def test_dismiss_counts_against_the_belief_once(tmp_path):
    _, agent, _, made = _habit(tmp_path)
    assert not agent.feedback(made[0].id, "dismiss")
    assert [s.status for s in made] == ["dismissed"] * 3 and len(agent.model.props[made[0].prop].dismissals) == 1


def test_a_card_counts_once_against_the_budget_and_joining_it_is_no_interruption(tmp_path):
    store, agent, _, _ = _habit(tmp_path)
    assert agent._context(store.clock).shown_today == 1 + len(agent.questions)  # a question spends the budget too
    full = gate.Context("2026-12-01 09:00", last_active="2026-12-01 08:59", shown_today=gate.DAILY_BUDGET, joins=True)
    assert gate.decide("forward", 0.9, full).kind == "suggest"


def _forwarded(tmp_path):
    store, agent = _store(tmp_path)
    mid = _mail(store, "Invoice 12", INVOICE)
    agent.tick()
    _forward_by_hand(store, mid)
    agent.tick()
    return store, agent, mid


def test_no_answer_in_three_days_offers_a_reminder(tmp_path):
    store, agent, mid = _forwarded(tmp_path)
    store.clock = "2026-12-03 09:00"
    assert agent.tick() == []
    store.clock = "2026-12-04 09:00"
    [s] = agent.tick()
    assert (s.verb, s.item, s.params) == ("remind", f"mail:{mid}", {"to": "accounts@example.com"})
    assert s.text == 'No answer yet to your forward of "Invoice 12" to accounts@example.com. Remind them?'
    assert agent.tick() == []  # offered once, and the card stays
    assert s.status == "open" and "Send the reminder" in gui_task(store.tables, s)["task"]
    assert agent.feedback(s.id, "accept") and achieved(store.tables, s)
    assert store.audit[-1]["actor"] == "agent"


def test_an_answer_stops_the_reminder(tmp_path):
    for sender, subject in (("accounts@example.com", "Got it"), ("someone@example.com", "Re: Invoice 12")):
        store, agent, _ = _forwarded(tmp_path)
        store.clock = "2026-12-02 09:00"
        deliver(store.world("mail"), {"from_name": "A", "from_addr": sender, "subject": subject, "body": ""})
        agent.tick()
        store.clock = "2026-12-05 09:00"
        assert not [s for s in agent.tick() if s.verb == "remind"]


def test_a_late_answer_closes_the_open_reminder(tmp_path):
    store, agent, _ = _forwarded(tmp_path)
    store.clock = "2026-12-04 09:00"
    [s] = agent.tick()
    deliver(store.world("mail"), {"from_name": "A", "from_addr": "accounts@example.com", "subject": "Paid", "body": ""})
    agent.tick()
    assert s.status == "expired"
