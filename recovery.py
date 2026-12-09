"""Recovery policy: notice a dead end after a click and back out of it.

Off unless HARNESS_RECOVERY=1 (the feedback loop turns it on when the failure
analysis finds dead-end clicks). A dead end is a click that navigated to a new
page whose visible text contains none of the task's target words. The loop then
goes back, and the click is recorded as a failure with reason "dead_end", so the
policy sees it in last_failure and picks another element. Approval-flagged
targets are never clicked by recovery, and nothing is retried: it only undoes a
navigation the agent caused, then hands the turn back to the policy.
"""
import os
import re
from urllib.parse import urlparse

_WORD = re.compile(r"[a-z0-9@.]+|[\u0980-\u09ff]+")
_STOP = {"click", "the", "into", "and", "then", "press", "type", "select", "a", "submit",
         "enter", "second", "first", "solve", "answer", "characters", "shown", "image", "in"}


def enabled() -> bool:
    return os.environ.get("HARNESS_RECOVERY", "0") == "1"


def target_words(task: str) -> list[str]:
    return [tok for tok in _WORD.findall((task or "").lower()) if tok not in _STOP and len(tok) > 1]


def _page_key(url: str) -> tuple:
    parsed = urlparse(url or "")
    return (parsed.hostname, parsed.path)


def dead_end(before_url: str, after_url: str, page_text: str, task: str) -> bool:
    """Pure check, so it can be unit tested without a browser."""
    if _page_key(before_url) == _page_key(after_url):
        return False
    words = target_words(task)
    if not words:
        return False
    hay = (page_text or "").lower()
    return not any(word in hay for word in words)


def check_and_backtrack(page, before_url: str, task: str) -> bool:
    """True when the last click was a dead end and the page was taken back."""
    try:
        text = page.inner_text("body", timeout=2000)
    except Exception:
        text = ""
    if not dead_end(before_url, page.url, text, task):
        return False
    try:
        page.go_back(wait_until="domcontentloaded", timeout=5000)
    except Exception:
        page.goto(before_url, wait_until="domcontentloaded", timeout=5000)
    return True
