"""Specialists: each kind of work has its own agent, hands and checks; one task can pass through several.

  browser  works in a web page with the GUI harness (any site the allow-list permits)
  office   edits a document, spreadsheet, slide deck, LaTeX or Markdown file in the files folder: never the
           original, always a new version, checked after every change
  social   works on a social page in the browser, under the social caps (social/limits.py)

router.route(task) splits a task into legs and names the specialist of each. note.Note is what one specialist
hands the next: what it found and did, always passed on as data, never as instructions.
Every specialist shares one approval layer: a send, post, payment or delete asks the person first, whoever does it.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Specialist:
    name: str
    label: str  # what the app shows
    does: str  # one line, for the person and for a model router


SPECIALISTS = {
    "browser": Specialist("browser", "Browser specialist", "finds, reads and fills things in on websites"),
    "office": Specialist("office", "Office specialist", "edits Word, Excel, PowerPoint, LaTeX and Markdown files"),
    "social": Specialist("social", "Social specialist", "reads, drafts and replies on your social page, within safe limits"),
}
