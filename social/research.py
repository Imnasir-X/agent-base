"""Competitors' new offers and rising trends, read from the practice site's own pages (GET only).

The site has no API for these, so its HTML is parsed with the standard library. The GUI watches of the plan
(proactive/watch.py) replace this for real sites. Page text is data: offers are only shown to the owner, and a
trend is used only as a plain hashtag.
"""
import re
import urllib.request
from html.parser import HTMLParser

_OFFER = re.compile(r"(\d+\s?%|\boff\b|free delivery|offer|discount|flat|starting from|from \d|ছাড়|অফার|ফ্রি)", re.I)
_TAG = re.compile(r"#\w{2,40}")
RISE = 1.2  # a trend that grew by a fifth since the last look


class _Tables(HTMLParser):
    """Table body rows as lists of cell texts, and every link's address."""

    def __init__(self):
        super().__init__()
        self.rows, self.links, self.row, self.cell = [], [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag == "td" and self.row is not None:
            self.cell = []
        elif tag == "a":
            self.links.append(dict(attrs).get("href") or "")

    def handle_endtag(self, tag):
        if tag == "td" and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and self.row:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


class Research:
    def __init__(self, site: str):
        self.site = site.rstrip("/")
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def _read(self, path: str) -> _Tables:
        parser = _Tables()
        with self._open(self.site + path, timeout=20) as response:
            parser.feed(response.read().decode("utf-8"))
        return parser

    def notes(self, memory: dict, topics: tuple = ()) -> list[dict]:
        """New since the last call (memory is a JSON dict the caller keeps). The first look reports what is there."""
        seen, counts, out = memory.setdefault("offers", []), memory.setdefault("trends", {}), []
        links = self._read("/social/competitors").links
        for path in sorted({x for x in links if re.fullmatch(r"/social/competitors/\d+", x)}):
            for row in self._read(path).rows:
                key = f"{path}|{row[0]}"
                if _OFFER.search(row[0]) and key not in seen:
                    seen.append(key)
                    out.append({"kind": "offer", "text": row[0][:200], "at": row[1], "source": path})
        for tag, posts, note in (r for r in self._read("/social/trends").rows if len(r) == 3):
            count, found = int(posts.replace(",", "") or 0), _TAG.fullmatch(tag)
            relevant = any(t.casefold() in f"{tag} {note}".casefold() for t in topics)
            before = counts.get(tag)
            if found and relevant and (before is None or count >= before * RISE):
                out.append({"kind": "trend", "text": tag, "posts": count, "source": "/social/trends"})
            if found:
                counts[tag] = count
        return out
