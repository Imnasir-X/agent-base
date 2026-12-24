"""One action, one hand: the GUI agent by default, the API only where the owner switched it on (api_actions).

APPROVAL: Hands.run is called only after the owner accepted the card that shows exactly this text and time. For
the API hand the card is the approval. For the GUI hand the runner still asks for every risky step, except the one
commit button that social/approval.py (GuiBinding) binds to the approved text. Caps are checked before either.
"""
import re
from pathlib import Path
from urllib.parse import urlparse

import config
from social.connectors import WRITES, ConnectorError
from social.limits import Action, Limits


def job_for(action: Action) -> dict:
    """The plain-language task for the GUI agent on the practice site, and what its commit must look like.

    Names and page text are left out on purpose: a customer's name must not become part of a task.
    """
    text = f"write exactly this text: «{action.text}»"
    if action.kind in ("publish", "schedule"):
        path, form, button = "/social/compose", "/social/compose", "Publish now"
        task = f"Open the composer. In the 'Post text' field {text}. Then press Publish now."
        if action.kind == "schedule":
            button = "Schedule"
            task = (f"Open the composer. In the 'Post text' field {text}, set the 'Schedule date and time' field to "
                    f"{action.when} and press Schedule.")
    elif action.kind == "reply_comment":
        cid, pid = int(action.target), int(action.post_id)
        path, form, button = f"/social/posts/{pid}", f"/social/comments/{cid}/reply", "Send reply to"
        task = f"On this page, in the reply box for comment {cid}, {text}. Then press the Send reply button under it."
    else:
        tid = int(action.target)
        path, form, button = f"/social/inbox/{tid}", f"/social/inbox/{tid}/reply", "Send message"
        task = f"On this conversation page, in the reply box {text}. Then press Send message."
    return {"kind": action.kind, "text": action.text, "when": action.when, "target": str(action.target),
            "post_id": str(action.post_id), "path": path, "form_action": form, "button": button, "task": task}


class Hands:
    def __init__(self, account: str, connector=None, submit_gui=None, api_actions=(), limits: Limits | None = None,
                 site: str = "", binding=None):
        unknown = set(api_actions) - set(WRITES)
        if unknown:
            raise ValueError(f"unknown api_actions: {sorted(unknown)}")
        safe = re.sub(r"[^\w.-]", "_", account)
        self.account, self.connector, self.submit_gui = account, connector, submit_gui
        self.api_actions, self.binding = frozenset(api_actions), binding
        self.limits = limits or Limits(Path(config.LOG_DIR) / "social" / f"limits_{safe}.json")
        parsed = urlparse(site)
        self.site = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else site.rstrip("/")

    def hand_for(self, kind: str) -> str:
        return "api" if kind in self.api_actions and kind in getattr(self.connector, "supports", ()) else "gui"

    def _starter(self, action: Action) -> str:
        """Who started the thread, read again from the platform when it can be; unknown refuses."""
        if action.kind != "reply_thread" or not self.connector:
            return action.starter
        thread = next((t for t in self.connector.threads() if str(t["id"]) == str(action.target)), None)
        if not thread or not thread.get("complete") or not thread["messages"]:
            return ""
        return "page" if thread["messages"][0]["from_page"] else "customer"

    def run(self, action: Action) -> dict:
        hand = self.hand_for(action.kind)
        refused = {"ok": False, "hand": "none", "kind": action.kind}
        try:
            action.starter = self._starter(action)
            others = [p["publish_at"] or p["published_at"] for p in self.connector.posts()] if (
                self.connector and action.kind in ("publish", "schedule")) else []
        except ConnectorError as error:
            return {**refused, "reason": str(error)}
        ok, reason = self.limits.check(action, others)
        if not ok:
            return {**refused, "reason": reason}
        if hand == "gui" and not self.submit_gui:
            return {**refused, "reason": "no browser runner is attached"}
        ticket = self.limits.record(action)
        done = {"ok": True, "hand": hand, "kind": action.kind, "reason": "", "ticket": ticket}
        if hand == "gui":
            job = {**job_for(action), "ticket": ticket}
            if self.binding:
                self.binding.expect(job)  # before the runner can start it
            return {**done, "task_id": self.submit_gui(job["task"], self.site + job["path"]), "task": job["task"]}
        try:
            if action.kind in ("publish", "schedule"):
                self.connector.create_post(action.text, action.when if action.kind == "schedule" else None)
            elif action.kind == "reply_comment":
                self.connector.reply_comment(action.target, action.text)
            else:
                self.connector.reply_thread(action.target, action.text)
        except ConnectorError as error:
            # the request may have arrived, so the attempt stays counted
            return {**done, "ok": False, "reason": str(error)}
        return done
