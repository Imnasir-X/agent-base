"""Social's JSON API under /social/api/, shaped like a real page API. Bearer token: social_seed.API_TOKEN.

A change made here is the agent's in the audit log unless the request says X-Actor: user.
"""
import secrets

from apps import social_seed
from apps.social_data import (all_posts, all_threads, comments_of, create_post, insights_of, messages_of, need,
                              parse_when, reply_to_comment, reply_to_thread)
from apps.web import Json


def _api(handler):
    """Token check, JSON errors, and the actor: "agent" unless the caller says it is the user."""
    def wrapped(ctx, **args):
        given = ctx.request.headers.get("authorization", "")
        if not secrets.compare_digest(given.encode(), f"Bearer {social_seed.API_TOKEN}".encode()):
            return Json({"error": "missing or wrong bearer token"}, 401)
        ctx.actor = "user" if ctx.request.headers.get("x-actor") == "user" else "agent"
        try:
            return handler(ctx, **args)
        except KeyError:
            return Json({"error": "no such record"}, 404)
    return wrapped


def _body_text(ctx) -> str:
    body = ctx.request.json
    text = body.get("text") if isinstance(body, dict) else None
    return text.strip() if isinstance(text, str) else ""


NO_TEXT = {"error": 'send a JSON object with a non-empty "text"'}


def api_page(ctx):
    return Json(ctx.get("page", 1))


def api_posts(ctx):
    return Json({"posts": all_posts(ctx, ctx.query.get("status", ""))})


def api_create(ctx):
    text = _body_text(ctx)
    if not text:
        return Json(NO_TEXT, 400)
    when = ctx.request.json.get("publish_at")
    if when and not parse_when(when):
        return Json({"error": "publish_at must be YYYY-MM-DD HH:MM"}, 400)
    return Json(create_post(ctx, text, parse_when(when) if when else ""), 201)


def api_insights(ctx):
    return Json(insights_of(ctx))


def api_comments(ctx, pid):
    return Json({"comments": comments_of(ctx, need(ctx, "posts", pid)["id"])})


def api_reply_comment(ctx, cid):
    parent, text = need(ctx, "comments", cid), _body_text(ctx)
    if not text:
        return Json(NO_TEXT, 400)
    if parent["from_page"]:
        return Json({"error": "that is the page's own comment"}, 400)
    return Json(reply_to_comment(ctx, parent, text), 201)


def api_threads(ctx):
    return Json({"threads": [{**t, "messages": messages_of(ctx, t["id"])} for t in all_threads(ctx)]})


def api_reply_thread(ctx, tid):
    thread, text = need(ctx, "threads", tid), _body_text(ctx)
    if not text:
        return Json(NO_TEXT, 400)
    return Json(reply_to_thread(ctx, thread, text), 201)


ROUTES = [
    ("GET", r"/social/api/page", _api(api_page)),
    ("GET", r"/social/api/posts", _api(api_posts)),
    ("POST", r"/social/api/posts", _api(api_create)),
    ("GET", r"/social/api/insights", _api(api_insights)),
    ("GET", r"/social/api/posts/(?P<pid>\d+)/comments", _api(api_comments)),
    ("POST", r"/social/api/comments/(?P<cid>\d+)/reply", _api(api_reply_comment)),
    ("GET", r"/social/api/threads", _api(api_threads)),
    ("POST", r"/social/api/threads/(?P<tid>\d+)/reply", _api(api_reply_thread)),
]
