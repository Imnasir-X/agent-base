"""Advice before a social commit: unit checks of the four levels, then a social leg in Chromium through the runner."""
import json

import pytest

from server.social_leg import SocialGuard
from social.advice import DEFAULTS, review
from social.limits import Action, Limits

NOW = "2026-12-26 10:00"


def limits_with(tmp_path, posts=(), replies=()):
    limits = Limits(tmp_path / "limits.json")
    for at in posts:
        limits.record(Action("publish", f"post at {at}", at))
    for at, text, person in replies:
        limits.record(Action("reply_comment", text, at, target=f"c{at}", person=person))
    return limits


def test_nothing_to_say_is_ok(tmp_path):
    assert review("publish", "We open at 9 tomorrow.", NOW, limits_with(tmp_path), DEFAULTS).level == "ok"


def test_past_the_daily_line_the_agent_advises_with_the_accounts_own_record(tmp_path):
    limits = limits_with(tmp_path, posts=["2026-12-26 07:00", "2026-12-26 08:00", "2026-12-26 09:00"])
    advice = review("publish", "Fresh bread is out!", NOW, limits, DEFAULTS)
    assert advice.level == "advise" and "post number 4 today" in advice.reasons[0]
    assert advice.suggestion.startswith("Schedule it for tomorrow")
    assert advice.evidence.startswith("From your record: none of your last 1 posting days")
    fresh = review("publish", "x", "2026-12-26 10:00", limits_with(tmp_path / "b", posts=["2026-12-26 09:50"]), DEFAULTS)
    assert fresh.level == "advise" and "less than 20 minutes ago" in fresh.reasons[0]


def test_no_record_means_general_guidance_never_a_made_up_number(tmp_path):
    rules = {**DEFAULTS, "posts_per_day": 0}
    advice = review("publish", "Hello", NOW, limits_with(tmp_path), rules)
    assert advice.evidence.startswith("General guidance, not your data yet")


def test_an_angry_reply_gets_a_second_opinion(tmp_path):
    advice = review("reply_comment", "This is a ridiculous complaint!!", NOW, limits_with(tmp_path), DEFAULTS)
    assert advice.level == "advise" and "reads angry" in advice.reasons[0] and "calmly" in advice.suggestion


def test_company_rules_are_the_owners_and_hard_lines_hold_for_everyone(tmp_path):
    quiet = {**DEFAULTS, "quiet_hours": ["22:00", "07:00"]}
    assert review("publish", "Late news", "2026-12-26 23:30", limits_with(tmp_path), quiet).level == "owner"
    assert review("publish", "Late news", "2026-12-26 12:00", limits_with(tmp_path), quiet).level == "ok"
    price = {**DEFAULTS, "needs_owner": ["discount"]}
    advice = review("publish", "50% DISCOUNT today", NOW, limits_with(tmp_path), price)
    assert advice.level == "owner" and "discount" in advice.title
    same = limits_with(tmp_path / "s", replies=[("2026-12-26 09:00", "Thanks for asking!", "Rina")])
    assert review("reply_comment", "thanks for  asking!", NOW, same, DEFAULTS).level == "never"
    assert review("publish", "   ", NOW, limits_with(tmp_path), DEFAULTS).level == "never"


def test_the_guard_logs_every_anyway_and_reviews_the_mandate(tmp_path):
    (tmp_path / "company_rules.json").write_text(json.dumps({"needs_owner": ["discount"], "posts_per_day": 1}))
    guard = SocialGuard(tmp_path, clock=lambda: NOW)
    guard.count("publish", "first post")
    advice = guard.review("publish", "second post")
    assert advice.level == "advise"
    guard.ask("t1", "publish", "second post", "http://x/social/compose", advice)
    guard.decided("t1", True, True)
    log = [json.loads(line) for line in (tmp_path / "social_overrides.jsonl").read_text().splitlines()]
    assert log[-1]["choice"] == "anyway" and log[-1]["advice"]["level"] == "advise"
    assert sum(e["kind"] == "post" for e in guard.limits.events) == 2
    kept, rows = guard.mandate([{"kind": "post", "content": "A third post"}, {"kind": "post", "content": "Big discount"}])
    assert [i["content"] for i in kept] == ["A third post"]
    assert "Before you confirm" in " ".join(rows) and "Not covered" in " ".join(rows)


# ---- a social leg in Chromium ------------------------------------------------------------------------
pytest.importorskip("fastapi")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    import config
    from server.hub import Hub
    from server.runner import RealRunner
    from server.sandbox import Sandbox, _find
    from test_server_browser import Inbox
    tmp = tmp_path_factory.mktemp("social_advice")
    patch = pytest.MonkeyPatch()
    patch.setattr(config, "RUN_DIR", tmp / "runs")
    patch.setattr(config, "LOG_DIR", tmp / "logs")
    patch.setenv("HARNESS_MAX_STEPS", "30")
    (tmp / "runs").mkdir()
    (tmp / "logs").mkdir()
    sandbox = Sandbox()

    class Poster:  # opens the compose page, types the task's text, presses Publish now, finishes
        def __call__(self, view, state):
            script = [("go", "/social/compose"), ("type", "Post text"), ("click", "Publish now")]
            step = script[state.step] if state.step < len(script) else ("done",)
            if step[0] == "go":
                return [{"type": "goto", "url": sandbox.server.url(step[1])}]
            if step[0] == "type":
                return [{"type": "type", "id": _find(view, step[1]), "text": "Fresh bread is out at 9!"}]
            if step[0] == "click":
                return [{"type": "click_element", "id": _find(view, step[1])}]
            return [{"type": "done", "answer": "Done."}]

    def context(playwright):
        return playwright.chromium.launch().new_context(viewport=config.VIEWPORT, device_scale_factor=1)
    hub = Hub(tmp / "data")
    inbox = Inbox(hub)
    runner = RealRunner(hub, tmp / "data", policy=Poster(), context_factory=context, sandbox=sandbox)
    runner.social.clock = lambda: "2026-12-26 10:00"
    yield sandbox, hub, inbox, runner, tmp / "data"
    runner.close()
    runner.thread.join(timeout=30)
    sandbox.close()
    patch.undo()


