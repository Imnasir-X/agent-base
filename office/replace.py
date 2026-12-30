"""Changing words in the paragraphs of a Word file or a deck, wherever the runs are cut."""
import re

from office.rules_words import whole


def _pieces(paragraph) -> list:
    """[(xml node, its text)]: the words of the runs, those in links too. Only text nodes are ever written: giving a run
    new text would drop the picture or the line break that stands in it."""
    marks, out = {"tab": "\t", "br": "\n", "cr": "\n"}, []

    def walk(parent):
        for node in parent:
            kind = node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""
            if kind in ("r", "hyperlink", "ins"):
                walk(node)
            elif kind == "t":
                out.append((node, node.text or ""))
            elif kind in marks:
                out.append((None, marks[kind]))
    walk(paragraph._p)
    return out


def words_of(paragraph) -> str:
    return "".join(text for _, text in _pieces(paragraph))


def replace_in(paragraph, old: re.Pattern, new: str) -> int:
    """Replace in a paragraph, across runs, keeping the formatting of the run where each match starts."""
    count, start = 0, 0
    while found := old.search(words_of(paragraph), start):
        at, end, position, put = found.start(), found.end(), 0, new
        for node, value in _pieces(paragraph):
            low, high = position, position + len(value)
            position = high
            if node is None or high <= at or low >= end:
                continue
            node.text = value[:max(0, at - low)] + put + (value[end - low:] if high > end else "")
            put = ""
            if node.text != node.text.strip():
                node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        count, start = count + 1, at + len(new)
    return count


def replaced(paragraphs, old: str, new: str) -> dict:
    if not old:
        raise ValueError("nothing to replace")
    pattern = whole(old)
    if not old.isdigit() and not any(pattern.search(words_of(p)) for p in paragraphs):
        pattern = re.compile(re.escape(old))  # a part of a word, when that is all there is
    return {"changed": "text replaced", "count": sum(replace_in(p, pattern, new) for p in paragraphs)}
