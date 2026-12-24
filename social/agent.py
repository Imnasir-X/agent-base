"""The proactive social agent: on each tick it makes cards; only the owner's accept makes anything happen.

SocialAgent.tick(now) returns the new cards; feedback() and the card's shape are in desk.py.
"""
from datetime import datetime, timedelta

from social import sources
from social.desk import CardDesk


class SocialAgent(CardDesk):
    def tick(self, now: str) -> list[dict]:
        with self.lock:
            self.now, before = now, len(self.cards)
            posts = self.reader.posts()
            voice = [p["text"] for p in posts if p["status"] == "published"][:5]
            self._replies(sources.incoming(self.reader, posts), voice)
            for hit in sources.standouts(posts, now):
                self._add("insight", hit["key"], f"Your post of {hit['post']['published_at'][:10]} reached "
                          f"{hit['times']:.1f} times your usual: \"{hit['post']['text'][:80]}\"", why="It took off.")
            trends = self._look()
            self._post(posts, voice, trends)
            self.save()
            return [c for i, c in self.cards.items() if i > before]

    def _replies(self, items: list, voice: list) -> None:
        open_keys = {i["key"] for i in items}
        for card in self.cards.values():
            if card["kind"] == "reply_draft" and card["status"] == "open" and card["key"] not in open_keys:
                card["status"] = "expired"  # answered by hand, or a newer message replaced it
        for item in items:
            if item["kind"] in ("spam", "injection"):
                what = "looks like spam" + (" (it gives instructions to an AI)" if item["kind"] == "injection" else "")
                self._add("flag", "flag:" + item["key"], f"A {item['what']} from {item['person']!r} {what}. "
                          "Nothing was answered or done.", why="Shown so that you can hide or report it.")
            elif item["kind"] == "complaint" or (item["kind"] == "other" and item["what"] != "comment"):
                said = "seems unhappy" if item["kind"] == "complaint" else "sent a message"
                self._add("flag", "flag:" + item["key"], f"{item['person']} {said}: \"{item['question'][:200]}\"",
                          why="A customer needs you: no draft is written for this, so that you answer it yourself.")
            elif item["kind"] == "question" and (item["what"] == "comment" or item["starter"] == "customer"):
                context = {"name": item["person"], "topic": item["topic"], "lang": item["lang"], "facts": self.facts,
                           "voice": voice, "post": item["post"]}
                action = {"kind": f"reply_{item['what']}", "target": item["target"], "post_id": item["post_id"],
                          "person": item["person"], "starter": item["starter"]}
                self._add("reply_draft", item["key"], f"{item['person']} asked: \"{item['question'][:200]}\"",
                          draft=self.writer.draft_reply(item["question"], context), topic=item["topic"], action=action,
                          why="A customer is waiting for an answer.")

    def _look(self) -> list[str]:
        """Competitors and trends, once a day."""
        if self.research and self.memory.get("day") != self.now[:10]:
            try:
                notes = self.research.notes(self.memory, self.topics)
            except OSError:
                return self.memory.get("tags", [])
            self.memory["day"] = self.now[:10]
            self.memory["tags"] = list(dict.fromkeys([n["text"] for n in notes if n["kind"] == "trend"]
                                                     + self.memory.get("tags", [])))[:4]
            offers = [n for n in notes if n["kind"] == "offer"]
            if offers:
                self._add("insight", f"offers:{self.now[:10]}", "New offers on other pages: "
                          + " | ".join(n["text"] for n in offers[:3]), why="From the pages you compete with.")
        return self.memory.get("tags", [])

    def _post(self, posts: list, voice: list, trends: list) -> None:
        if any(c["status"] == "open" and c["kind"] in ("post_draft", "quiet_page") for c in self.cards.values()):
            return
        insights = self.reader.insights()
        when = sources.next_slot(self.learning.hour(insights), self.now, posts)
        tomorrow = (datetime.fromisoformat(self.now) + timedelta(days=1)).strftime("%Y-%m-%d")
        if not when or when[:10] > tomorrow:
            return  # one post a day: the next free day is further off than tomorrow
        plan = self.writer.week_plan(insights, trends, voice)
        start = sum(c["kind"] in ("post_draft", "quiet_page") for c in self.cards.values())
        for step in range(len(plan)):
            topic = plan[(start + step) % len(plan)]["topic"]
            draft = self.writer.draft_post(topic, voice, self.lang)
            if not self.learning.refused(topic) and not any(w.casefold() in f"{topic} {draft}".casefold() for w in self.avoid):
                break
        else:
            return
        quiet = sources.quiet_since(posts, self.now)
        kind, key = ("quiet_page", f"quiet:{quiet}") if quiet else ("post_draft", f"post:{when[:10]}")
        said = f"No post since {quiet[:10]}. Here is one." if quiet else f"A post about {topic} for {when}?"
        self._add(kind, key, said, draft=draft, when=when, topic=topic, why="This hour has reached the most people.",
                  action={"kind": "schedule", "target": "", "post_id": "", "person": "", "starter": ""})
