"""What the owner's answers teach: how often each kind of card is taken, which topics they refuse, their hours.

Simple counts in a JSON dict (the mail and shop user model does not fit: its propositions are about items).
"""
from social.writer import best_hour

REFUSALS = 2  # a topic dismissed this often and never taken is not drafted again
OWN_HOUR = 3  # the owner moved posts to this hour this often: it is their hour


class Learning:
    def __init__(self, stats: dict):
        self.stats = stats
        for key in ("kinds", "topics", "hours"):
            stats.setdefault(key, {})

    def note(self, group: str, name: str, what: str) -> None:
        row = self.stats[group].setdefault(name, {})
        row[what] = row.get(what, 0) + 1

    def accept_rate(self, kind: str) -> float | None:
        row = self.stats["kinds"].get(kind, {})
        answered = row.get("accepted", 0) + row.get("dismissed", 0)
        return row.get("accepted", 0) / answered if answered else None

    def unwanted_kind(self, kind: str) -> bool:
        """For insights: three dismissed and none taken. Drafts for customers and spam warnings are never muted."""
        row = self.stats["kinds"].get(kind, {})
        return row.get("dismissed", 0) >= 3 and not row.get("accepted", 0)

    def refused(self, topic: str) -> bool:
        row = self.stats["topics"].get(topic, {})
        return row.get("dismissed", 0) >= REFUSALS and not row.get("accepted", 0)

    def moved_to(self, hour: int) -> None:
        self.stats["hours"][str(hour)] = self.stats["hours"].get(str(hour), 0) + 1

    def hour(self, insights: dict) -> int:
        chosen = self.stats["hours"]
        own = max(chosen, key=lambda h: chosen[h], default=None)
        return int(own) if own is not None and chosen[own] >= OWN_HOUR else best_hour(insights)
