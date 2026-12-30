"""A question about a whole list ("the cheapest", "how many in total") that runs over several pages.

A small model answers from the page in front of it. Here a done on a page with a next page is that page's share: the
harness keeps the answer as a note (notes.py) and opens the next page itself, one turn per page, until the policy
puts its notes and the last page together. Same pattern as worklist.more_pages, which gathers a batch task's items.
This module is pure (which tasks, what the policy is told, what is recorded); list_pages.py does the browser's part.
The state lives in the log: hints["whole_list"] (planner.context) and the notes.
"""
import re
import unicodedata
from urllib.parse import urlparse

import config
import done_gate
import notes
import worklist

MAX_PAGES = worklist.MAX_PAGES
MORE, LAST, CAPPED = "list_more", "list_last", "list_capped"  # done results: this page's answer, the next page is open
_QUOTED = re.compile(r"(?<!\w)'[^']*'(?!\w)|\"[^\"]*\"")
_ONE_PAGE = re.compile(r"\b(this|current|first|second|last)\s+page\b", re.I)
_MOST = re.compile(r"\b(cheapest|dearest|(most|least) expensive|lowest|highest|largest|biggest|smallest|longest|shortest|"
                   r"oldest|fewest|the most(?! recent)|the least)\b|\u09b8\u09ac\u099a\u09c7\u09af\u09bc\u09c7", re.I)
# "number of" only as "the number of": "the phone number of Karim" asks for no count.
_COUNT = re.compile(r"\bhow many\b|(^\s*|\b(the|total)\s+)number of\b|\bcount the\b|"
                    r"\u0995\u09a4\u0997\u09c1\u09b2\u09cb|\u0995\u09af\u09bc(\u099f\u09bf|\u099f\u09be|\u099c\u09a8)|\u0995\u09a4\s?(\u099c\u09a8|\u099f\u09bf|\u099f\u09be)|\u09ae\u09cb\u099f \u0995\u09a4", re.I)
_TOTAL = re.compile(r"\b(in total|altogether|across all|(all|every|each) (the )?pages?)\b", re.I)
_OPEN = re.compile(r"^\s*(?:please\s+)?(?:open|go to|click|choose|select|pick)\b", re.I)
_EVERY = re.compile(r"\b(list|name|find|which)\b.*\b(all|every)\b", re.I)
START = ("{task} (When the page links to a list of just what is asked, such as a tag, category or status filter, open that "
         "first. If the list this asks about has a next page: do not press Next. Return done with the answer for this page "
         "only; the next page then opens by itself.)")
TEXT = {
    MORE: "{task} (The next page of the list is open. Your answers for earlier pages are in the notes. Return done with "
          "the answer for this page only.)",
    LAST: "{task} (This is the last page. Put your notes and this page together: add up counts, compare values. Return done with the final answer for the whole list.)",
    CAPPED: "{task} (The list goes on, but {n} pages is the limit. Put your notes and this page together, return done, "
            "and say it covers only the first {n} pages.)",
}
FIRST = "page_first: before you leave this page, return done with the answer for this page only; the next page opens by itself."
LONG = ("long_list: this list has about {pages} pages, too many to read. Search, filter or sort it so the answer is on one "
        "page. If that is not possible, answer from this page and say that it covers only this page.")


def kind(task: str) -> str | None:
    """"most", "count", "count_all" (a total over all pages is asked), "every", or None: not about a whole list."""
    bare = unicodedata.normalize("NFC", _QUOTED.sub(" ", task or ""))  # Bangla letters come in two spellings
    if _OPEN.search(bare):
        return None  # "open the cheapest laptop" asks for a page, not for an answer
    if _ONE_PAGE.search(bare) or worklist.is_batch(task) or done_gate._DOING.search(bare) or done_gate._ALWAYS_RISKY.search(bare):
        return None
    if _MOST.search(bare):
        return "most"
    if _COUNT.search(bare):
        return "count_all" if _TOTAL.search(bare) else "count"
    return "every" if _EVERY.search(bare) else None


