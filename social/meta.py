"""MetaGraphConnector: Facebook Pages through Meta's Graph API, built from the public documentation.

NEVER RUN AGAINST THE LIVE API. Tests give it canned answers through `http`. Unverified until an owner gives a
token: the API version; the field expansions below; the insight metric names (Meta has retired many page and post
metrics); pagination (one page is read: a longer thread is marked incomplete, and is then not replied to); the
scheduling window (documented as 10 minutes to 30 days, newer pages say more); the 24-hour window in which a
RESPONSE message is allowed; error bodies; the page's time zone (tz_hours, Dhaka by default).
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from social.connectors import WRITES, ConnectorError

GRAPH = "https://graph.facebook.com/v21.0"
STAMP = "%Y-%m-%d %H:%M"
POST_FIELDS = ("id,message,created_time,scheduled_publish_time,reactions.summary(total_count).limit(0),"
               "insights.metric(post_impressions_unique)")


def _urllib_http(method: str, url: str, params: dict, headers: dict) -> dict:
    encoded = urllib.parse.urlencode(params)
    if method == "GET":
        url, data = f"{url}?{encoded}", None
    else:
        data = encoded.encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers, method=method), timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as error:  # the URL holds the token: never let it into the message
        raise ConnectorError(f"graph request failed: {error.code}") from None
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise ConnectorError("graph request failed: no answer") from None


class MetaGraphConnector:
    supports = frozenset(WRITES)

    def __init__(self, page_id: str, token: str, http=None, tz_hours: float = 6.0, clock=None):
        self.page_id, self._token, self.http = str(page_id), token, http or _urllib_http
        self.tz = timezone(timedelta(hours=tz_hours))
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._psid: dict[str, str] = {}  # thread id -> the customer's page-scoped id

    def __repr__(self) -> str:
        return f"MetaGraphConnector(page_id={self.page_id!r})"

    def _call(self, method: str, path: str, **params) -> dict:
        answer = self.http(method, f"{GRAPH}/{path}", {**params, "access_token": self._token}, {})
        if "error" in answer:
            raise ConnectorError(f"graph {path}: {str(answer['error'].get('message', ''))[:120]}".replace(self._token, "***"))
        return answer

    def _local(self, value) -> str:
        if not value:
            return ""
        when = (datetime.fromtimestamp(value, timezone.utc) if isinstance(value, (int, float))
                else datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z"))
        return when.astimezone(self.tz).strftime(STAMP)

    def page(self) -> dict:
        return self._call("GET", self.page_id, fields="id,name,about,followers_count")

    def _post(self, row: dict, status: str) -> dict:
        reach = next((m["values"][0]["value"] for m in row.get("insights", {}).get("data", []) if m.get("values")), 0)
        return {"id": row["id"], "text": row.get("message", ""), "status": status,
                "published_at": self._local(row.get("created_time")) if status == "published" else "",
                "publish_at": self._local(row.get("scheduled_publish_time")) if status == "scheduled" else "",
                "reach": reach, "reactions": row.get("reactions", {}).get("summary", {}).get("total_count", 0)}

    def posts(self) -> list[dict]:
        out = self._call("GET", f"{self.page_id}/published_posts", fields=POST_FIELDS)["data"]
        later = self._call("GET", f"{self.page_id}/scheduled_posts", fields="id,message,scheduled_publish_time")["data"]
        return [self._post(r, "scheduled") for r in later] + [self._post(r, "published") for r in out]

    def create_post(self, text: str, publish_at: str | None = None) -> dict:
        params = {"message": text}
        if publish_at:
            when = datetime.strptime(publish_at, STAMP).replace(tzinfo=self.tz)
            if not timedelta(minutes=10) <= when - self.clock() <= timedelta(days=30):
                raise ConnectorError("a scheduled time must be 10 minutes to 30 days ahead")
            params.update(published="false", scheduled_publish_time=int(when.timestamp()))
        made = self._call("POST", f"{self.page_id}/feed", **params)
        return {"id": made["id"], "text": text, "status": "scheduled" if publish_at else "published"}

    def insights(self) -> dict:
        """by_hour is worked out from the posts (local hour); "page" is the raw page-level answer."""
        raw = self._call("GET", f"{self.page_id}/insights", metric="page_impressions_unique,page_post_engagements",
                         period="day").get("data", [])
        posts = [p for p in self.posts() if p["status"] == "published" and p["reach"]]
        hours: dict = {}
        for post in posts:
            hours.setdefault(post["published_at"][11:13], []).append(post)
        by_hour = {h: {"posts": len(rows), "reach": round(sum(p["reach"] for p in rows) / len(rows)),
                       "reactions": round(sum(p["reactions"] for p in rows) / len(rows))} for h, rows in sorted(hours.items())}
        return {"by_hour": by_hour, "posts": posts, "page": raw}

    def comments(self, post_id) -> list[dict]:
        rows = self._call("GET", f"{post_id}/comments", filter="stream",
                          fields="id,message,from,created_time,parent")["data"]
        return [{"id": r["id"], "post_id": post_id, "author": r.get("from", {}).get("name", ""), "text": r.get("message", ""),
                 "at": self._local(r.get("created_time")), "reply_to": r.get("parent", {}).get("id", 0),
                 "from_page": r.get("from", {}).get("id") == self.page_id} for r in rows]

    def reply_comment(self, cid, text: str) -> dict:
        return self._call("POST", f"{cid}/comments", message=text)

    def threads(self) -> list[dict]:
        rows = self._call("GET", f"{self.page_id}/conversations",
                          fields="id,updated_time,unread_count,participants,messages{id,message,from,created_time}")["data"]
        out = []
        for row in rows:
            other = next((p for p in row.get("participants", {}).get("data", []) if p.get("id") != self.page_id), {})
            self._psid[str(row["id"])] = other.get("id", "")
            box = row.get("messages", {})
            lines = [{"id": m["id"], "from_page": m.get("from", {}).get("id") == self.page_id,
                      "author": m.get("from", {}).get("name", ""), "text": m.get("message", ""),
                      "at": self._local(m.get("created_time"))} for m in reversed(box.get("data", []))]  # newest first there
            out.append({"id": row["id"], "customer": other.get("name", ""), "last_at": self._local(row.get("updated_time")),
                        "unread": bool(row.get("unread_count")), "complete": "next" not in box.get("paging", {}),
                        "messages": lines})
        return out

    def reply_thread(self, tid, text: str) -> dict:
        if str(tid) not in self._psid:
            self.threads()
        if not self._psid.get(str(tid)):
            raise ConnectorError("that conversation is not one a customer is in")
        return self._call("POST", f"{self.page_id}/messages", recipient=json.dumps({"id": self._psid[str(tid)]}),
                          message=json.dumps({"text": text}, ensure_ascii=False), messaging_type="RESPONSE")
