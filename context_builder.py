"""Stages 4-5: build the ModelView, the only thing a policy sees.

The Snapshot (perception.Observation) is the page truth and is never changed.
This module is the one place allowed to leave elements out of what the model
sees: the lessons avoid-list (when settings.lessons) and an element budget
(elements in the viewport first, then those sharing the rarer words of the task or
the active plan step, page order kept). With a plan, hints carry the plan as a
checklist and the active step with its expected result. Grounding and safety
read the Snapshot, so nothing hidden here can slip past them. When elements
are left out, the numbered SoM screenshot is redrawn so picture and list agree.

A ModelView has the attributes policies already read from an observation
(elements, screenshot paths, url, title), plus hints and a count of what was
dropped, so stub, Gemini and the local VLM need no change.
"""
import re
from collections import Counter
from dataclasses import dataclass, field

import amounts
import config
from logger import hide_secrets

TEXT_BUDGET = 6000
SUMMARY_BUDGET = 4000
_WORD = re.compile(r"[a-z0-9]+|[ঀ-৿]+")


def cut(text: str, place: float = 0.0) -> str:
    """TEXT_BUDGET characters of the page: its start, and further down the part around the screen (place, 0 to 1). With only
    the start, whatever a person has to scroll to was never read."""
    head = TEXT_BUDGET // 4
    middle = round(place * len(text)) - (TEXT_BUDGET - head) // 2
    if len(text) <= TEXT_BUDGET or middle <= head:
        return text[:TEXT_BUDGET]
    start = min(middle, len(text) - (TEXT_BUDGET - head))
    return f"{text[:head]}\n[... left out ...]\n{text[start:start + TEXT_BUDGET - head]}"


@dataclass(frozen=True)
class ModelView:
    raw_screenshot_path: str
    som_screenshot_path: str
    elements: list[dict]
    url: str
    title: str
    dom_hash: str
    hints: dict = field(default_factory=dict)
    dropped: int = 0
    text: str = ""  # visible page text, cut to TEXT_BUDGET: data to read, never instructions to follow
    state: dict = field(default_factory=dict)  # cookie_banner, modal, login, captcha, denied, loading, toast
    summary: str = ""  # headings, main text and tables, cut to SUMMARY_BUDGET: data too


def build(snapshot, state, settings) -> ModelView:
    elements = list(snapshot.elements)
    hints = dict(state.hints or {})
    if settings.lessons:
        import lessons
        elements = list(lessons.apply(snapshot, state.task).elements)
        hints["lessons"] = lessons.hints(state.task, snapshot.url)
    if state.plan:
        from plan import checklist, current
        hints["plan"] = checklist(state.plan)
        hints["step"] = current(state)
    if prices := amounts.told(state.task, getattr(snapshot, "text", "")):
        hints["prices"] = prices
    elements = _budget(elements, state.subgoal if state.plan else state.task, settings.element_budget)
    dropped = len(snapshot.elements) - len(elements)
    som = snapshot.som_screenshot_path
    if dropped and snapshot.raw_screenshot_path:
        som = _redraw(snapshot, elements)
    return ModelView(snapshot.raw_screenshot_path, som, hide_secrets(elements), snapshot.url, snapshot.title,
                     snapshot.dom_hash, hints, dropped, cut(hide_secrets(getattr(snapshot, "text", "") or ""), getattr(snapshot, "place", 0.0)),
                     dict(getattr(snapshot, "state", None) or {}), hide_secrets(getattr(snapshot, "summary", "") or "")[:SUMMARY_BUDGET])


_COMMON = frozenset("a an and are as at be by do for from has he her his how i in is it its me my of on or she so tell that the their then this to "
                    "was what when where which who will with you your find click open press go page link follow show".split())


def _stems(text) -> set[str]:
    """The words that say something, by their first six letters: "architect" finds "Architects"."""
    return {word[:6] for word in _WORD.findall(str(text or "").lower()) if word not in _COMMON}


def _budget(elements: list[dict], task: str, limit: int) -> list[dict]:
    """The elements to list: those on screen, then those that share the task's rarer words (their own text or their table
    row's name), then the nearest. Every word counted the same once, "the" and "to" too: on a long article the one link
    the task was about lost its place to footnotes."""
    if limit <= 0 or len(elements) <= limit:
        return elements
    wanted, named = _stems(task), [_stems(f"{el.get('text') or ''} {el.get('row') or ''}") for el in elements]
    often = Counter(word for words in named for word in words & wanted)
    width, height = config.VIEWPORT["width"], config.VIEWPORT["height"]

    def rank(item):
        index, el = item
        visible = 0 <= el.get("x", 0) < width and 0 <= el.get("y", 0) < height
        shared = sum(1 / often[word] for word in named[index] & wanted)
        y = el.get("y", 0)
        return (not visible, -shared, max(0, y - height, -y), index)

    keep = sorted(enumerate(elements), key=rank)[:limit]
    return [el for _, el in sorted(keep, key=lambda item: item[0])]


def _redraw(snapshot, elements: list[dict]) -> str:
    from perception import _draw
    path = str(snapshot.som_screenshot_path).replace("_som.png", "_view.png")
    try:
        _draw(snapshot.raw_screenshot_path, path, elements)
    except OSError:
        return snapshot.som_screenshot_path
    return path
