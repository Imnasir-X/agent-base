"""The real runner: one worker thread owns Playwright and runs tasks one at a time through the harness.

No input(): the harness already pauses instead of blocking. A risky turn makes
the approver return None, the Safety Policy answers "ask", and the episode
waits (WAITING_FOR_HUMAN) with an approval_requested event; an ask_user turn
waits the same way. The runner turns those into approval / question messages,
blocks on the task's inbox until the app answers, then resumes through
human.resolve_approval (runs the step only if the page is unchanged) or
human.answer, and calls runtime.run again. Stop sets episode.stop_requested
(the loop stops before its next turn) or, while waiting, stops at once.

Harness events become contract messages in Translator: each turn's intent gives
a screenshot (secret fields already blacked out) and a status line; safety
refusals, approvals, questions and the final status follow.
"""
import base64
import contextlib
import io
import os
import queue
import re
import threading
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

from PIL import Image

import areas
import attachments
import browser_tabs
import downloads
import episode as episodes
import guard
import mandate
import human
import runtime
import scope
import signin
import skills
import worklist
from actions import locate
from approver import is_risky
from episode import COMPLETED, RUNNING, STOPPED, WAITING
from events import EventLog
from logger import scrub
from server import contract, login_card
from server.card_js import FIELD_NAME_JS, FIELDS_JS, GOES_TO_JS, LABEL_JS
from server.legs import OfficeLeg, handoff
from server.social_leg import MANDATE_KINDS, SocialGuard
from specialists.note import Note
from specialists.router import Leg, route
from settings import Settings
from state import TaskState

def steps(actions: list[dict]) -> list[dict]:
    """The held actions with every skill opened up, so the card names what the skill presses and types."""
    out = []
    for action in actions:
        params = action.get("params") or {}
        try:
            opened = skills.expand(str(params.get("name")), params.get("params") or {}) if action.get("type") == "composite" else []
        except (KeyError, ValueError):
            opened = []
        out += [{"type": a.type, "params": dict(a.params)} for a in opened] or [action]
    return out


def start_address(text: str) -> tuple[str, str]:
    """(address to open, "") or ("", why not). "jobs.example.com" is read as meant; only web pages are opened."""
    text = text.strip()
    if text in ("", "about:blank"):
        return "about:blank", ""
    if not re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", text, re.I):
        text = ("http://" if re.match(r"(?:localhost|127\.0\.0\.1)\b", text, re.I) else "https://") + text
    with contextlib.suppress(ValueError):
        parts = urlparse(text)
        if parts.scheme.lower() in ("http", "https") and parts.hostname and " " not in parts.netloc and (parts.port or 1):
            return text, ""
    return "", f"I can't open {text[:80]!r}. Give a web address, such as https://www.example.com."


def _goto(page, start: str) -> str:
    """Open the first page; why it could not, in plain words, or ""."""
    try:
        if start != "about:blank":
            page.goto(start)
    except Exception as exc:
        text = str(exc)
        if "Download is starting" in text or ("Timeout" in text and page.url not in ("", "about:blank")):
            return ""  # a file, or a page that is there and still loads its pictures
        return next((why for part, why in (("NAME_NOT_RESOLVED", "there is no site with that name."), ("CONNECTION_REFUSED", "nothing answers there."),
                                           ("INTERNET_DISCONNECTED", "this computer is offline."), ("CERT", "its security certificate is not valid."),
                                           ("Timeout", "it took too long to answer.")) if part in text), "it did not answer.")
    return ""


def jpeg(path_or_bytes, width: int = 720, quality: int = 60) -> str:
    """Base64 JPEG of a screenshot, scaled to width: small enough to stream to a phone."""
    image = Image.open(io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else path_or_bytes).convert("RGB")
    if image.width > width:
        image = image.resize((width, round(image.height * width / image.width)))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return base64.b64encode(out.getvalue()).decode()


