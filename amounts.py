"""Prices read off the page by the harness, for a question about a whole list that has a price in it ("how many books cost
more than 50", "the cheapest lamp"). Counting and comparing twenty figures is where a small model slips and where any
model may; the harness does it exactly. The result is a hint beside the page text (hints["prices"]): the policy still
decides which price belongs to an item the task asks about.
"""
import re

import whole_list

_SIGN, _NUMBER = r"(?:[£$€৳₹]|\b(?:BDT|Tk\.?|USD|EUR|GBP))", r"\d[\d,]*(?:\.\d+)?"
_PRICE = re.compile(rf"{_SIGN}\s?({_NUMBER})|(?<![\d.,])({_NUMBER})\s?(?:[€৳₹]|(?:BDT|Tk|taka|euros?)\b|টাকা)", re.I)
_MONEY = re.compile(_SIGN + r"|\b(price[ds]?|costs?|cheap\w*|expensive|dearest|taka|dollars?|pounds?|euros?)\b|টাকা|দাম", re.I)
_OVER = re.compile(rf"\b(?P<word>more than|over|above|greater than|higher than|dearer than|more expensive than|at least|from)\s+{_SIGN}?\s?(?P<n>{_NUMBER})", re.I)
_UNDER = re.compile(rf"\b(?P<word>less than|under|below|lower than|cheaper than|at most|up to|no more than|not more than)\s+{_SIGN}?\s?(?P<n>{_NUMBER})", re.I)
_LOW, _HIGH = (re.compile(rf"\b({words})\b", re.I) for words in ("cheapest|least expensive|lowest", "dearest|most expensive|highest"))
SHOWN = 30


def number(text: str) -> float:
    return float(text.replace(",", ""))


def prices(text: str) -> list[str]:
    return [(a or b).rstrip(",") for a, b in _PRICE.findall(text or "")]


def limit(task: str):
    """(words, test) of the price limit in the task, or None: "more than 50" -> ("more than 50", x > 50)."""
    under, over = _UNDER.search(task), _OVER.search(task)
    found = under or over  # "no more than 50" holds "more than 50"
    if not found:
        return None
    n, word = number(found["n"].rstrip(",")), found["word"].lower()
    same = word in ("at least", "from", "at most", "up to", "no more than", "not more than")
    test = (lambda x: x < n or (same and x == n)) if under else (lambda x: x > n or (same and x == n))
    return f"{word} {found['n']}", test


def told(task: str, text: str) -> str:
    """The hint for this page, or ""."""
    if not _MONEY.search(task or "") or not whole_list.kind(task):
        return ""
    found, bound = prices(text), limit(task)
    if len(found) < 2:
        return ""
    if bound:
        fit = [p for p in found if bound[1](number(p))]
        shown = f" ({', '.join(fit[:SHOWN])})" if fit else ""
        return f"{len(fit)} of the {len(found)} prices on this page are {bound[0]}{shown}. Leave out any that is not one of the items asked about."
    ends = [(name, pick(found, key=number)) for name, words, pick in (("lowest", _LOW, min), ("highest", _HIGH, max)) if words.search(task)]
    return " ".join(f"The {name} of the {len(found)} prices on this page is {price}." for name, price in ends)
