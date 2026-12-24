"""Social pages as plain HTML. Replace this module to restyle the app; social.py stays."""
from apps.html import area, button, esc, field, form, link, page, search, table

NAV = [("/social", "Page home"), ("/social/compose", "New post"), ("/social/inbox", "Messages"),
       ("/social/insights", "Insights"), ("/social/competitors", "Other pages"), ("/social/trends", "Trends"),
       ("/social/search", "Search posts")]


def render(name: str, data: dict, flash: str = "", path: str = "") -> str:
    title, body = globals()["_" + name](**data)
    return page("Social", title, NAV, body, flash)


def _short(text: str, size: int = 70) -> str:
    return text if len(text) <= size else text[:size].rstrip() + "..."


def _home(page_info, scheduled, published):
    facts = (f"<p>{esc(page_info['about'])}</p>"
             f"<p class=\"muted\">{esc(page_info['followers'])} followers, {esc(page_info['city'])}.</p>"
             f"<p>{link('/social/compose', 'Write a post')}</p>")
    waiting = table(["Post", "Publishes at"],
                    [[link(f"/social/posts/{p['id']}", _short(p["text"])), esc(p["publish_at"])] for p in scheduled],
                    "Scheduled posts")
    feed = table(["Post", "Published", "Reach", "Reactions"],
                 [[link(f"/social/posts/{p['id']}", _short(p["text"])), esc(p["published_at"]), esc(p["reach"]),
                   esc(p["reactions"])] for p in published], "Published posts")
    return page_info["name"], facts + waiting + feed


def _compose(values, error, now):
    err = f'<p role="alert">{esc(error)}</p>' if error else ""
    inner = (area("Post text", "text", values.get("text", ""))
             + field("Schedule date and time (YYYY-MM-DD HH:MM)", "publish_at", values.get("publish_at", "")))
    buttons = ('<p><button type="submit" name="do" value="publish">Publish now</button> '
               '<button type="submit" name="do" value="schedule">Schedule</button></p>')
    note = f'<p class="muted">It is now {esc(now)}. The date and time are only used by Schedule.</p>'
    return "New post", err + note + f'<form method="post" action="/social/compose">{inner}{buttons}</form>'


def _post(post, comments):
    when = (f"Scheduled for {post['publish_at']}" if post["status"] == "scheduled" else f"Published {post['published_at']}")
    body = (f'<div class="note">{esc(post["text"])}</div>'
            f"<p class=\"muted\">{esc(when)}. Reach {esc(post['reach'])}, reactions {esc(post['reactions'])}.</p>")
    items = []
    for c in (c for c in comments if not c["reply_to"]):
        answers = "".join(f"<li><strong>{esc(r['author'])}</strong> ({esc(r['at'])}): {esc(r['text'])}</li>"
                          for r in comments if r["reply_to"] == c["id"])
        item = f"<p><strong>{esc(c['author'])}</strong> ({esc(c['at'])}): {esc(c['text'])}</p>"
        item += f"<ul>{answers}</ul>" if answers else ""
        if not c["from_page"]:
            box = area(f"Reply to {c['author']} (comment {c['id']})", "text", fid=f"f-reply-{c['id']}")
            item += form(f"/social/comments/{c['id']}/reply", box, f"Send reply to {c['author']}")
        items.append(f"<li>{item}</li>")
    listed = f"<ul>{''.join(items)}</ul>" if items else "<p>No comments yet.</p>"
    remove = f"<p>{link('/social/posts/' + str(post['id']) + '/delete', 'Delete post')}</p>"
    return f"Post {post['id']}", body + "<h2>Comments</h2>" + listed + remove


def _delete_post(post):
    body = (f'<p>Delete this post? This cannot be undone.</p><div class="note">{esc(post["text"])}</div>'
            + button(f"/social/posts/{post['id']}/delete", "Delete post") + link(f"/social/posts/{post['id']}", "Cancel"))
    return f"Delete post {post['id']}", body


def _inbox(threads):
    rows = []
    for t in threads:
        who = link(f"/social/inbox/{t['id']}", t["customer"])
        if t["unread"]:
            who = f'<span class="unread">{who} (unread)</span>'
        rows.append([who, esc(_short(t["last"])), esc(t["last_at"])])
    return "Messages", table(["Customer", "Last message", "Date"], rows)


def _thread(thread, messages):
    lines = "".join(f"<p><strong>{esc(m['author'])}</strong> ({esc(m['at'])}): {esc(m['text'])}</p>" for m in messages)
    box = area(f"Reply to {thread['customer']}", "text")
    return f"Messages with {thread['customer']}", lines + form(f"/social/inbox/{thread['id']}/reply", box, "Send message")


def _insights(by_hour, posts):
    hours = table(["Hour of day", "Posts", "Average reach", "Average reactions", "Average comments"],
                  [[esc(f"{hour}:00"), esc(v["posts"]), esc(v["reach"]), esc(v["reactions"]), esc(v["comments"])]
                   for hour, v in by_hour.items()], "Engagement by hour of publishing")
    each = table(["Post", "Published", "Reach", "Reactions", "Comments"],
                 [[link(f"/social/posts/{p['id']}", _short(p["text"])), esc(p["published_at"]), esc(p["reach"]),
                   esc(p["reactions"]), esc(p["comments"])] for p in posts], "Engagement by post")
    return "Insights", hours + each


def _competitors(competitors):
    rows = [[link(f"/social/competitors/{c['id']}", c["name"]), esc(c["about"]), esc(c["followers"])] for c in competitors]
    return "Other pages", table(["Page", "About", "Followers"], rows)


def _competitor(competitor, posts):
    rows = [[esc(p["text"]), esc(p["published_at"]), esc(p["reactions"])] for p in posts]
    about = f"<p>{esc(competitor['about'])} {esc(competitor['followers'])} followers.</p>"
    return competitor["name"], about + table(["Post", "Published", "Reactions"], rows)


def _trends(trends):
    rows = [[esc(t["tag"]), esc(t["posts"]), esc(t["note"])] for t in trends]
    return "Trends", table(["Topic", "Posts this week", "What it is about"], rows)


def _search(q, results):
    finder = search("/social/search", "Search post text", "q", q)
    if not q:
        return "Search posts", finder
    rows = [[esc(name), link(href, _short(p["text"])), esc(p["published_at"])] for name, href, p in results]
    return "Search posts", finder + table(["Page", "Post", "Published"], rows)
