"""The cards and their answers: the state behind agent.py, and what the owner's answer does.

Card: {id, kind: reply_draft|post_draft|quiet_page|insight|flag, status: open|accepted|dismissed|failed|expired,
key, text (what the card says), draft, when, needs_input, why, topic, created, action, result}.
feedback(id, "accept"|"dismiss"|"edit"): edit changes the draft (and time) and leaves the card open, so that what
is accepted is what was seen. State (cards, counts) is one JSON file at model_path.
"""
import json
import os
import threading
from pathlib import Path

from social import sources
from social.connectors import ConnectorError
from social.learning import Learning
from social.limits import Action
from social.writer import PLACEHOLDER

DRAFTS = ("reply_draft", "post_draft", "quiet_page")


class CardDesk:
    def __init__(self, connector_for_reading, writer, hands, model_path, *, facts=None, lang="bn", avoid=(),
                 topics=(), research=None, budget=8):
        self.reader, self.writer, self.hands, self.path = connector_for_reading, writer, hands, Path(model_path)
        self.facts, self.lang, self.avoid = dict(facts or {}), lang, tuple(avoid)
        self.topics, self.research, self.budget = tuple(topics), research, budget
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.cards = {int(k): v for k, v in data.get("cards", {}).items()}
        self.seen, self.memory = set(data.get("seen", [])), data.get("research", {})
        self.learning, self.now = Learning(data.get("stats", {})), data.get("now", "")
        self.lock = threading.RLock()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".tmp")
        data = {"cards": self.cards, "seen": sorted(self.seen), "research": self.memory, "stats": self.learning.stats,
                "now": self.now}
        part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)

    def _room(self) -> bool:
        return sum(c["created"][:10] == self.now[:10] for c in self.cards.values()) < self.budget

    def _add(self, kind: str, key: str, text: str, **extra) -> dict | None:
        if key in self.seen or not self._room() or (kind == "insight" and self.learning.unwanted_kind(kind)):
            return None
        card = {"id": len(self.cards) + 1, "kind": kind, "status": "open", "key": key, "text": text, "draft": "",
                "when": "", "needs_input": False, "why": "", "topic": "", "created": self.now, "action": None,
                "result": None, **extra}
        card["needs_input"] = bool(PLACEHOLDER.search(card["draft"]))
        self.cards[card["id"]] = card
        self.seen.add(key)
        self.learning.note("kinds", kind, "shown")
        return card

    def feedback(self, card_id: int, verdict: str, text: str | None = None, when: str | None = None,
                 now: str | None = None) -> dict:
        with self.lock:
            self.now = now or self.now
            card = self.cards.get(card_id)
            if not card or card["status"] != "open" or verdict not in ("accept", "dismiss", "edit"):
                return {"ok": False, "reason": "no open card like that", "card": card}
            result = self._edit(card, text, when) if verdict == "edit" else (
                self._accept(card) if verdict == "accept" else self._close(card, "dismissed"))
            self.save()
            return {**result, "card": card}

    def accept_all(self, card_ids: list[int], now: str | None = None) -> list[dict]:
        """One "approve all" for the reply drafts the owner saw on one batch card: each runs bound to its own text.

        Only the ids listed (what was on screen) are accepted; caps, the no-unsolicited rule and each draft's own
        checks still apply one by one. Edit a draft first (feedback "edit") to change just that one."""
        drafts = [i for i in card_ids if (self.cards.get(i) or {}).get("kind") == "reply_draft"]
        return [{"id": i, **self.feedback(i, "accept", now=now)} for i in drafts]

    def _edit(self, card: dict, text: str | None, when: str | None) -> dict:
        if card["kind"] not in DRAFTS:
            return {"ok": False, "reason": "nothing to edit"}
        if text is not None:
            card["draft"], card["needs_input"] = text, bool(PLACEHOLDER.search(text))
        if when is not None and card["when"] and when != card["when"]:
            card["when"] = when
            if when:
                self.learning.moved_to(int(when[11:13]))
        self.learning.note("kinds", card["kind"], "edited")
        return {"ok": True, "reason": ""}

    def _close(self, card: dict, status: str) -> dict:
        card["status"] = status
        self.learning.note("kinds", card["kind"], status)
        if card["topic"] and card["kind"] != "reply_draft":
            self.learning.note("topics", card["topic"], status)
        return {"ok": True, "reason": ""}

    def _accept(self, card: dict) -> dict:
        if card["kind"] not in DRAFTS:
            return self._close(card, "accepted")
        if card["needs_input"]:
            return {"ok": False, "reason": f"fill in {', '.join(PLACEHOLDER.findall(card['draft']))} first"}
        try:
            if card["kind"] == "reply_draft":
                if card["key"] not in {i["key"] for i in sources.incoming(self.reader, self.reader.posts())}:
                    card["status"] = "expired"
                    return {"ok": False, "reason": "it was answered in the meantime"}
            elif card["when"] and card["when"] <= self.now:
                later = sources.next_slot(int(card["when"][11:13]), self.now, self.reader.posts())
                if not later:  # an empty time would publish at the next tap
                    return {"ok": False, "reason": "that time has passed and every day this week has a post: pick a time"}
                card["when"] = later
                return {"ok": False, "reason": f"that time has passed; it now says {card['when']}: accept again"}
        except ConnectorError as error:
            return {"ok": False, "reason": str(error)}
        kind = card["action"]["kind"] if card["kind"] == "reply_draft" else ("schedule" if card["when"] else "publish")
        action = Action(**{**card["action"], "kind": kind}, text=card["draft"], now=self.now, when=card["when"])
        card["result"] = result = self.hands.run(action)
        if result["ok"]:
            self._close(card, "accepted")
        elif result["hand"] != "none":
            card["status"] = "failed"
        return {"ok": result["ok"], "reason": result["reason"]}  # refused: the card stays open

    def failed(self, card_id: int) -> None:
        """The GUI run changed nothing (the data says so): free the cap and let it be drafted again."""
        with self.lock:
            card = self.cards[card_id]
            card["status"] = "failed"
            self.seen.discard(card["key"])
            if card["result"] and card["result"].get("ticket"):
                self.hands.limits.release(card["result"]["ticket"])
            self.save()
