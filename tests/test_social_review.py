"""The weekly look-back: counts from the account's own record, and a reach finding only when the data can carry it."""
import json

from social.advice import DEFAULTS
from social.limits import Action, Limits
from social.review import weekly

NOW = "2026-12-26 18:00"


def limits_with(tmp_path, posts=(), replies=0):
    limits = Limits(tmp_path / "limits.json")
    for at in posts:
        limits.record(Action("publish", f"post {at}", at))
    for n in range(replies):
        limits.record(Action("reply_comment", f"reply {n}", "2026-12-25 10:00", target=f"c{n}", person=f"p{n}"))
    return limits


def test_a_quiet_week_has_no_card(tmp_path):
    assert weekly(limits_with(tmp_path), tmp_path / "none.jsonl", DEFAULTS, NOW) == {}
    old = limits_with(tmp_path / "o", posts=["2026-12-01 10:00"])  # older than this week
    assert weekly(old, tmp_path / "none.jsonl", DEFAULTS, NOW) == {}


def test_the_week_is_counted_from_the_record(tmp_path):
    posts = ["2026-12-22 09:00", "2026-12-22 11:00", "2026-12-22 13:00", "2026-12-22 15:00", "2026-12-24 10:00"]
    log = tmp_path / "overrides.jsonl"
    log.write_text("\n".join(json.dumps({"at": at, "choice": c}) for at, c in
                             [("2026-12-22 15:00", "anyway"), ("2026-12-23 10:00", "took advice"), ("2026-12-01 10:00", "anyway")]))
    r = weekly(limits_with(tmp_path, posts, replies=2), log, DEFAULTS, NOW)
    assert (r["posts"], r["replies"], r["days_past_line"], r["line"]) == (5, 2, ["2026-12-22"], 3)
    assert r["advice"]["anyway"] == 1 and r["advice"]["took advice"] == 1  # the December 1 one is not this week
    assert r["lines"] == ["5 posts on 2 days, 2 replies.", "1 day went past your line of 3 posts.",
                          "I gave advice 2 times: you took it 1, went ahead 1."]
    assert r["finding"].startswith("Not enough measured posts yet") and r["nudge"] == "" and r["reach"] is None


def test_reach_is_compared_only_from_measured_posts_with_enough_on_each_side(tmp_path):
    posts = ["2026-12-22 09:00", "2026-12-22 11:00", "2026-12-22 13:00", "2026-12-22 15:00"]
    measured = ([{"published_at": f"2026-12-22 {h}:00", "reach": 300} for h in (10, 12, 14, 16)]
                + [{"published_at": "2026-12-20 20:00", "reach": 900}, {"published_at": "2026-12-18 20:00", "reach": 1100},
                   {"published_at": "2026-12-24 20:00", "reach": 0}])  # not measured yet: left out
    r = weekly(limits_with(tmp_path, posts), tmp_path / "none.jsonl", DEFAULTS, NOW, measured)
    assert r["reach"] == {"calm": 1000, "busy": 300, "calm_posts": 2, "busy_posts": 4}
    assert "reached 300 people on average, 1000 on other days" in r["finding"]
    assert r["nudge"] == "Next week: keep to 3 a day, and schedule the rest."
    one_side = weekly(limits_with(tmp_path / "b", posts), tmp_path / "none.jsonl", DEFAULTS, NOW, measured[:5])
    assert one_side["reach"] is None and one_side["nudge"] == ""


def test_the_server_route_is_empty_without_a_social_specialist():
    from fastapi.testclient import TestClient
    from server.app import create_app
    from server.fake import FakeRunner
    from server.hub import Hub
    import tempfile
    hub = Hub(tempfile.mkdtemp())
    client = TestClient(create_app(hub, FakeRunner(hub), "tok"))
    assert client.get("/social/review", headers={"Authorization": "Bearer tok"}).json() == {}
    assert client.get("/social/review").status_code == 401
    fake = TestClient(create_app(hub, FakeRunner(hub), "tok", mode="fake"))  # the app is built against a full card
    assert fake.get("/social/review", headers={"Authorization": "Bearer tok"}).json()["posts"] == 9
