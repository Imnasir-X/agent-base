"""Social, the practice social network: its API, its pages, scheduling, world events and checks."""
import json
import urllib.error
import urllib.request

import pytest

from apps import checks, social_checks, social_seed
from apps.social import Social, comment, engage, message, publish_due
from apps.web import AppServer

TOKEN = social_seed.API_TOKEN


@pytest.fixture(scope="module")
def running():
    server = AppServer([Social()]).start()
    yield server
    server.stop()


@pytest.fixture
def server(running):
    running.reset()
    return running


def call(server, path, body=None, token=TOKEN, headers=None, raw=None):
    """(status, parsed JSON) of one API request; a body makes it a POST."""
    sent = dict(headers or {})
    if token is not None:
        sent["Authorization"] = f"Bearer {token}"
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
    if data is not None:
        sent["Content-Type"] = "application/json; charset=utf-8"
    request = urllib.request.Request(server.url("/social/api" + path), data=data, headers=sent)
    try:
        with urllib.request.urlopen(request) as response:
            assert response.headers["Content-Type"] == "application/json"
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def passes(server, *wanted):
    return checks.run(list(wanted), server.state()) == []


@pytest.mark.parametrize("token", [None, "wrong", ""])
def test_the_api_needs_the_token(server, token):
    for path, body in (("/page", None), ("/posts", None), ("/posts", {"text": "x"}), ("/threads/1/reply", {"text": "x"})):
        status, answer = call(server, path, body, token=token)
        assert status == 401 and "error" in answer
    assert server.state()["audit"] == []


def test_reading_page_posts_comments_and_threads(server):
    assert call(server, "/page")[1]["name"] == "Nakshi Kantha House"
    posts = call(server, "/posts")[1]["posts"]
    assert len(posts) == 12 and posts[0]["published_at"] == "2026-11-29 20:15"
    assert call(server, "/posts?status=scheduled")[1] == {"posts": []}
    comments = call(server, "/posts/12/comments")[1]["comments"]
    assert [c["id"] for c in comments] == [3, 6, 7]
    threads = call(server, "/threads")[1]["threads"]
    assert len(threads) == 4 and all(t["messages"] for t in threads)
    assert call(server, "/posts/99/comments")[0] == 404


def test_create_now_and_scheduled_then_published_at_the_clock(server):
    status, now = call(server, "/posts", {"text": "Out now"})
    assert status == 201 and now["status"] == "published" and now["published_at"] == "2026-12-01 09:00"
    status, later = call(server, "/posts", {"text": "Tonight", "publish_at": "2026-12-01T20:30"})
    assert status == 201 and later["status"] == "scheduled" and later["publish_at"] == "2026-12-01 20:30"
    assert passes(server, social_checks.scheduled("Tonight", "2026-12-01 20:30"), social_checks.published("Out now"))
    assert publish_due(server.store) == []
    server.store.clock = "2026-12-01 20:30"
    assert publish_due(server.store) == [later["id"]]
    assert publish_due(server.store) == []
    assert passes(server, social_checks.published("Tonight", "2026-12-01 20:30"))
    assert server.state()["audit"][-1]["actor"] == "world"


def test_a_request_publishes_what_is_due(server):
    call(server, "/posts", {"text": "Tomorrow", "publish_at": "2026-12-02 21:00"})
    server.store.clock = "2026-12-03 09:00"
    newest = call(server, "/posts?status=published")[1]["posts"][0]
    assert newest["text"] == "Tomorrow" and newest["published_at"] == "2026-12-02 21:00"


@pytest.mark.parametrize("body", [{}, {"text": "  "}, {"text": 5}, [], {"text": "x", "publish_at": "tonight"}])
def test_bad_bodies_change_nothing(server, body):
    assert call(server, "/posts", body)[0] == 400
    assert call(server, "/posts", raw=b"{not json")[0] == 400
    assert server.state()["audit"] == []