class Translator:
    """Harness events in, contract messages out, for one task."""

    def __init__(self, hub, task_id: str, page, pending: dict, judge=None, final: bool = True):
        self.hub, self.task_id, self.page, self.pending = hub, task_id, page, pending
        self.answer, self.question, self.judge, self.items = None, "", judge, []  # judge(answer) -> (passed, failures) or None
        self.final, self.result = final, None  # a leg before the last one hands its result on instead of sending done
        self.advice, self.refusal = None, ""  # social legs: advice for the next approval card, or why a step was refused
        self.on_mandated = None  # social legs: count the dictated commits that went out
        self.approved = False  # the next intent is the held step now running: its status line was already sent
        self.read_only = hub.get(task_id).read_only
        self.files = list  # the task's files now, for the size on an upload card
        self.login = ""  # the host of a login wall the vault has nothing for: the next question is a login card

    def send(self, kind: str, /, **data) -> None:  # "kind" is also a field of a file
        self.hub.publish(contract.message(kind, self.task_id, **data))

    def labelled(self, actions: list[dict]) -> list[dict]:
        """Actions with the visible label of the element each one targets, for the app's wording. Always the page's
        words: a label or a button text the model sent along could say something else than what is pressed."""
        out = []
        for action in actions:
            params = {k: v for k, v in (action.get("params") or {}).items() if k != "label"}
            if params.get("id") is not None:
                if action.get("type") == "click_element":
                    params.pop("text", None)
                try:
                    params["label"] = locate(self.page, params["id"]).evaluate(LABEL_JS, timeout=1000)
                except Exception:
                    pass
            out.append({**action, "params": params})
        return out

    def typed(self, actions: list[dict]) -> dict:
        """What a held step will type before it commits: the card must show that, not what the fields hold now."""
        out = {}
        for action in actions:
            params = action.get("params") or {}
            if action.get("type") in ("type", "select") and params.get("id") is not None:
                name, secret = "Text", False
                with contextlib.suppress(Exception):
                    name, secret = locate(self.page, params["id"]).evaluate(FIELD_NAME_JS, timeout=1000)
                out[name] = "••••••" if secret else str(params.get("text") or params.get("option") or "")[:2000]
        return out

    def __call__(self, event) -> None:
        handler = getattr(self, "_" + event.kind, None)
        if handler:
            handler(event.data, event.seq)

    def _intent(self, data, seq) -> None:
        raw = (data.get("observation") or {}).get("raw")
        if raw and os.path.exists(raw) and (data.get("observation") or {}).get("url") != "about:blank":  # a white picture
            self.send("screenshot", image=jpeg(raw))
        for action in data.get("actions") or []:
            if action["type"] == "done" and (action.get("params") or {}).get("answer"):
                self.answer = worklist.summary(self.items, action["params"]["answer"])
            if action["type"] == "worklist" and worklist.items_of(action.get("params") or {}):
                self.items = list(dict.fromkeys([*self.items, *worklist.items_of(action["params"])]))  # page by page
            if action["type"] == "ask_user":
                self.question = str((action.get("params") or {}).get("question") or "")
        if data.get("actions") and not self.approved:
            first = self.labelled(data["actions"][:1])[0]
            line = contract.describe(first) if len(data["actions"]) == 1 else f"Filling {len(data['actions'])} fields"
            if scrub(line) != line:  # it would show something you told the agent (a code, an address): not kept in the history
                line = "Typing your answer" if first.get("type") == "type" else scrub(line)
            self.send("status", text=line)
        self.approved = False

    def _handoff(self, data, seq) -> None:
        """The harness asks: show the page, and keep its question for the waiting status that follows.
        Nothing to save after a login: the runner's browser is session.open_context's persistent profile."""
        raw = data.get("raw")
        if raw and os.path.exists(raw):
            self.send("screenshot", image=jpeg(raw))
        self.question = data["question"]
        self.login = data.get("host", "") if data.get("blocker") == "login" else ""

    def _safety(self, data, seq) -> None:
        reason = data.get("reason") or ""
        if reason == "mandated":
            self.send("status", text="Doing what you dictated (you approved it at the start)")
            if self.on_mandated:
                self.on_mandated(data.get("items") or [])
        if reason == "not_approved" and self.refusal:
            self.send("status", text=self.refusal)
            self.refusal = ""
            return
        if data.get("decision") != "deny":
            return
        if reason.startswith("out_of_scope:"):
            self.send("status", text=f"Refused to {reason.split(':', 1)[1]}: your task did not ask for it")
        elif reason.startswith("domain:"):
            self.send("status", text=f"Refused to open {reason.split(':', 1)[1]}: not an allowed site")
        elif reason == "not_approved":
            self.send("status", text="Refused a risky step: a watch only reads" if self.read_only else "Skipped the step you rejected")

    def _downloaded(self, data, seq) -> None:
        self.send("file", **data["file"], made=True, downloaded=True)

    def _download_refused(self, data, seq) -> None:
        self.send("status", text=f"Did not keep {data['name']}: {data['why']}")

    def _goes_to(self, eid, url: str) -> str:
        """The site this control sends to: its form's, else its frame's."""
        host = (urlparse(url).hostname or "").lower()
        if eid is not None:
            with contextlib.suppress(Exception):
                host = locate(self.page, eid).evaluate(GOES_TO_JS, timeout=1000) or host
        return host

    def _upload_card(self, action: dict, seq, url: str) -> None:
        """Which file, how big, and where it goes: choosing it may already send it."""
        host, rows = self._goes_to(action["params"]["id"], url), {}
        for n, name in enumerate(action["params"]["files"], 1):
            size = 0
            with contextlib.suppress(OSError):
                size = os.path.getsize(next(f["path"] for f in self.files() if f["name"] == name))
            rows["File" if n == 1 else f"File {n}"] = f"{name} ({max(1, round(size / 1024))} KB)"
        self.pending.update(kind="approval", id=f"a{seq}")
        self.advice = None
        self.send("approval", id=f"a{seq}", action="Upload " + ", ".join(action["params"]["files"]),
                  fields={**rows, "Goes to": host}, url=url)

    def _approval_requested(self, data, seq) -> None:
        actions = steps(data.get("actions") or [])
        if actions and actions[0].get("type") == "upload":
            return self._upload_card(actions[0], seq, data.get("url", ""))
        target = next(((a.get("params") or {}).get("id") for a in actions if (a.get("params") or {}).get("id")), None)
        fields = {}
        if target is not None:
            try:
                fields = locate(self.page, target).evaluate(FIELDS_JS, timeout=1000)
            except Exception:
                fields = {}
        fields.update(self.typed(actions))
        host = self._goes_to(target, data.get("url", ""))
        if host != (urlparse(data.get("url", "")).hostname or "").lower():
            fields["Goes to"] = host  # a form or a frame of another site: the page's own address would mislead
        if data.get("asks"):
            fields["The page will ask"] = data["asks"]
        self.pending.update(kind="approval", id=f"a{seq}")
        label = contract.approval_label(self.labelled(actions))
        extra = {"advice": self.advice} if self.advice else {}
        extra.update({"weight": scope.weight(label)} if scope.weight(label) else {})  # money or delete: slide, not tap
        self.advice = None
        self.send("approval", id=f"a{seq}", action=label, fields=fields, url=data.get("url", ""), **extra)

    def _status(self, data, seq) -> None:
        status, reason = data.get("status"), data.get("reason")
        if status == WAITING and reason == "waiting_user" and not self.read_only:  # a watch never asks the app
            self.pending.update(kind="question", id=f"q{seq}", login=self.login)
            card = {}
            if self.login:  # the app shows username and password fields; their names, never values, go with it
                user, password = login_card.names(self.login)
                card = {"login": {"host": self.login, "user": user, "password": password}}
            self.send("question", id=f"q{seq}", text=self.question or "I need more information to continue.", **card)
            self.login = ""
        elif status == RUNNING:
            self.pending.clear()
            self.approved = reason == "approved"
            if reason == "rejected":
                self.send("status", text="Skipped the step you rejected")
            elif reason == "page_changed":
                self.send("status", text="The page changed before your answer, so that step did not run. Looking again.")
        elif status == COMPLETED:
            self.pending.clear()
            try:
                self.send("screenshot", image=jpeg(self.page.screenshot(type="png")))
            except Exception:
                pass
            verdict = self.judge(self.answer) if self.judge and self.final else None
            if not self.final:
                self.result = {"answer": self.answer or "", "checked": data.get("goal") in ("verified", "plan_verified")}
                self.send("status", text="Found: " + (self.answer or "done")[:120])
            elif verdict is None:
                self.send("done", result=self.answer or "Done.", verified=data.get("goal") in ("verified", "plan_verified"))
            else:  # a sandbox preset: its own checks decide
                self.send("done", result=self.answer or "Done.", verified=verdict[0], checks=verdict[1])
        elif status == STOPPED:
            self.pending.clear()
            self.hub.publish(contract.stopped(self.task_id, reason))


