"""What the agent read on pages it has left, so an answer can use more than the page on screen.

The policy puts an optional "note" on any action (policy_prompt.py); the reducer keeps it when the turn's actions are
grounded, because the reading is true even if the click then fails. whole_list.py adds the policy's own answer for
each page of a list, marked "list". Notes are page text, so they are untrusted: shown back beside the page text only,
never in the subgoal, agent memory, safety, scope or mandate.
"""
from logger import scrub

MOST = 12
CHARS = 300


def clean(text, chars: int = CHARS) -> str:
    return scrub(" ".join(str(text or "").split()))[:chars]  # scrub first: a cut secret would not be recognised


def add(notes: list, entry: dict) -> list:
    """notes plus entry, at most MOST: the oldest note goes first, a list's page answers last."""
    out = list(notes) + [entry]
    while len(out) > MOST:
        out.pop(next((i for i, note in enumerate(out) if not note.get("list")), 0))
    return out


def keep(notes: list, actions, url: str) -> list:
    """The notes after a turn's actions (dicts); the same words for the same page are kept once."""
    page = scrub(url)
    for action in actions or []:
        text = clean((action.get("params") or {}).get("note"))
        if text and not any((note["page"], note["note"]) == (page, text) for note in notes):
            notes = add(notes, {"page": page, "note": text})
    return notes
