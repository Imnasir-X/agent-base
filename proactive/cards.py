"""Cards: what the person sees. Suggestions wait per item; those with the same action and belief share a card.

A card's id is its first suggestion's id (every member's `batch`). One card is one
interruption: "Archive 5 newsletters?". An item joins an open card with the same
verb, params and belief; an automatic action joins one the person has not been
around to see. A forward with a new-flow warning always has a card of its own.
"""
CLOSED = ("failed", "accepted", "done", "undone", "never", "dismissed", "done_by_person", "expired")


def batches(suggestions) -> dict[int, list]:
    """{card id: its suggestions}, in the order the cards were made."""
    out: dict[int, list] = {}
    for s in suggestions:
        out.setdefault(s.batch, []).append(s)
    return dict(sorted(out.items()))


def members(suggestions: dict, sid: int) -> list:
    bid = suggestions[sid].batch
    return [s for s in suggestions.values() if s.batch == bid]


def joinable(suggestions: dict, verb: str, params: dict, prop: str, auto: bool, last_active: str) -> int:
    """The id of the card a new suggestion belongs on, or 0 for a card of its own."""
    for s in reversed(suggestions.values()):
        if (s.verb, s.params, s.prop, s.auto, s.new_flow) != (verb, params, prop, auto, False):
            continue
        if not auto and s.status == "open":
            return s.batch
        if auto and s.status == "done" and last_active <= suggestions[s.batch].created:
            if all(m.status == "done" for m in members(suggestions, s.id)):
                return s.batch
    return 0


def view(group: list) -> tuple[str, list]:
    """A card's status, and the suggestions it is about now (those handled elsewhere drop out)."""
    live = [s for s in group if s.status == "open"]
    if live:
        return "open", live
    if any(s.status == "running" for s in group):
        return "running", [s for s in group if s.status in ("running", "accepted", "failed")]
    status = next(c for c in CLOSED if any(s.status == c for s in group))
    return status, [s for s in group if s.status == status]


def text(shown: list) -> str:
    first, n = shown[0], len(shown)
    if n == 1:
        return first.text
    to, senders = first.params.get("to"), {s.who for s in shown}
    if first.verb == "remind":
        return f"No answer yet to your {n} forwards to {to}. Remind them?"
    noun = "orders" if first.item.startswith("shop:") else "emails"
    if noun == "emails" and len(senders) == 1:
        noun += f" from {first.who}"
    return {"archive": f"Archive {n} {noun}?", "delete": f"Delete {n} {noun}?", "forward": f"Forward {n} {noun} to {to}?",
            "set_status": f"Mark {n} {noun} as {to}?"}.get(first.verb, f"{first.verb} {n} {noun}?")