class RealRunner:
    def __init__(self, hub, data_dir, policy=None, headless: bool = True, context_factory=None, sandbox=None, sites=(),
                 files_dir=None):
        self.hub, self.data_dir, self.headless = hub, data_dir, headless
        # the office specialist's files: only names inside this folder are opened, and originals are never written
        self.files_dir = Path(files_dir or os.environ.get("HARNESS_FILES_DIR") or Path(data_dir) / "files").resolve()
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self.social = SocialGuard(data_dir)  # advice and caps before a social leg posts or replies
        self.policy, self.context_factory, self.sandbox = policy, context_factory, sandbox
        # local sites (the sandbox, the proactive feed's world): prepare(page, record), judge(record, answer, events),
        # and optionally preapproved(record, actions, snapshot) for a step the person already approved elsewhere
        self.sites = [site for site in (sandbox, *sites) if site]
        self.queue: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        self.active: dict = {}  # task_id, episode, pending, inbox of the running task
        self.cancelled: set[str] = set()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    # called from the web server ------------------------------------------
    def submit(self, record) -> None:
        self.hub.publish(contract.message("status", record.id, text="Queued"))
        self.queue.put(record)

    def command(self, msg: dict) -> str | None:
        """approve / reject / answer / stop. Returns a problem to report, or None."""
        task_id = msg["task_id"]
        with self.lock:
            active, record = dict(self.active), self.hub.get(task_id)
            waiting = task_id != active.get("task_id") and msg["type"] == "stop" and record and record.status == "queued"
            if waiting:  # noted under the lock: the worker cannot pick the task up in between
                self.cancelled.add(task_id)
        if waiting:
            self.hub.publish(contract.stopped(task_id, "user_stop"))
            return None
        if task_id != active.get("task_id"):
            return "That task is not running."
        if msg["type"] == "stop":
            active["episode"].stop_requested = True
            active["inbox"].put(msg)
            return None
        pending = active["pending"]
        wanted = {"approve": "approval", "reject": "approval", "answer": "question", "login": "question"}[msg["type"]]
        given = msg.get("approval_id") or msg.get("question_id")
        if pending.get("kind") != wanted or pending.get("id") != given:
            return f"Nothing is waiting for that {wanted} now."
        if msg["type"] == "login":  # into the vault; only a "saved" answer goes on, the values stop here
            host = pending.get("login")
            if not host:
                return "That question is not a login."
            try:
                login_card.save(host, msg["username"], msg["password"])
            except ValueError as exc:
                return str(exc)
            self.hub.publish(contract.message("status", task_id, text=f"Saved your login for {host} in the vault. Signing in."))
            msg = {"type": "answer", "task_id": task_id, "question_id": given, "text": f"Saved a login for {host}"}
        with self.lock:  # one answer per card: a second tap would wait in the inbox and approve the next card
            if pending.get("id") != given:
                return f"Nothing is waiting for that {wanted} now."
            pending.clear()
        active["inbox"].put(msg)
        return None

    def social_review(self) -> dict:
        """The social specialist's week; the practice Social app's posts give it measured reach when it runs."""
        try:
            posts = self.sandbox.server.state()["tables"].get("social", {}).get("posts", []) if self.sandbox else []
        except Exception:  # noqa: BLE001  (no reach is said rather than a wrong one)
            posts = []
        return self.social.week(posts)

    def close(self) -> None:
        self.queue.put(None)

    # worker thread ---------------------------------------------------------
    def _loop(self) -> None:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            context = None
            while True:
                record = self.queue.get()
                if record is None:
                    break
                stand_in = SimpleNamespace(stop_requested=False)
                with self.lock:  # a stand-in episode: Stop works while the browser opens, a card waits and between legs
                    if record.id in self.cancelled:
                        continue
                    self.active = {"task_id": record.id, "episode": stand_in, "pending": {}, "inbox": queue.Queue()}
                try:
                    if context is None:
                        context = self._context(playwright)
                    self._run(context, record)
                except Exception as exc:  # keep serving the next task
                    self.hub.publish(contract.message("error", record.id, text=f"Crashed: {str(exc)[:200]}",
                                                      reason="crashed", retryable=True))
                finally:
                    with self.lock:
                        self.active = {}
            if context is not None:
                context.close()

    def _context(self, playwright):
        if self.context_factory:
            return self.context_factory(playwright)
        from session import open_context
        return open_context(playwright, self.headless)

    def _policy(self):
        if self.policy is None:
            from main import load_decide
            self.policy = load_decide()
        return self.policy

    def _mandate(self, record, pending, inbox, draft: bool = False) -> list | None:
        """What the person dictated (post 'X', reply 'Y' to Z), confirmed once on one approval card.

        Approve: those commits run without new cards, bound to the exact text (mandate.py). Reject: every
        commit asks as usual. Stop: None. HARNESS_TRUST_DICTATION=1 skips the card. A watch is never mandated,
        and neither is a task in a Draft-only area (draft): nothing is sent there, dictated or not."""
        items = [] if record.read_only or draft else mandate.parse(record.task)
        social = any(leg.specialist == "social" for leg in route(record.task)) if items else False
        trusted = os.environ.get("HARNESS_TRUST_DICTATION") == "1"
        items, warnings = self.social.mandate(items, not trusted) if social else (items, {})  # advice first, on the card
        if not items or trusted:
            return items
        rows = {f"{n}. {item['kind'].capitalize()}" + (f" to {item['target']}" if item["target"] else ""): item["content"]
                for n, item in enumerate(items, 1)}
        rows.update(warnings)
        pending.update(kind="approval", id="mandate")
        self.hub.publish(contract.message("approval", record.id, id="mandate", action="Do what you dictated, without asking again",
                                          fields=rows, url="", mandate=True))
        msg = inbox.get()
        pending.clear()
        return None if msg["type"] == "stop" else items if msg["type"] == "approve" else []

    def _run(self, context, record) -> None:
        with self.lock:
            stand_in, pending, inbox = (self.active[key] for key in ("episode", "pending", "inbox"))
        start, problem = start_address(record.start_url or os.environ.get("HARNESS_START_URL", "about:blank"))
        if problem:
            self.hub.publish(contract.message("error", record.id, text=problem, reason="bad_address", retryable=False))
            return
        if stand_in.stop_requested:
            self.hub.publish(contract.stopped(record.id, "user_stop"))
            return
        host = (urlparse(start).hostname or "").lower()
        if host and host not in guard.allow_hosts():
            self.hub.publish(contract.message("error", record.id, reason="domain_blocked", retryable=False,
                                              text=f"{host} is not an allowed site. Add it to HARNESS_ALLOW_DOMAINS."))
            return
        self.hub.set_status(record.id, "running")
        for site in self.sites:  # a site may lay out files for its own tasks
            if getattr(site, "before", None):
                site.before(record, self.files_dir)
        # a watch only reads one page: it is never split
        legs = [Leg("browser", record.task, "reads a page on a schedule")] if record.read_only else \
            route(record.task, self.files_dir, start)
        paths, missing = attachments.check(self.files_dir, record.files)  # what the person attached, in the files folder
        problem = missing or next((leg.problem for leg in legs if leg.problem), "")
        if problem:
            self.hub.publish(contract.message("error", record.id, text=problem, reason="file_missing", retryable=False))
            return
        if paths:
            self.hub.publish(contract.message("status", record.id, text="Got what you attached: " + ", ".join(p.name for p in paths)))
        words = " ; ".join(leg.task for leg in legs if leg.specialist != "office") if not record.read_only else ""
        named = [p for p in downloads.named(self.files_dir, words) if p not in paths]  # "send cv.pdf to ...": no need to attach it
        if named:
            self.hub.publish(contract.message("status", record.id, text="From your files folder: " + ", ".join(p.name for p in named)))
        given = attachments.for_model([*paths, *named][:attachments.MAX_FILES])  # for every browser leg's model
        owner = areas.load(Path(self.data_dir) / "areas.json")  # read once per task, like Settings
        draft = any(area["dial"] == "draft" for area in areas.named(owner, record.task, start))
        items = self._mandate(record, pending, inbox, draft)
        if items is None:
            self.hub.publish(contract.stopped(record.id, "user_stop"))
            return
        page, note = None, None
        try:
            for n, leg in enumerate(legs, 1):
                if stand_in.stop_requested:
                    self.hub.publish(contract.stopped(record.id, "user_stop"))
                    return
                with self.lock:
                    self.active = {"task_id": record.id, "episode": stand_in, "pending": pending, "inbox": inbox}
                self.hub.publish(handoff(record.id, leg, n, len(legs), note))
                final = n == len(legs)
                if leg.specialist == "office":
                    result = self._office(context, record, leg, note, pending, inbox, stand_in, final)
                else:
                    if page is None:
                        self.hub.publish(contract.message("status", record.id, text=f"Opening {host or 'the browser'}"))
                        page = self._open(context, record)
                        if why := _goto(page, start):
                            self.hub.publish(contract.message("error", record.id, reason="site_unreachable", retryable=True,
                                                              text=f"I couldn't open {host}: {why}"))
                            return
                    elif start != "about:blank":
                        page.goto(start)
                    result = self._browse(page, record, leg.task if len(legs) > 1 else record.task, items, pending, inbox,
                                          final, stand_in, leg.specialist, owner, given)
                if result is None:  # the leg ended the task: its error, stop or done was sent
                    return
                if leg.specialist == "office" and (self.files_dir / result["where"]).is_file():  # the next leg may send it
                    given = [*[f for f in given if f["name"] != result["where"]], *attachments.for_model([self.files_dir / result["where"]])]
                note = Note(leg.specialist, found=result.get("answer", ""), where=result.get("where", ""),
                            done=result.get("done", ""), checked=result.get("checked"))
        finally:
            if page is not None:
                page.close()

    def _open(self, context, record):
        page = browser_tabs.Tabs(context.new_page(), None if record.read_only else self.files_dir)  # a watch keeps nothing
        for site in self.sites:
            site.prepare(page, record)
        return page

    def _judge(self, record, answer, log):
        events = [{"kind": e.kind, **e.data} for e in log.events] if log else []
        return next((v for v in (site.judge(record, answer, events) for site in self.sites) if v is not None), None)

    def _browse(self, page, record, task: str, items: list, pending: dict, inbox, final: bool, stand_in,
                specialist: str = "browser", owner: list = (), given: list = ()) -> dict | None:
        """One browser (or social) leg through the GUI harness. Its result when it completed and is not the last leg.
        owner: the owner's areas (areas.py). Their rules go to the model; their dial may run a commit without a card.
        given: the files the person attached (attachments.for_model), shown to the model every turn."""
        log = EventLog(self.data_dir / "tasks" / f"{record.id}.episode.jsonl")
        translator = Translator(self.hub, record.id, page, pending, lambda answer: self._judge(record, answer, log), final)
        log.subscribe(translator)
        steps = int(os.environ.get("HARNESS_TASK_STEPS", "20"))
        episode = episodes.start(TaskState.new(task, "server"), Settings.from_env(steps), log, mandate=items,
                                 rules=areas.brief(areas.named(owner, task, page.url)), attachments=list(given))
        translator.files = lambda: episode.state.attachments
        with self.lock:
            episode.stop_requested = stand_in.stop_requested  # a Stop while the site was opening
            self.active = {"task_id": record.id, "episode": episode, "pending": pending, "inbox": inbox}
        if specialist == "social":
            translator.on_mandated = lambda idx: [self.social.count(MANDATE_KINDS.get(items[i]["kind"], "publish"),
                                                                    items[i]["content"], page.url) for i in idx if i < len(items)]
        def approver(actions, snap):  # risky: ask the app, unless the person already approved this very step
            if not is_risky(actions, snap):
                return True
            if record.read_only:  # a watch only reads: refused at once, no approval card, no preapproval
                return False
            if signin.own(actions, snap, episode.state):  # their own saved login, on its own site: the yes was given on the login card
                translator.send("status", text=f"Signing in to {urlparse(snap.url).hostname} with your saved login")
                return signin.OWN
            commit = self.social.commit_of(actions, snap, episode.state) if specialist == "social" else None
            if commit:  # the social specialist says what it thinks first (server/social_leg.py)
                advice = self.social.review(*commit)
                if advice.level in ("owner", "never"):
                    translator.refusal = f"Refused: {advice.title}" + (f" {advice.suggestion}" if advice.suggestion else "")
                    return False
                self.social.ask(record.id, *commit, advice)
                translator.advice = advice.public() if advice.level == "advise" else None
            if any(getattr(site, "preapproved", None) and site.preapproved(record, actions, snap) for site in self.sites):
                if commit:
                    self.social.drop(record.id)
                    translator.advice = None
                    self.social.count(*commit)
                return True
            level, name = areas.dial(owner, snap.url, record.task)  # the owner's dial for this page (areas.py)
            verdict = areas.decide(level, areas.kind(actions, snap))
            if verdict is False:
                self.social.drop(record.id)
                translator.advice, translator.refusal = None, f"Left it for you: {name} is set to Draft only"
                return False
            if verdict and not translator.advice:  # advice the person should see still comes on a card
                if commit:
                    self.social.drop(record.id)
                    self.social.count(*commit)
                translator.send("status", text=f"Going ahead without asking: {name} is set to {areas.LABELS[level]}")
                return True
            return None
        while True:
            runtime.run(episode, page, self._policy(), approver, None)
            if episode.status != WAITING:
                break
            if record.read_only:  # nobody is asked (a question, a login): the run ends instead of waiting
                episode.move(STOPPED, "read_only")
                break
            msg = inbox.get()
            if msg["type"] == "stop":
                episode.move(STOPPED, "user_stop")
            elif msg["type"] in ("approve", "reject"):
                results = human.resolve_approval(episode, page, msg["type"] == "approve")
                ran = bool(results) and all(r.success for r in results)  # counted only once it went out
                self.social.decided(record.id, msg["type"] == "approve", ran)  # a no-op unless a social commit waited
            else:
                human.answer(episode, msg["text"])
        self.social.drop(record.id)
        with self.lock:  # a Stop that reached this leg as it finished stops the whole task
            stand_in.stop_requested = stand_in.stop_requested or episode.stop_requested
            self.active = {"task_id": record.id, "episode": stand_in, "pending": pending, "inbox": inbox}
        if final or episode.status != COMPLETED or translator.result is None:
            return None
        return {**translator.result, "where": page.url}

    def _office(self, context, record, leg, note, pending: dict, inbox, stand_in, final: bool) -> dict | None:
        """One office leg: the newest version of a file in the files folder changes; the original never does."""
        send = lambda kind, /, **data: self.hub.publish(contract.message(kind, record.id, **data))  # noqa: E731
        asked = [0]
        def ask(text: str) -> str | None:
            asked[0] += 1
            ident = f"q-office{asked[0]}"
            pending.update(kind="question", id=ident)
            send("question", id=ident, text=text)
            msg = inbox.get()
            pending.clear()
            return None if msg["type"] == "stop" else msg["text"]
        def shot(markup: str) -> str:
            preview = context.new_page()
            try:
                preview.set_viewport_size({"width": 900, "height": 560})  # the shape of the app's browser card
                preview.set_content(markup)
                return jpeg(preview.screenshot(type="png"))
            finally:
                preview.close()
        result = OfficeLeg(send, ask, shot, self.files_dir, lambda: stand_in.stop_requested).run(leg, note)
        if result is None:
            return None
        made = result["path"]
        if made.name not in leg.files and made.is_file():  # a new version or a converted file: open it from the app
            send("file", **attachments.entry(made), made=True)
        if final:
            verdict = self._judge(record, result["answer"], None)
            checks = verdict[1] if verdict else result["problems"]
            send("done", result=result["answer"], verified=verdict[0] if verdict else result["checked"],
                 **({"checks": checks} if checks else {}))
            return None
        return {"answer": "", "done": result["answer"], "where": result["path"].name, "checked": result["checked"]}
