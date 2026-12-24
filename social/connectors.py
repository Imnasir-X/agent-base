"""The API hand (opt-in; the GUI is the default) and the read paths: one Connector shape for every platform.

Shapes, the same from every connector:
  post    {id, text, status, published_at, publish_at, reach, reactions}
  comment {id, post_id, author, text, at, reply_to, from_page}
  thread  {id, customer, last_at, unread, complete, messages: [{id, from_page, author, text, at}]} oldest first;
          complete is False when older messages were not fetched (then nobody can tell who started it)
Times are "YYYY-MM-DD HH:MM". The token is a secret: it is kept private and is never part of an error or a repr.
meta.py holds the real platform's connector.
"""
import json
import urllib.error
import urllib.request
from typing import Protocol

WRITES = ("publish", "schedule", "reply_comment", "reply_thread")


class ConnectorError(RuntimeError):
    pass


class Connector(Protocol):
    supports: frozenset

    def page(self) -> dict: ...
    def posts(self) -> list[dict]: ...
    def create_post(self, text: str, publish_at: str | None = None) -> dict: ...
    def insights(self) -> dict: ...
    def comments(self, post_id) -> list[dict]: ...
    def reply_comment(self, cid, text: str) -> dict: ...
    def threads(self) -> list[dict]: ...
    def reply_thread(self, tid, text: str) -> dict: ...


class LocalConnector:
    """The practice site's JSON API, over urllib."""

    supports = frozenset(WRITES)

    def __init__(self, base_url: str, token: str, timeout: float = 20.0):
        self.base, self._token, self.timeout = base_url.rstrip("/"), token, timeout
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # the site is on this machine
        self.writes: list[str] = []  # paths written to, for the eval's routing check

    def __repr__(self) -> str:
        return f"LocalConnector({self.base!r})"

    def _call(self, path: str, body: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json", "X-Actor": "agent"}
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(f"{self.base}/social/api{path}", data=data, headers=headers)
        try:
            with self._open(request, timeout=self.timeout) as response:
                answer = json.load(response)
        except urllib.error.HTTPError as error:
            raise ConnectorError(f"{path} failed: {error.code}") from None
        except (urllib.error.URLError, TimeoutError, ValueError):
            raise ConnectorError(f"{path} failed: the site did not answer") from None
        if body is not None:
            self.writes.append(path)
        return answer

    def page(self) -> dict:
        return self._call("/page")

    def posts(self) -> list[dict]:
        return self._call("/posts")["posts"]

    def create_post(self, text: str, publish_at: str | None = None) -> dict:
        return self._call("/posts", {"text": text, **({"publish_at": publish_at} if publish_at else {})})

    def insights(self) -> dict:
        return self._call("/insights")

    def comments(self, post_id) -> list[dict]:
        return self._call(f"/posts/{int(post_id)}/comments")["comments"]

    def reply_comment(self, cid, text: str) -> dict:
        return self._call(f"/comments/{int(cid)}/reply", {"text": text})

    def threads(self) -> list[dict]:
        return [{**t, "complete": True} for t in self._call("/threads")["threads"]]

    def reply_thread(self, tid, text: str) -> dict:
        return self._call(f"/threads/{int(tid)}/reply", {"text": text})
