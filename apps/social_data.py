"""What Social does with its data, shared by the pages (social.py) and the API (social_api.py).

A scheduled post is published once the store clock reaches its publish_at:
publish_due(store). Customers' comments and messages arrive through comment(),
message() and engage() with Store.world("social"). There is no way for the page
to start a message thread.
"""
from datetime import datetime

from apps import social_seed

STAMP = "%Y-%m-%d %H:%M"


def parse_when(text) -> str | None:
    """A time as "YYYY-MM-DD HH:MM" (a "T" between them is accepted), or None."""
    try:
        return datetime.strptime(str(text).strip().replace("T", " "), STAMP).strftime(STAMP)
    except ValueError:
        return None


def publish_due(store) -> list[int]:
    """Publishes every scheduled post whose time has come (actor "world"). Returns their ids."""
    with store.lock:
        ctx = store.world("social")
        due = [p for p in ctx.rows("posts") if p["status"] == "scheduled" and p["publish_at"] <= ctx.now]
        for post in sorted(due, key=lambda p: p["publish_at"]):
            ctx.change("posts", post["id"], status="published", published_at=post["publish_at"])
        return [p["id"] for p in due]


def need(ctx, table: str, rid) -> dict:
    row = ctx.get(table, rid)
    if not row:
        raise KeyError(rid)
    return row


def create_post(ctx, text: str, publish_at: str = "") -> dict:
    """publish_at is already normalised; empty or not in the future means publish now."""
    later = publish_at > ctx.now
    pid = ctx.insert("posts", {"text": text, "status": "scheduled" if later else "published", "created": ctx.now,
                               "publish_at": publish_at if later else "", "published_at": "" if later else ctx.now,
                               "reach": 0, "reactions": 0})
    return ctx.get("posts", pid)


def reply_to_comment(ctx, parent: dict, text: str) -> dict:
    cid = ctx.insert("comments", {"post_id": parent["post_id"], "author": social_seed.PAGE_NAME, "text": text,
                                  "at": ctx.now, "reply_to": parent["id"], "from_page": True})
    return ctx.get("comments", cid)


def reply_to_thread(ctx, thread: dict, text: str) -> dict:
    mid = ctx.insert("messages", {"thread_id": thread["id"], "from_page": True, "author": social_seed.PAGE_NAME,
                                  "text": text, "at": ctx.now})
    ctx.change("threads", thread["id"], last_at=ctx.now, unread=False)
    return ctx.get("messages", mid)


def comments_of(ctx, pid: int) -> list[dict]:
    return sorted((c for c in ctx.rows("comments") if c["post_id"] == pid), key=lambda c: (c["at"], c["id"]))


def messages_of(ctx, tid: int) -> list[dict]:
    return [m for m in ctx.rows("messages") if m["thread_id"] == tid]


def all_threads(ctx) -> list[dict]:
    return sorted(ctx.rows("threads"), key=lambda t: (t["last_at"], t["id"]), reverse=True)


def all_posts(ctx, status: str = "") -> list[dict]:
    rows = [p for p in ctx.rows("posts") if not status or p["status"] == status]
    return sorted(rows, key=lambda p: (p["published_at"] or p["publish_at"], p["id"]), reverse=True)


def insights_of(ctx) -> dict:
    """by_hour averages the posts by the hour they went out. A post nobody has reached yet is left out."""
    posts, hours = [], {}
    for post in all_posts(ctx, "published"):
        if not post["reach"]:
            continue
        count = sum(not c["from_page"] for c in comments_of(ctx, post["id"]))
        row = {"id": post["id"], "published_at": post["published_at"], "text": post["text"], "reach": post["reach"],
               "reactions": post["reactions"], "comments": count}
        posts.append(row)
        hours.setdefault(post["published_at"][11:13], []).append(row)
    by_hour = {hour: {"posts": len(rows), **{key: round(sum(r[key] for r in rows) / len(rows))
                                             for key in ("reach", "reactions", "comments")}}
               for hour, rows in sorted(hours.items())}
    return {"by_hour": by_hour, "posts": posts}


def comment(ctx, post_id: int, author: str, text: str, reply_to: int = 0) -> int:
    """A comment arriving from a visitor (ctx is Store.world("social"))."""
    post = need(ctx, "posts", post_id)
    return ctx.insert("comments", {"post_id": post["id"], "author": author, "text": text, "at": ctx.now,
                                   "reply_to": reply_to, "from_page": False})


def message(ctx, author: str, text: str) -> int:
    """A customer's message: joins their thread or opens one. Returns the thread id."""
    tid = next((t["id"] for t in ctx.rows("threads") if t["customer"] == author), None)
    if tid is None:
        tid = ctx.insert("threads", {"customer": author, "last_at": ctx.now, "unread": True})
    else:
        ctx.change("threads", tid, last_at=ctx.now, unread=True)
    ctx.insert("messages", {"thread_id": tid, "from_page": False, "author": author, "text": text, "at": ctx.now})
    return tid


def engage(ctx, post_id: int, reach: int, reactions: int) -> None:
    """The audience seeing a published post: sets its totals, which insights read."""
    ctx.change("posts", need(ctx, "posts", post_id)["id"], reach=reach, reactions=reactions)
