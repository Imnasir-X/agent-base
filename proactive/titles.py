"""A card's short title and its detail line, from the full sentence the proactive agent writes.

The sentence ("Forward the email "Invoice BT-420 for coffee beans" from Bean Traders to accounts@example.com?") stays
the record: the eval, the console and the task text use it. The app shows the title as the card's headline, which
names the action and where it goes, and the detail as one quiet line, which names the item:
    title  "Forward to accounts@example.com"       detail  "“Invoice BT-420 for coffee beans” from Bean Traders"
Nothing is invented: both parts are cut from the sentence, and a sentence of another shape is its own title.
"""
import re

_NEW_FLOW = " (you have never sent this sender's mail there)"  # shown as the card's warning instead
_SHAPES = [
    (re.compile(r'^Forward the email "(?P<s>.+)" from (?P<w>.+) to (?P<to>\S+@\S+)\?$'),
     lambda m: (f"Forward to {m['to']}", f"“{m['s']}” from {m['w']}")),
    (re.compile(r'^(?P<v>Delete|Archive) the email "(?P<s>.+)" from (?P<w>.+)\?$'),
     lambda m: (f"{m['v']} an email from {m['w']}", f"“{m['s']}”")),
    (re.compile(r'^No answer yet to your forward of "(?P<s>.+)" to (?P<to>\S+)\. Remind them\?$'),
     lambda m: (f"Remind {m['to']}", f"No answer yet to your forward of “{m['s']}”")),
    (re.compile(r'^No answer yet to your (?P<n>\d+) forwards to (?P<to>\S+)\. Remind them\?$'),
     lambda m: (f"Remind {m['to']}", f"No answer yet to your {m['n']} forwards")),
]


def short(text: str) -> tuple[str, str]:
    """(title, detail) for a card; detail is "" when the sentence is short already."""
    plain = str(text or "").replace(_NEW_FLOW, "").strip()
    for shape, cut in _SHAPES:
        found = shape.match(plain)
        if found:
            return cut(found)
    return plain.rstrip("?"), ""
