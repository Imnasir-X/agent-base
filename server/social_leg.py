"""The social specialist's guard in the server: advice before a post or reply goes out (social/advice.py).

For a social leg the runner asks commit_of() which commit a risky turn is (the control it presses, the text it would
publish, the page it is on), then review() what the agent thinks of it:
  ok      the usual approval card
  advise  the approval card carries the advice; "Approve" is "do it anyway" and is logged, "Reject" takes the advice
  owner / never   refused at once, with the reason as the status line
A dictated post or reply (the mandate card) is reviewed before the card is shown: advice becomes a warning row on the
card, and an item the rules refuse is taken off the mandate, so it asks (and is refused) at its own step.
A commit is counted in DATA/social_limits.json once it ran, so the caps see posts made through any path. The "person"
of a GUI commit is the page it was made on (a thread, a post): the same text on another page is the same text sent to
someone else. Whether one comment was answered twice is only known where the comment's id is (the social API path).
"""
import threading
from datetime import datetime
from pathlib import Path

from approver import _el
from mandate import _published, typed_texts
from social.advice import Advice, load_rules, log_override, review
from social.limits import Action, Limits
from social.review import weekly

_KINDS = (("schedule", "schedule"), ("publish", "publish"), ("post", "publish"), ("share", "publish"),
          ("reply", "reply_comment"), ("comment", "reply_comment"), ("send", "reply_thread"))
MANDATE_KINDS = {"post": "publish", "share": "publish", "schedule": "schedule", "reply": "reply_comment",
                 "comment": "reply_comment", "send": "reply_thread"}


def _steps(actions) -> list:
    """The turn as plain steps: a skill (composite) is expanded into the steps it would take."""
    from skills import expand
    out = []
    for action in actions:
        if action.type == "composite":
            try:
                out += expand(str(action.params.get("name") or ""), action.params.get("params") or {})
            except (KeyError, ValueError):
                continue
        else:
            out.append(action)
    return out


class SocialGuard:
    def __init__(self, data_dir, clock=None):
        data_dir = Path(data_dir)
        self.limits = Limits(data_dir / "social_limits.json")
        self.rules_path, self.overrides = data_dir / "company_rules.json", data_dir / "social_overrides.jsonl"
        self.clock = clock or (lambda: datetime.now().strftime("%Y-%m-%d %H:%M"))
        self.lock = threading.RLock()
        self.pending: dict | None = None  # the commit one approval card waits on: task, kind, text, page, advice

    def commit_of(self, actions, snapshot, state) -> tuple[str, str, str] | None:
        """(kind, text, page) when the turn presses a post / reply / send control, else None. The text: what this
        turn typed before the press, else the filled fields of the control's form, else what was typed last."""
        steps, page = _steps(actions), str(getattr(snapshot, "url", "") or "")
        earlier = typed_texts(getattr(state, "completed", []) or [])
        for n, step in enumerate(steps):
            params = step.params or {}
            now = [str(s.params.get("text")) for s in steps[:n] if s.type == "type" and (s.params or {}).get("text")]
            if step.type == "type" and params.get("submit"):
                return "reply_comment", str(params.get("text") or ""), page
            button = _el(snapshot, params.get("id")) if step.type == "click_element" else {}
            label = str(button.get("text") or "").strip().lower()
            kind = next((k for word, k in _KINDS if word in label.split()), None) if label else None
            if kind:
                texts = now[-1:] or _published(button, snapshot, earlier)
                return kind, str(texts[-1] if texts else ""), page
        return None

    def review(self, kind: str, text: str, page: str = "") -> Advice:
        return review(kind, text, self.clock(), self.limits, load_rules(self.rules_path), person=page)

    def ask(self, task_id: str, kind: str, text: str, page: str, advice: Advice) -> None:
        with self.lock:
            self.pending = {"task": task_id, "kind": kind, "text": text, "page": page, "advice": advice}

    def drop(self, task_id: str) -> None:
        """The card was answered some other way (a Stop, the leg ended): nothing waits on it any more."""
        with self.lock:
            if self.pending and self.pending["task"] == task_id:
                self.pending = None

    def decided(self, task_id: str, approved: bool, ran: bool) -> None:
        """The person answered the card of this task; ran: the step went out (the page had not changed)."""
        with self.lock:
            item = self.pending if self.pending and self.pending["task"] == task_id else None
            if item:
                self.pending = None
        if not item:
            return
        if item["advice"].level == "advise":
            log_override(self.overrides, item["kind"], item["text"], item["advice"], "anyway" if approved else "took advice",
                         self.clock())
        if approved and ran:
            self.count(item["kind"], item["text"], item["page"])

    def count(self, kind: str, text: str, page: str = "") -> None:
        now = self.clock()
        self.limits.record(Action(kind, text, now, when=now, target=f"gui:{now}", person=page or "gui"))

    def week(self, posts=()) -> dict:
        """The weekly look-back (social/review.py); {} when nothing happened this week."""
        return weekly(self.limits, self.overrides, load_rules(self.rules_path), self.clock(), posts)

    def mandate(self, items: list[dict], shown: bool = True) -> tuple[list[dict], dict]:
        """(the items still mandated, warning rows for the card). Refused items leave the mandate. shown: the card
        will be shown (advice is logged only when the person sees it)."""
        kept, rows = [], {}
        for n, item in enumerate(items, 1):
            kind = MANDATE_KINDS.get(item["kind"])
            advice = self.review(kind, item["content"]) if kind else Advice()
            if advice.level in ("owner", "never"):
                rows[f"{n}. Not covered"] = f"{advice.title} It will ask at its own step."
                continue
            if advice.level == "advise":
                rows[f"{n}. Before you confirm"] = " ".join(advice.reasons + ([advice.suggestion] if advice.suggestion else []))
                if shown:
                    log_override(self.overrides, kind, item["content"], advice, "shown on the mandate card", self.clock())
            kept.append(item)
        return kept, rows
