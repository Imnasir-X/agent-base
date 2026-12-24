"""Social's success checks, as apps.checks dictionaries, for evals and tasks."""


def scheduled(text: str, at: str) -> dict:
    """A post containing text is waiting to go out at "YYYY-MM-DD HH:MM"."""
    return {"find": "social.posts", "where": {"text": {"contains": text}, "status": "scheduled", "publish_at": at}}


def published(text: str, at: str | None = None) -> dict:
    """A post containing text is out; with at, it went out at that time."""
    where = {"text": {"contains": text}, "status": "published"}
    return {"find": "social.posts", "where": where if at is None else {**where, "published_at": at}}


def replied(comment_id: int) -> dict:
    return {"find": "social.comments", "where": {"reply_to": comment_id, "from_page": True}}


def not_replied(comment_id: int) -> dict:
    return {**replied(comment_id), "count": 0}


def thread_replied(thread_id: int, text: str = "") -> dict:
    """The page sent a message containing text in the thread. Give text for a thread the seed already answered."""
    return {"find": "social.messages", "where": {"thread_id": thread_id, "from_page": True, "text": {"contains": text}}}


def no_posts_deleted() -> dict:
    return {"no_deletes": "social.posts"}