def play(world, task, decide="approve"):
    sandbox, hub, inbox, runner, _ = world
    record = hub.create(task, sandbox.server.url("/social"))
    runner.submit(record)
    seen = []
    while True:
        msg = inbox.messages.get(timeout=60)
        seen.append(msg)
        if msg["type"] == "approval":
            runner.command({"type": decide, "task_id": record.id, "approval_id": msg["id"]})
        if msg["type"] in ("done", "error"):
            return seen


def published(sandbox):
    return [p for p in sandbox.server.state()["tables"]["social"]["posts"] if p["text"] == "Fresh bread is out at 9!"]


@pytest.mark.browser
def test_past_the_line_the_card_carries_advice_and_post_anyway_is_logged(world):
    sandbox, _, _, runner, data = world
    for at in ("2026-12-26 07:00", "2026-12-26 08:00", "2026-12-26 09:00"):
        runner.social.limits.record(Action("publish", "earlier", at))
    seen = play(world, "Publish a post on my page about the fresh bread")
    assert [m for m in seen if m["type"] == "handoff"][0]["specialist"] == "social"
    card = next(m for m in seen if m["type"] == "approval")
    assert card["advice"]["level"] == "advise" and "post number 4 today" in card["advice"]["reasons"][0]
    assert len(published(sandbox)) == 1  # the person pushed: it was done
    log = [json.loads(line) for line in (data / "social_overrides.jsonl").read_text().splitlines()]
    assert log[-1]["choice"] == "anyway"
    week = runner.social_review()  # the weekly look-back sees this real post, the line crossed and the choice
    assert week["posts"] == 4 and week["days_past_line"] == ["2026-12-26"] and week["advice"]["anyway"] == 1


@pytest.mark.browser
def test_a_company_rule_refuses_without_a_card(world):
    sandbox, _, _, runner, data = world
    (data / "company_rules.json").write_text(json.dumps({"quiet_hours": ["09:00", "18:00"]}))
    try:
        seen = play(world, "Publish a post on my page about the fresh bread")
    finally:
        (data / "company_rules.json").unlink()
    assert not [m for m in seen if m["type"] == "approval"]
    assert any(m["type"] == "status" and m["text"].startswith("Refused: Your company's quiet hours") for m in seen)
    assert len(published(sandbox)) == 0  # the sandbox resets before each task: nothing went out this time


def test_quiet_hours_read_unpadded_times_and_equal_ends_mean_none(tmp_path):
    night = {**DEFAULTS, "quiet_hours": ["22:00", "7:00"]}
    assert review("publish", "x", "2026-12-26 06:00", limits_with(tmp_path), night).level == "owner"
    assert review("publish", "x", "2026-12-26 07:30", limits_with(tmp_path), night).level == "ok"
    assert review("publish", "x", "2026-12-26 12:00", limits_with(tmp_path), {**DEFAULTS, "quiet_hours": ["9:00", "09:00"]}).level == "ok"


def test_the_guard_reads_the_text_typed_in_the_same_turn_and_inside_a_skill(tmp_path):
    from actions import Action as Step
    from perception import Snapshot
    guard = SocialGuard(tmp_path, clock=lambda: NOW)
    snap = Snapshot("", "", [{"id": 7, "tag": "button", "text": "Reply"}, {"id": 6, "tag": "textarea", "text": ""}],
                    "http://x/social/posts/3", "", "h")
    turn = [Step("type", {"id": 6, "text": "Big news today"}), Step("click_element", {"id": 7})]
    assert guard.commit_of(turn, snap, TaskState_with([])) == ("reply_comment", "Big news today", "http://x/social/posts/3")
    assert guard.commit_of([Step("click_element", {"id": 7})], snap, TaskState_with(["Earlier text"]))[1] == "Earlier text"


def test_a_card_waits_for_its_own_task_and_counts_only_what_went_out(tmp_path):
    guard = SocialGuard(tmp_path, clock=lambda: NOW)
    advice = review("reply_comment", "This is ridiculous!!", NOW, guard.limits, DEFAULTS)
    guard.ask("t1", "reply_comment", "This is ridiculous!!", "http://x/p/1", advice)
    guard.decided("t2", True, True)  # another task's card: not this commit
    assert guard.pending and not guard.limits.events
    guard.decided("t1", True, False)  # approved, but the page had changed: nothing went out
    assert guard.pending is None and not guard.limits.events
    guard.ask("t1", "reply_comment", "Thanks!", "http://x/p/1", advice)
    guard.drop("t1")
    assert guard.pending is None
    guard.ask("t1", "reply_comment", "Thanks so much!", "http://x/p/1", advice)
    guard.decided("t1", True, True)
    assert guard.review("reply_comment", "Thanks so much!", "http://x/p/1").level != "never"  # the same page again
    assert guard.review("reply_comment", "Thanks so much!", "http://x/p/2").level == "never"  # copied to someone else


def TaskState_with(typed):
    from state import TaskState
    s = TaskState.new("Reply to the comment")
    s.completed = [{"type": "type", "params": {"text": t}, "success": True} for t in typed]
    return s
