"""What deserves a card: each function reads the platform and returns candidates (dicts), most urgent first.

A candidate's key names the thing it is about, so it is shown once.
"""
from datetime import datetime, timedelta
from statistics import median

from social.classify import classify, language, topic_of

QUIET_DAYS = 5
STANDOUT = 3.0  # times the median reach
STAMP = "%Y-%m-%d %H:%M"


def incoming(reader, posts: list) -> list[dict]:
    """Unanswered comments and threads, oldest first, each classified."""
    out = []
    for post in (p for p in posts if p["status"] == "published"):
        comments = reader.comments(post["id"])
        answered = {c["reply_to"] for c in comments if c["from_page"]}
        for c in comments:
            if not c["from_page"] and c["id"] not in answered:
                out.append({"key": f"comment:{c['id']}", "what": "comment", "target": c["id"], "post_id": post["id"],
                            "person": c["author"], "question": c["text"], "at": c["at"], "starter": "",
                            "post": post["text"]})
    for t in reader.threads():
        lines = t["messages"]
        if lines and not lines[-1]["from_page"]:
            unanswered = []
            for line in reversed(lines):
                if line["from_page"]:
                    break
                unanswered.insert(0, line["text"])
            starter = "customer" if t["complete"] and not lines[0]["from_page"] else ""
            out.append({"key": f"thread:{t['id']}:{lines[-1]['id']}", "what": "thread", "target": t["id"], "post_id": "",
                        "person": t["customer"], "question": " ".join(unanswered), "at": lines[-1]["at"],
                        "starter": starter, "post": ""})
    for item in out:
        item.update(kind=classify(item["question"]), topic=topic_of(item["question"]), lang=language(item["question"]))
    return sorted(out, key=lambda i: i["at"])


def standouts(posts: list, now: str) -> list[dict]:
    reached = [p for p in posts if p["status"] == "published" and p["reach"]]
    if len(reached) < 4:
        return []
    middle = median(p["reach"] for p in reached)
    since = (datetime.strptime(now, STAMP) - timedelta(days=3)).strftime(STAMP)
    return [{"key": f"insight:{p['id']}", "post": p, "times": p["reach"] / middle}
            for p in reached if p["published_at"] >= since and p["reach"] >= STANDOUT * middle]


def quiet_since(posts: list, now: str) -> str:
    """The last post's time when the page has been silent for QUIET_DAYS with nothing scheduled, else ""."""
    if any(p["status"] == "scheduled" for p in posts):
        return ""
    last = max((p["published_at"] for p in posts if p["status"] == "published"), default="")
    limit = (datetime.strptime(now, STAMP) - timedelta(days=QUIET_DAYS)).strftime(STAMP)
    return last if last and last < limit else ""


def next_slot(hour: int, now: str, posts: list) -> str:
    """The next time at this hour that is at least 30 minutes ahead, on a day with no post yet."""
    start = datetime.strptime(now, STAMP)
    taken = {(p["publish_at"] or p["published_at"])[:10] for p in posts}
    for day in range(8):
        when = (start + timedelta(days=day)).replace(hour=hour, minute=0)
        if when - start >= timedelta(minutes=30) and when.strftime("%Y-%m-%d") not in taken:
            return when.strftime(STAMP)
    return ""