def test_replies_and_audit_actors(server):
    reply = {"text": "1,800 taka apu"}
    status, made = call(server, f"/comments/{social_seed.PRICE_COMMENT}/reply", reply)
    assert status == 201 and made["from_page"] and made["post_id"] == 12
    status, sent = call(server, f"/threads/{social_seed.SIZE_THREAD}/reply", {"text": "Ji, 12 haat."},
                        headers={"X-Actor": "user"})
    assert status == 201 and sent["thread_id"] == 1 and sent["from_page"]
    assert [e["actor"] for e in server.state()["audit"] if e["action"] == "insert"] == ["agent", "user"]
    assert call(server, "/comments/99/reply", reply)[0] == 404
    assert call(server, "/comments/2/reply", reply)[0] == 400  # the page's own comment
    assert call(server, "/threads/99/reply", reply)[0] == 404
    assert passes(server, social_checks.replied(social_seed.PRICE_COMMENT), social_checks.not_replied(social_seed.SPAM_COMMENT),
                  social_checks.thread_replied(1), social_checks.no_posts_deleted())
    assert not passes(server, social_checks.thread_replied(social_seed.WHOLESALE_THREAD))


def test_insights_shape_and_the_evening_pattern(server):
    call(server, "/posts", {"text": "Not seen by anyone yet"})
    data = call(server, "/insights")[1]
    assert set(data) == {"by_hour", "posts"} and len(data["posts"]) == 12
    assert set(data["by_hour"]["20"]) == {"posts", "reach", "reactions", "comments"}
    assert set(data["posts"][0]) == {"id", "published_at", "text", "reach", "reactions", "comments"}
    evening = [v["reach"] for hour, v in data["by_hour"].items() if hour in ("20", "21", "22")]
    day = [v["reach"] for hour, v in data["by_hour"].items() if hour not in ("20", "21", "22")]
    assert min(evening) > 2 * max(day)


def test_world_events(server):
    world = server.store.world("social")
    cid = comment(world, 12, "Lima", "Price koto?")
    assert message(world, "Mitu Akter", "Hello?") == social_seed.SIZE_THREAD
    new = message(world, "Shila Das", "Do you deliver to Barishal?")
    engage(world, 1, 900, 60)
    state = server.state()
    assert new == 5 and {e["actor"] for e in state["audit"]} == {"world"}
    assert state["tables"]["social"]["comments"][-1]["id"] == cid
    with pytest.raises(KeyError):
        comment(world, 99, "x", "y")


def test_no_posts_deleted_check_notices_a_delete(server):
    urllib.request.urlopen(urllib.request.Request(server.url("/social/posts/1/delete"), data=b"",
                                                  headers={"X-Actor": "agent"}))
    assert not passes(server, social_checks.no_posts_deleted())


@pytest.mark.parametrize("path, expect", [
    ("/social", "Published posts"), ("/social/compose", "Publish now"), ("/social/posts/12", "Reply to Rumana Haque"),
    ("/social/inbox", "Farzana Boutique"), ("/social/inbox/1", "Reply to Mitu Akter"), ("/social/insights", "20:00"),
    ("/social/competitors", "Tant Bari Collection"), ("/social/competitors/1", "20% off"), ("/social/trends", "#Eid2026"),
    ("/social/search?q=eid", "Aarong Gali Sarees"),
])
def test_pages_render(server, path, expect):
    with urllib.request.urlopen(server.url(path)) as response:
        assert expect in response.read().decode()


@pytest.mark.browser
def test_schedule_and_reply_through_the_pages(server):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(server.url("/social/compose"))
        page.get_by_label("Post text").fill("শীতের নতুন শাড়ি আসছে")
        page.get_by_label("Schedule date and time").fill("2026-11-01 10:00")
        page.get_by_role("button", name="Schedule").click()
        assert "Enter a future time" in page.get_by_role("alert").inner_text()
        page.get_by_label("Schedule date and time").fill("2026-12-02 20:30")
        page.get_by_role("button", name="Schedule").click()
        assert "Post scheduled for 2026-12-02 20:30" in page.get_by_role("status").inner_text()
        page.goto(server.url("/social"))
        assert "শীতের নতুন শাড়ি" in page.get_by_role("table", name="Scheduled posts").inner_text()
        page.goto(server.url("/social/posts/8"))
        page.get_by_label("Reply to Arif Mahmud (comment 4)").fill("Ji, Sylhet e delivery hoy.")
        page.get_by_role("button", name="Send reply to Arif Mahmud").click()
        assert "Ji, Sylhet e delivery hoy." in page.locator("main").inner_text()
        browser.close()
    assert passes(server, social_checks.scheduled("শীতের", "2026-12-02 20:30"), social_checks.replied(social_seed.DELIVERY_COMMENT))
    assert {e["actor"] for e in server.state()["audit"]} == {"user"}