def wanted(task: str) -> str | None:
    return kind(task) if config.MODEL in worklist.POLICIES else None


def flag(state) -> str | None:
    return None if state.plan else (state.hints or {}).get("whole_list")


def listed_pages(state) -> list[dict]:
    return [note for note in state.notes if note.get("list")]


def subgoal(state) -> str | None:
    if not flag(state):
        return None
    listed = listed_pages(state)
    if not listed:
        return START.format(task=state.task)
    told = TEXT[listed[-1]["list"]].format(task=state.task, n=len(listed) + 1)
    so_far = _counted(state, listed) if listed[-1]["list"] != MORE else None
    return told if so_far is None else (f"{told} The earlier pages add up to {so_far}. Count only what is on this page and add it: "
                                        f"the answer is {so_far} + this page's count.")


def _counted(state, listed: list[dict]) -> int | None:
    """The sum of the counts given for the earlier pages, or None when one is not a plain number: small models often
    repeat the first page's count instead of adding."""
    counts = [re.findall(r"\d+(?:[.,]\d+)*", note["note"]) for note in listed]
    if not flag(state).startswith("count") or any(len(found) != 1 or not found[0].isdigit() for found in counts):
        return None
    return sum(int(found[0]) for found in counts)


def turned(results) -> bool:
    return any(result.success and result.reason in (MORE, LAST, CAPPED) for result in results)


def same_list(one: str, other: str) -> bool:
    """Two pages of one list: the same path but for a page number (/tag/humor/ and /tag/humor/page/2/)."""
    stem = lambda url: re.sub(r"/(page|p)?[-_]?\d+(\.\w+)?/?$|/index(\.\w+)?$|/$", "", re.sub(r"/page/(?=\d)", "/", urlparse(url).path))  # noqa: E731
    return stem(one) == stem(other)


def record(state, actions: list[dict], results) -> list:
    """The notes after a turn (pure): a done that turned the page leaves its answer, scrubbed, for the end."""
    out = state.notes
    for action, result in zip(actions, results):
        if action.get("type") == "done" and turned([result]):
            answer, here = notes.clean((action.get("params") or {}).get("answer"), 1000), (state.visited or [""])[-1]
            if state.completed and state.completed[-1].get("type") != "done":  # the policy went somewhere itself:
                out = [note for note in out if not note.get("list") or same_list(note["page"], here)]  # another list?
            out = notes.add(out, {"page": notes.clean(here), "note": answer, "list": result.reason})
    return out


# What a pager's controls say; a bare number is a page number.
_NEXT_WORDS = re.compile(r"^\s*(next( page)?|older( posts| entries)?|[\u203a\u00bb\u2192]|next\s*[\u203a\u00bb\u2192]|\d{1,3})\s*$", re.I)


def page_first(action, state, elements) -> str:
    """Why a click on Next or a page number may not run yet: what this page says would be lost. Once per page."""
    listed = listed_pages(state)
    if not flag(state) or (listed and listed[-1]["list"] in (LAST, CAPPED)):
        return ""
    kind_, params = action.type, action.params or {}
    if kind_ == "composite" and set(params.get("params") or {}) == {"id"}:
        kind_, params = "click_element", params["params"]
    if kind_ != "click_element":
        return ""
    target = next((el for el in elements or [] if str(el.get("id")) == str(params.get("id"))), None)
    if not target or not _NEXT_WORDS.match(str(target.get("text") or "")):
        return ""
    url = (state.visited or [""])[-1]
    if str(target.get("text") or "").strip().isdigit() and (target.get("tag") != "a" or (target.get("path") and not same_list(target["path"], url))):
        return ""  # a day in a calendar, not a page number
    for rec in state.failures:
        reason = str(rec.get("reason", ""))
        if reason.startswith("long_list") or (reason.startswith("page_first") and rec.get("at") == url):
            return ""
    return FIRST
