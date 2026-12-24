"""Step shapes for the planners, site_notes.json, and how a plan step is judged risky.

`risky` is decided per step, from what the step does: a site recipe marks only a button
whose label is a commit (approver's words); the wording fallback reads the clause, but
"order" counts only as a verb, not as the thing ("order #1012"). It only warns early:
approver and the Safety Policy still judge every action.
"""
import json
import re
from pathlib import Path
from urllib.parse import quote_plus, urlparse

from approver import commit_words

NOTES = json.loads((Path(__file__).parent / "site_notes.json").read_text(encoding="utf-8"))
CHANGES = {"page_changes": True}
# "place an order", "order 3 more", "order 2 mugs": buying, whatever the noun rule says
_PLACING = re.compile(r"\b(?:place|submit|confirm)\b.*\border\b|\border\s+\d+\s+(?:more|extra|new|of|x|units?)\b|\border\s+\d{1,2}\s+\w+s\b")
_ORDER_NOUN = re.compile(r"\border(?=\s*#?\d|'s|\s+(?:status|total|page|number|list|history|details)\b)"
                         r"|(?:(?<=\bthe )|(?<=\bof )|(?<=\bthis )|(?<=\bthat ))order\b(?!\s+button)")


def commits(text: str) -> bool:
    text = text.lower()
    return commit_words(text if _PLACING.search(text) else _ORDER_NOUN.sub("item", text))


def app_of(url: str) -> str:
    """The URL's app prefix ("/shop", "/mail"), or ""."""
    path = urlparse(url or "").path
    return next((app for app in NOTES if path == app or path.startswith(app + "/")), "")


def notes_for(url: str) -> list[str]:
    return NOTES.get(app_of(url), {}).get("notes", [])


def step(goal: str, expect: dict, turns: int = 2, risky: bool = False) -> dict:
    return {"goal": goal, "expect": expect, "max_turns": turns, "risky": risky}


def press(label: str) -> dict:
    """A button that posts: the only kind of recipe step that can be risky."""
    return step(f"Click '{label}'", CHANGES, risky=commit_words(label))


def follow(label: str) -> dict:
    return step(f"Open the '{label}' link", CHANGES)


def fill(field: str, value: str) -> dict:
    if field == "Category":
        return step(f"Choose '{value}' in {field}", {"option_selected": value})
    return step(f"Type '{value}' into {field}", {"field_value": [field, value]})


def answer(question: str, seen: str) -> dict:
    return step(f"Answer the question: {question[:160]}", {"text_visible": seen})


def open_list(section: str) -> dict:
    return step(f"Open {section}", {"url_contains": f"/shop/{section.lower()}"})


def narrow(field: str, value: str, part: str) -> dict:
    return step(f"Choose '{value}' in the {field} list and click 'Filter'", {"url_contains": f"{part}={quote_plus(value)}"}, 3)


def reach(kind: str, key: str, opened: bool = True) -> list[dict]:
    """Search the object's list, then (unless the list is enough) open its page."""
    if kind == "email":
        return [step(f"Open the email '{key}' from the folder list", {"url_contains": "/mail/message/"}, 3)]
    section, shown = NOTES["/shop"]["reach"][kind], f"#{key}" if kind == "order" else key
    search = step(f"Open {section} and search for '{key}'", {"text_visible": shown}, 4)
    if not opened:
        return [search]
    if kind == "order":
        return [search, step(f"Open order #{key}", {"url_contains": f"/shop/orders/{key}"})]
    return [search, step(f"Open '{key}' from the list", {"url_contains": f"/shop/{section.lower()}/"})]
