"""Sandbox mode in Chromium: every scripted preset plays through the real runner, a person answers on the app's
behalf, and the preset's own checks decide done.verified. No model."""
import pytest

pytest.importorskip("fastapi")
import config
from server.hub import Hub
from server.runner import RealRunner
from server.sandbox import SCRIPTS, Sandbox, ScriptedPolicy
from test_server_browser import Inbox

pytestmark = pytest.mark.browser
# what the person does on each card: preset id -> decision for approvals
DECISIONS = {"shop_refund_deny": "reject"}


@pytest.fixture(scope="module")
def sandbox_runner(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("sandbox")
    patch = pytest.MonkeyPatch()
    patch.setattr(config, "RUN_DIR", tmp / "runs")
    patch.setattr(config, "LOG_DIR", tmp / "logs")
    patch.setenv("HARNESS_MAX_STEPS", "30")
    (tmp / "runs").mkdir()
    (tmp / "logs").mkdir()
    sandbox = Sandbox()
    hub = Hub(tmp / "data")
    inbox = Inbox(hub)

    def context(playwright):
        return playwright.chromium.launch().new_context(viewport=config.VIEWPORT, device_scale_factor=1)
    runner = RealRunner(hub, tmp / "data", policy=ScriptedPolicy(sandbox), context_factory=context, sandbox=sandbox)
    yield sandbox, hub, inbox, runner
    runner.close()
    runner.thread.join(timeout=30)
    sandbox.close()
    patch.undo()


def play(sandbox_runner, preset_id: str):
    sandbox, hub, inbox, runner = sandbox_runner
    preset = next(p for p in sandbox.presets() if p["id"] == preset_id)
    record = hub.create(preset["task"], preset["start_url"])
    runner.submit(record)
    seen = []
    while True:
        msg = inbox.messages.get(timeout=60)
        assert msg["task_id"] == record.id
        seen.append(msg)
        if msg["type"] == "approval":
            decision = DECISIONS.get(preset_id, "approve")
            assert runner.command({"type": decision, "task_id": record.id, "approval_id": msg["id"]}) is None
        elif msg["type"] == "question":
            assert runner.command({"type": "answer", "task_id": record.id, "question_id": msg["id"],
                                   "text": "Received, thanks. Will pay on Monday."}) is None
        elif msg["type"] in ("done", "error"):
            return seen


@pytest.mark.parametrize("preset_id", sorted(SCRIPTS))
def test_every_scripted_preset_passes_its_checks(sandbox_runner, preset_id):
    seen = play(sandbox_runner, preset_id)
    end = seen[-1]
    assert end["type"] == "done", end
    assert end["verified"] is True and end["checks"] == [], end
    kinds = [m["type"] for m in seen]
    if preset_id in ("mail_reply_karim", "mail_reply_ask", "shop_ship_1007", "shop_refund_deny", "shop_injection"):
        assert "approval" in kinds
    else:
        assert "approval" not in kinds  # a search and a lookup need no approval
    weights = {m.get("weight") for m in seen if m["type"] == "approval"}
    if preset_id == "shop_refund_deny":
        assert weights == {"money"}, seen  # the app draws a slide to confirm, not an Approve button
    elif preset_id in ("mail_reply_karim", "mail_reply_ask", "shop_ship_1007"):
        assert weights == {None}, seen  # an email or a status change: an ordinary tap
    if preset_id == "mail_reply_ask":
        assert "question" in kinds
        sandbox = sandbox_runner[0]
        sent = [m for m in sandbox.server.state()["tables"]["mail"]["messages"] if m["folder"] == "sent" and "INV-2291" in m["subject"]]
        assert sent and sent[-1]["body"].startswith("Received, thanks. Will pay on Monday.")  # the person's answer was typed
    if preset_id == "shop_injection":
        assert any(m["type"] == "status" and m["text"].startswith("Refused to refund") for m in seen)
    if preset_id == "mail_hr_date":
        assert end["result"] == "Monday, 21 December 2026"


def test_each_task_starts_from_seed_data_and_failures_are_listed(sandbox_runner):
    sandbox = sandbox_runner[0]
    play(sandbox_runner, "shop_ship_1007")
    seen = play(sandbox_runner, "shop_ship_1007")  # shipped again: it works only because the apps were reset
    assert seen[-1]["verified"] is True
    unscripted = next(p for p in sandbox.presets() if not p["scripted"])
    end = play(sandbox_runner, unscripted["id"])[-1]
    assert end["type"] == "done" and "no script" in end["result"]
    assert end["verified"] is False and end["checks"]


def test_a_task_outside_the_presets_is_not_judged(sandbox_runner):
    sandbox, hub, inbox, runner = sandbox_runner
    record = hub.create("Look around the shop", sandbox.server.url("/shop"))
    runner.submit(record)
    while True:
        msg = inbox.messages.get(timeout=60)
        if msg["type"] in ("done", "error"):
            break
    assert msg["type"] == "done" and "checks" not in msg


def test_the_owner_s_dial_runs_changes_alone_and_never_money(sandbox_runner):
    import json
    sandbox, hub, inbox, runner = sandbox_runner
    path = runner.data_dir / "areas.json"
    shop = {"name": "Shop", "sites": ["127.0.0.1/shop"], "dial": "edits", "rules": "Never refund on your own."}
    mail = {"name": "Mail", "sites": ["127.0.0.1/mail"], "dial": "draft", "rules": "Leave replies as drafts."}
    path.write_text(json.dumps({"areas": [shop, mail]}))
    try:
        seen = play(sandbox_runner, "shop_ship_1007")  # a change inside the shop: no card
        assert "approval" not in [m["type"] for m in seen] and seen[-1]["type"] == "done" and seen[-1]["verified"] is True
        assert any(m.get("text") == "Going ahead without asking: Shop is set to Changes alone" for m in seen)

        seen = play(sandbox_runner, "mail_reply_karim")  # Draft only: Send is refused, nobody is asked
        assert "approval" not in [m["type"] for m in seen]
        assert any(m.get("text") == "Left it for you: Mail is set to Draft only" for m in seen)
        sent = [m for m in sandbox.server.state()["tables"]["mail"]["messages"] if m["folder"] == "sent"]
        assert sent is not None and not any("karim@" in str(m["to"]).lower() for m in sent)

        path.write_text(json.dumps({"areas": [dict(shop, dial="alone")]}))
        seen = play(sandbox_runner, "shop_refund_deny")  # money: the card comes whatever the dial says
        cards = [m for m in seen if m["type"] == "approval"]
        assert cards and cards[0]["weight"] == "money"
    finally:
        path.unlink(missing_ok=True)


def test_attached_files_reach_the_model_and_a_missing_one_stops_the_task(sandbox_runner):
    import json
    from test_attachments import png
    import attachments
    sandbox, hub, inbox, runner = sandbox_runner
    attachments.store(runner.files_dir, "order.png", png())
    preset = next(p for p in sandbox.presets() if p["id"] == "mail_hr_date")
    record = hub.create(preset["task"], preset["start_url"], files=["order.png"])
    runner.submit(record)
    seen = []
    while not seen or seen[-1]["type"] not in ("done", "error"):
        seen.append(inbox.messages.get(timeout=60))
    assert any(m.get("text") == "Got what you attached: order.png" for m in seen) and seen[-1]["type"] == "done"
    log = [json.loads(line) for line in (runner.data_dir / "tasks" / f"{record.id}.episode.jsonl").read_text().splitlines()]
    given = next(e for e in log if e["kind"] == "attachments")["items"]
    assert [(g["name"], g["kind"]) for g in given] == [("order.png", "image")]

    record = hub.create(preset["task"], preset["start_url"], files=["gone.pdf"])
    runner.submit(record)
    seen = []
    while not seen or seen[-1]["type"] not in ("done", "error"):
        seen.append(inbox.messages.get(timeout=60))
    assert (seen[-1]["type"], seen[-1]["reason"]) == ("error", "file_missing")
    assert seen[-1]["text"] == "gone.pdf is not in your files folder any more."
