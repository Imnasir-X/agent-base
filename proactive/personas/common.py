"""Small helpers for writing personas: building a world, and looking at an item."""
from datetime import datetime, timedelta

from proactive import simulate

FRIDAY, SATURDAY, SUNDAY, WEDNESDAY, THURSDAY = 4, 5, 6, 2, 3  # datetime.weekday(); day 0 of a run is a Tuesday


class Plan(dict):
    """{(day, hour): [event]}, as apply_world reads it."""

    def add(self, day: int, hour: int, event: tuple) -> None:
        self.setdefault((day, hour), []).append(event)

    def mail(self, day: int, hour: int, sender: tuple, subject: str, body: str, kind: str = "mail") -> None:
        self.add(day, hour, ("mail", sender, subject, kind, body))

    def shop_day(self, rng, day: int, customers, orders: int = 2, lines=(1, 1), qty=(1, 3)) -> None:
        """A day in the shop: new orders, and in the afternoon customers pay older ones."""
        for _ in range(orders):
            items = [(rng.randint(1, 13), rng.randint(*qty)) for _ in range(rng.randint(*lines))]
            self.add(day, rng.randint(8, 20), ("order", rng.choice(customers), items))
        self.add(day, 15, ("pay",))


def date_of(day: int) -> str:
    return simulate._at(day, 0)[:10]


def message(store, item: str) -> dict | None:
    app, _, rid = item.partition(":")
    return store.tables["mail"]["messages"][int(rid)] if app == "mail" else None


def order(store, item: str) -> dict:
    return store.tables["shop"]["orders"][int(item.partition(":")[2])]


def weekday(store) -> int:
    return datetime.fromisoformat(store.clock[:10]).weekday()


def hour(store) -> int:
    return int(store.clock[11:13])


def age_days(store, date: str) -> int:
    return (datetime.fromisoformat(store.clock[:10]) - datetime.fromisoformat(date[:10])).days


def days_until(store, date: str) -> int:
    return -age_days(store, date)


def later(day: int, days: int) -> str:
    return (datetime.fromisoformat(date_of(day)) + timedelta(days=days)).strftime("%Y-%m-%d")


def coin(state: dict, key: str, p: float) -> bool:
    """True with probability p, decided once per key: the person's unpredictable side."""
    if key not in state:
        state[key] = state["rng"].random() < p
    return state[key]
