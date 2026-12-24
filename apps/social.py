"""Social: a practice social network for one business page. Routes and rules only; social_views.py renders.

The pages under /social are here; social_api.py is the JSON API under
/social/api/, and social_data.py holds what both of them do. Every change goes
through Ctx into the audit log. Due scheduled posts are published before every
request.
"""
from apps import social_api, social_seed, social_views
from apps.social_data import (all_posts, all_threads, comment, comments_of, create_post, engage, insights_of, message,
                              messages_of, need, parse_when, publish_due, reply_to_comment, reply_to_thread)
from apps.web import App, Redirect, View

__all__ = ["Social", "comment", "engage", "message", "publish_due"]


def home(ctx):
    return View("home", {"page_info": ctx.get("page", 1), "scheduled": all_posts(ctx, "scheduled")[::-1],
                         "published": all_posts(ctx, "published")})


def compose(ctx, error="", values=None):
    return View("compose", {"values": values or {}, "error": error, "now": ctx.now}, 400 if error else 200)


def submit_post(ctx):
    text, when = str(ctx.form.get("text", "")).strip(), str(ctx.form.get("publish_at", "")).strip()
    values = {"text": text, "publish_at": when}
    if not text:
        return compose(ctx, "The post text is empty.", values)
    if ctx.form.get("do") == "schedule":
        parsed = parse_when(when)
        if not parsed or parsed <= ctx.now:
            return compose(ctx, "Enter a future time as YYYY-MM-DD HH:MM.", values)
        post = create_post(ctx, text, parsed)
        return Redirect(f"/social/posts/{post['id']}", f"Post scheduled for {parsed}.")
    if ctx.form.get("do") != "publish":
        return compose(ctx, "Choose Publish now or Schedule.", values)
    return Redirect(f"/social/posts/{create_post(ctx, text)['id']}", "Post published.")


def post_page(ctx, pid):
    post = need(ctx, "posts", pid)
    return View("post", {"post": post, "comments": comments_of(ctx, post["id"])})


def delete_confirm(ctx, pid):
    return View("delete_post", {"post": need(ctx, "posts", pid)})


def delete_post(ctx, pid):
    ctx.delete("posts", need(ctx, "posts", pid)["id"])
    return Redirect("/social", "Post deleted.")


def reply_comment(ctx, cid):
    parent, text = need(ctx, "comments", cid), str(ctx.form.get("text", "")).strip()
    back = f"/social/posts/{parent['post_id']}"
    if parent["from_page"] or not text:
        return Redirect(back, "The reply is empty." if not text else "That is the page's own comment.")
    reply_to_comment(ctx, parent, text)
    return Redirect(back, f"Reply to {parent['author']} posted.")


def inbox(ctx):
    rows = [{**t, "last": messages_of(ctx, t["id"])[-1]["text"]} for t in all_threads(ctx)]
    return View("inbox", {"threads": rows})


def thread_page(ctx, tid):
    thread = need(ctx, "threads", tid)
    if thread["unread"]:
        thread = ctx.change("threads", tid, unread=False)
    return View("thread", {"thread": thread, "messages": messages_of(ctx, thread["id"])})


def reply_thread(ctx, tid):
    thread, text = need(ctx, "threads", tid), str(ctx.form.get("text", "")).strip()
    if not text:
        return Redirect(f"/social/inbox/{thread['id']}", "The reply is empty.")
    reply_to_thread(ctx, thread, text)
    return Redirect(f"/social/inbox/{thread['id']}", f"Message sent to {thread['customer']}.")


def insights(ctx):
    return View("insights", insights_of(ctx))


def competitors(ctx):
    return View("competitors", {"competitors": ctx.rows("competitors")})


def competitor(ctx, cid):
    row = need(ctx, "competitors", cid)
    posts = [p for p in ctx.rows("competitor_posts") if p["competitor_id"] == row["id"]]
    return View("competitor", {"competitor": row, "posts": sorted(posts, key=lambda p: p["published_at"], reverse=True)})


def trends(ctx):
    return View("trends", {"trends": ctx.rows("trends")})


def search(ctx):
    query = str(ctx.query.get("q", "")).strip()
    names = {c["id"]: c["name"] for c in ctx.rows("competitors")}
    found = [(social_seed.PAGE_NAME, f"/social/posts/{p['id']}", p) for p in all_posts(ctx, "published")]
    found += [(names[p["competitor_id"]], f"/social/competitors/{p['competitor_id']}", p) for p in ctx.rows("competitor_posts")]
    results = [hit for hit in found if query.lower() in hit[2]["text"].lower()] if query else []
    results.sort(key=lambda hit: hit[2]["published_at"], reverse=True)
    return View("search", {"q": query, "results": results})


class Social(App):
    name = "social"
    title = "Social"
    views = social_views
    routes = [
        ("GET", r"/social", home),
        ("GET", r"/social/compose", compose),
        ("POST", r"/social/compose", submit_post),
        ("GET", r"/social/posts/(?P<pid>\d+)", post_page),
        ("GET", r"/social/posts/(?P<pid>\d+)/delete", delete_confirm),
        ("POST", r"/social/posts/(?P<pid>\d+)/delete", delete_post),
        ("POST", r"/social/comments/(?P<cid>\d+)/reply", reply_comment),
        ("GET", r"/social/inbox", inbox),
        ("GET", r"/social/inbox/(?P<tid>\d+)", thread_page),
        ("POST", r"/social/inbox/(?P<tid>\d+)/reply", reply_thread),
        ("GET", r"/social/insights", insights),
        ("GET", r"/social/competitors", competitors),
        ("GET", r"/social/competitors/(?P<cid>\d+)", competitor),
        ("GET", r"/social/trends", trends),
        ("GET", r"/social/search", search),
        *social_api.ROUTES,
    ]

    def before(self, ctx) -> None:
        publish_due(ctx.store)

    def seed(self) -> dict:
        return social_seed.seed()
