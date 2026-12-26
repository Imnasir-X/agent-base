"""Proactive suggestions for the app: the proactive agent watches a world of its own and offers cards.

Sandbox mode runs a second copy of the local Webmail and Shop admin: Sam's
world. At start it plays WARM_DAYS of the proactive simulation there (mail and
orders arrive, a simulated Sam handles them), so the agent has learned Sam's
habits. Then the person using the app is Sam: what they do in that mail and
shop (in a normal browser tab) is evidence, the agent ticks when they act, and
"advance" moves the world's clock so new mail and orders arrive.

Each card goes out as a "suggestion" message on the feed stream
(task_id "suggestions"), and again whenever its status or its items change. A
card may hold several like items (proactive/cards.py); its answer is for all. The app
answers with suggestion_reply: accept, dismiss, never, or undo (an automatic
action is put back, as the person: the agent learns it was wrong), answers a
habit question (a card of kind "question") with question_reply, and edits
what the agent believes with belief_reply: forget or wrong. See CONTRACT.md.

Accept is carried out one of two ways:
  hands="gui"  the GUI agent does it in a real browser on Sam's world, as a task
               of its own (handoff.gui_task): the card goes to "running" with
               run_task_id, so the app can show the live browser. Pressing Do it
               approves the one step the card named (that button, on that item's
               page); anything else risky still asks. A forward always shows its
               approval card: information leaves, so the person sees the fields.
               When the task ends, the data decides: "accepted" if the change
               happened, "failed" if not.
  hands="api"  the apps' API does it at once (the simulation's executor).
The agent's browser marks its requests as the agent's (X-Actor: agent), so the
proactive agent never learns from its own actions as if they were Sam's.
"""
from urllib.parse import urlparse
import random
import threading

from apps.mail import Mail
from apps.shop import Shop
from apps.web import AppServer
from events import EventLog
from proactive import cards, simulate
from proactive.titles import short
from apps.shop_views import LABEL
from proactive import handoff
from proactive.agent import ProactiveAgent
from proactive.followups import WAIT_DAYS
from server import contract

FEED = contract.FEED
WARM_DAYS = 10
SHOWN = ("open", "running", "accepted", "failed", "dismissed", "never", "done", "undone", "expired", "done_by_person")
CLICK = {"archive": "Archive", "delete": "Delete"}  # the one button a card's acceptance approves; set_status: LABEL[to]


def card(agent: ProactiveAgent, group: list, run_task_id: str = "") -> dict:
    status, shown = cards.view(group)
    first = shown[0]
    prop = agent.model.props.get(first.prop)
    why = prop.text() if prop else ""
    if first.verb == "remind":
        why = f"When you forward an email and nothing comes back in {WAIT_DAYS} days, a reminder is offered."
    text = cards.text(shown)
    title, detail = short(text)
    out = {"run_task_id": run_task_id, "id": first.batch, "text": text, "title": title, "detail": detail, "verb": first.verb, "item": first.item,
           "count": len(shown), "items": [s.what for s in shown], "auto": first.auto, "status": status, "why": why,
           "clock": agent.store.clock,
           "warning": "You have never sent this sender's mail to that address." if first.new_flow else ""}
    return out if first.verb == "remind" else {**out, "confidence": min(s.p for s in shown)}


def question_card(cid: int, text: str, options: list, belief: str, status: str, clock: str) -> dict:
    return {"kind": "question", "id": cid, "text": text, "options": [{"id": i, "label": n} for i, n in options],
            "belief": belief, "status": status, "why": "I am not sure of this habit, so I am asking.", "warning": "",
            "auto": False, "run_task_id": "", "clock": clock}


class ProactiveFeed:
    def __init__(self, hub, log_path, warm_days: int = WARM_DAYS, seed: int = 7, poll_s: float = 0.5, hands: str = "api"):
        self.hub, self.lock, self.hands = hub, threading.RLock(), hands
        self.submit = None  # the runner's submit(record), for hands="gui"
        self.jobs: dict[str, dict] = {}  # task_id -> {"sid", "task", "used"}: tasks doing an accepted suggestion
        self.server = AppServer([Shop(), Mail()]).start()
        self.store = self.server.store
        self.agent = ProactiveAgent(self.store, log=EventLog(log_path))
        self.rng, self.sam = random.Random(seed), {"rng": random.Random(seed + 1)}
        self.plan, self.day, self.hour = simulate.world_events(self.rng), 0, 0
        self._warm(warm_days)
        # the past is not shown, except the cards still waiting for Sam
        self.sent: dict[int, tuple] = {bid: self._state(group) for bid, group in self._cards() if cards.view(group)[0] != "open"}
        self.past = set(self.sent)  # never shown, so never answerable
        hub.open_feed()
        hub.observers.append(self._observe)
        self._publish()
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._watch, args=(poll_s,), daemon=True)
        self.thread.start()

    def _warm(self, days: int) -> None:
        """Sam's past: the world runs and the simulated Sam answers suggestions and does the rest by hand."""
        stats = simulate._Stats()
        while (self.day, self.hour) < (days, 8):  # up to 08:00 on the first live day; Sam last looked at 17:00 the day before
            self._hour()
            if self.hour in simulate.SESSIONS:
                simulate._session(self.store, self.agent, self.day, self.sam, stats)
                self.agent.tick()
            self._next_hour()
        self._hour()

    def _hour(self) -> None:
        self.store.clock = simulate._at(self.day, self.hour)
        for event in self.plan.get((self.day, self.hour), []):
            simulate.apply_world(self.store, event, self.rng)
        self.agent.tick()

    def _next_hour(self) -> None:
        self.hour = (self.hour + 1) % 24
        self.day += self.hour == 0

    # live --------------------------------------------------------------------
    def _watch(self, poll_s: float) -> None:
        """Tick when the person did something in Sam's mail or shop."""
        while not self.stop_event.wait(poll_s):
            if len(self.store.audit) != self.seen:
                with self.lock:
                    self.agent.tick()
                    self._publish()

    def _publish(self) -> None:
        self.seen = len(self.store.audit)
        for bid, group in self._cards():
            state = self._state(group)
            if self.sent.get(bid) != state and state[0] in SHOWN:
                self.sent[bid] = state
                self.past.discard(bid)
                self.hub.publish(contract.message("suggestion", FEED, **card(self.agent, group, state[2])))
        for q in self.agent.questions.values():
            cid, state = contract.QUESTION_CARDS + q.id, (q.status, q.text)
            if self.sent.get(cid) != state and (q.status == "open" or cid in self.sent):
                self.sent[cid] = state
                self.hub.publish(contract.message("suggestion", FEED, **question_card(
                    cid, q.text, q.options, q.belief, q.status, self.store.clock)))

    def _cards(self):
        return cards.batches(self.agent.suggestions.values()).items()

    def _state(self, group: list) -> tuple:
        """What makes a card worth sending again: its status, its items and the task doing it."""
        status, shown = cards.view(group)
        ids = [s.id for s in shown]
        runs = [(t, self.agent.suggestions[j["sid"]].status) for t, j in self.jobs.items() if j["sid"] in ids]
        now = next((t for t, state in runs if state == "running"), runs[-1][0] if runs else "")  # the task to watch
        return status, tuple(ids), now

    def command(self, msg: dict) -> tuple[bool, str]:
        """suggestion_reply, question_reply, belief_reply or advance: (ok, text for the notice)."""
        with self.lock:
            if msg["type"] == "question_reply":
                return self._answer(msg)
            if msg["type"] == "belief_reply":
                return self._edit_belief(msg)
            if msg["type"] == "advance":
                if self.day >= simulate.DAYS:
                    return False, "Sam's world has run out of days. Restart the server for a new one."
                for _ in range(msg["hours"]):
                    self._next_hour()
                    self._hour()
                self._publish()
                return True, f"It is now {self.store.clock}."
            bid = msg["id"]
            group = [s for s in self.agent.suggestions.values() if s.batch == bid]
            if not group or bid not in self.sent or bid in self.past:
                return False, "No such suggestion."
            status, shown = cards.view(group)
            if msg.get("count") and status == "open" and len(shown) > msg["count"]:  # items that joined after the person looked
                rest = sorted(shown, key=lambda s: s.id)[msg["count"]:]
                for s in rest:
                    s.batch = rest[0].id
                shown = [s for s in shown if s not in rest]
            if msg["reply"] == "undo":
                done = [s for s in group if s.auto and s.status == "done" and s.item.startswith("mail:")]
                if not done:
                    return False, "Only an action the agent took by itself can be undone."
                for s in done:
                    self.store.act_as("mail", "user").change("messages", int(s.item.partition(":")[2]), folder="inbox")
                self.agent.tick()  # it sees the person's undo and learns from it
            elif status != "open":
                return False, f"That suggestion is already {status}."
            elif msg["reply"] == "accept" and self.hands == "gui" and any(handoff.still_valid(self.store.tables, s) for s in shown):
                return self._start(shown)
            elif not self.agent.feedback(bid, msg["reply"]) and msg["reply"] == "accept":
                self._publish()
                return False, "It could not be done: the item changed since the suggestion was made."
            self._publish()
            return True, {"accept": "Done.", "dismiss": "Dismissed.", "never": "It will not suggest that again.",
                          "undo": "Put back."}[msg["reply"]]

    def _answer(self, msg: dict) -> tuple[bool, str]:
        q = self.agent.questions.get(msg["id"] - contract.QUESTION_CARDS)
        if not q or msg["id"] not in self.sent:
            return False, "No such question."
        if q.status != "open":
            return False, f"That question is already {q.status}."
        if not self.agent.answer(q.id, msg["option"]):
            return False, "That is not one of the options."
        self._publish()
        return True, "One more: what decides it?" if q.status == "open" else "Thanks, noted."

    def _edit_belief(self, msg: dict) -> tuple[bool, str]:
        edit = self.agent.model.forget if msg["reply"] == "forget" else self.agent.model.wrong
        key = edit(msg["id"])
        if not key:
            return False, "No such belief."
        for s in self.agent.suggestions.values():
            if s.prop == key and s.status == "open":
                s.status = "expired"  # a card must not outlive the belief behind it
        for q in self.agent.questions.values():
            if q.prop == key and q.status == "open":
                q.status = "expired"
        self._publish()
        return True, "Forgotten." if msg["reply"] == "forget" else "Switched off."

    # the GUI agent as the hands -----------------------------------------------------
    def _start(self, shown: list) -> tuple[bool, str]:
        """One task per item, each bound to its own item as it was; an item that changed is left out."""
        if not self.submit:
            return False, "No browser runner is attached to do it."
        records = []
        for s in shown:
            if not handoff.still_valid(self.store.tables, s):
                self.agent.finish(s.id, False, "expired")
                continue
            self.agent.begin(s.id)
            job = handoff.gui_task(self.store.tables, s)
            record = self.hub.create(job["task"], self.server.url(job["start"]))
            self.jobs[record.id] = {"sid": s.id, "task": job, "used": False}
            records.append(record)
        self._publish()  # the card says "running" with a task's id before that task's first message
        for record in records:
            self.submit(record)
        return True, "Doing it in the browser."

    def _observe(self, msg: dict) -> None:
        if msg.get("task_id") in self.jobs and msg["type"] in ("done", "error"):
            with self.lock:
                job = self.jobs[msg["task_id"]]
                s = self.agent.suggestions[job["sid"]]
                if s.status == "running":
                    self.agent.finish(s.id, handoff.achieved(self.store.tables, s))
                    self._publish()

    def prepare(self, page, record) -> None:
        if (record.start_url or "").startswith(self.server.base):
            page.set_extra_http_headers({"X-Actor": "agent"})  # never mistaken for Sam's own actions

    def judge(self, record, answer, events):
        job = self.jobs.get(record.id)
        if not job:
            return None
        s = self.agent.suggestions[job["sid"]]
        done = handoff.achieved(self.store.tables, s)
        return done, [] if done else [f"{s.item} was not changed as the suggestion said"]

    def preapproved(self, record, actions, snapshot) -> bool:
        """Do it approved exactly one step: the card's own button, clicked once, on the item's page."""
        job = self.jobs.get(record.id)
        if not job or job["used"] or len(actions) != 1 or actions[0].type != "click_element":
            return False
        s = self.agent.suggestions[job["sid"]]
        label = CLICK.get(s.verb) or (LABEL.get(s.params.get("to", "")) if s.verb == "set_status" else None)
        target = next((el for el in snapshot.elements if el["id"] == (actions[0].params or {}).get("id")), {})
        if not label or target.get("text") != label or urlparse(snapshot.url).path != job["task"]["start"]:
            return False
        job["used"] = True
        self.agent.emit("preapproved", suggestion=s.batch, task=record.id, label=label)
        return True

    def script_for(self, task: str):
        """For the scripted policy: the clicks that do an accepted suggestion (the task starts on the item's page)."""
        job = next((j for j in self.jobs.values() if j["task"]["task"] == task.strip()), None)
        if not job:
            return None
        s = self.agent.suggestions[job["sid"]]
        steps = {"archive": [("click", "Archive")], "delete": [("click", "Delete")],
                 "forward": [("click", "Forward"), ("type", "To", s.params.get("to", "")), ("click", "Send")],
                 "set_status": [("click", LABEL.get(s.params.get("to", ""), ""))], "remind": [("click", "Send")]}.get(s.verb)
        return (steps, self.server) if steps else None

    def info(self) -> dict:
        with self.lock:
            return {"enabled": True, "clock": self.store.clock, "mail": self.server.url("/mail"),
                    "shop": self.server.url("/shop"),
                    "beliefs": self.agent.model.beliefs(self.store.clock, 0.5, ids=True)}

    def close(self) -> None:
        self.stop_event.set()
        self.server.stop()


class FakeFeed:
    """Canned cards for building the app with --fake: every kind and status, no world behind them."""
    CARDS = [
        {"text": "Forward the email \"Invoice INV-2321 for last week\" from Karim Rahman to finance@example.com?",
         "verb": "forward", "item": "mail:41", "confidence": 0.86, "auto": False, "status": "open",
         "why": "When an email from karim@supplier.example.com arrives, you forward it to finance@example.com.", "warning": ""},
        {"text": "Forward the email \"Invoice LC-85 for tea leaves\" from Leaf and Co to finance@example.com?",
         "verb": "forward", "item": "mail:44", "confidence": 0.71, "auto": False, "status": "open",
         "why": "When an email about 'invoice' arrives, you forward it to finance@example.com.",
         "warning": "You have never sent this sender's mail to that address."},
        {"text": "Archive 3 emails from TechWeekly Newsletter?", "verb": "archive", "item": "mail:45",
         "confidence": 0.95, "auto": True, "status": "done", "why": "When an email about 'newsletter' arrives, you archive it.",
         "warning": "", "count": 3, "items": [f'the email "TechWeekly Newsletter: issue {n}" from TechWeekly Newsletter'
                                              for n in (12, 13, 14)]},
    ]
    QUESTION = ("When an order is paid, do you mark it shipped?", [("always", "Always"), ("never", "Never"),
                ("sometimes", "Only sometimes"), ("not_sure", "Not sure")])
    FOLLOW_UP = ("What decides it? When an order is paid, do you mark it shipped?",
                 [("feature1", "only for returning customers"), ("other", "Something else")])

    BELIEFS = [
        {"id": "fake-forward", "confidence": 0.86,
         "text": "When an email from karim@supplier.example.com arrives, you forward it to finance@example.com."},
        {"id": "fake-archive", "confidence": 0.95, "text": "When an email about 'newsletter' arrives, you archive it."},
    ]

    def __init__(self, hub, submit=None):
        """submit: the fake runner's; then Do it plays a short fake task (status "running" with run_task_id) first."""
        self.hub, self.submit, self.runs = hub, submit, {}
        self.beliefs = [dict(b) for b in self.BELIEFS]
        one = {"clock": "2026-12-11 09:00", "run_task_id": "", "count": 1}
        self.cards = {i + 1: {**one, "id": i + 1, "items": [c["text"].partition(" to ")[0].split(" ", 1)[1].rstrip("?")],
                              **dict(zip(("title", "detail"), short(c["text"]))), **c} for i, c in enumerate(self.CARDS)}
        hub.open_feed()
        hub.observers.append(self._observe)
        for c in self.cards.values():
            hub.publish(contract.message("suggestion", FEED, **c))
        self.question = question_card(contract.QUESTION_CARDS + 1, *self.QUESTION, "fake-ship", "open", one["clock"])
        hub.publish(contract.message("suggestion", FEED, **self.question))

    def command(self, msg: dict) -> tuple[bool, str]:
        if msg["type"] == "question_reply":
            return self._answer(msg)
        if msg["type"] == "advance":
            return False, "The fake server has no world to advance. Use --apps."
        if msg["type"] == "belief_reply":
            kept = [b for b in self.beliefs if b["id"] != msg["id"]]
            if len(kept) == len(self.beliefs):
                return False, "No such belief."
            self.beliefs = kept
            return True, "Forgotten." if msg["reply"] == "forget" else "Switched off."
        c = self.cards.get(msg["id"])
        if not c:
            return False, "No such suggestion."
        done = {"accept": "accepted", "dismiss": "dismissed", "never": "never"}
        if msg["reply"] == "undo" and not (c["auto"] and c["status"] == "done"):
            return False, "Only an action the agent took by itself can be undone."
        if msg["reply"] != "undo" and c["status"] != "open":
            return False, f"That suggestion is already {c['status']}."
        if msg["reply"] == "accept" and self.submit:
            record = self.hub.create("quick: " + c["text"])  # "quick": no question, no approval
            c.update(status="running", run_task_id=record.id)
            self.runs[record.id] = c["id"]
            self.hub.publish(contract.message("suggestion", FEED, **c))
            self.submit(record)
            return True, "Doing it in the browser."
        c["status"] = "undone" if msg["reply"] == "undo" else done[msg["reply"]]
        self.hub.publish(contract.message("suggestion", FEED, **c))
        return True, "Done."

    def _answer(self, msg: dict) -> tuple[bool, str]:
        q = self.question
        if msg["id"] != q["id"] or q["status"] != "open":
            return False, "No such question."
        if msg["option"] not in [o["id"] for o in q["options"]]:
            return False, "That is not one of the options."
        if msg["option"] == "sometimes":
            q.update(question_card(q["id"], *self.FOLLOW_UP, q["belief"], "open", q["clock"]))
        else:
            q["status"] = "answered"
        self.hub.publish(contract.message("suggestion", FEED, **q))
        return True, "One more: what decides it?" if q["status"] == "open" else "Thanks, noted."

    def _observe(self, msg: dict) -> None:
        if msg.get("task_id") in self.runs and msg["type"] in ("done", "error"):
            c = self.cards[self.runs.pop(msg["task_id"])]
            c["status"] = "accepted" if msg["type"] == "done" else "failed"
            self.hub.publish(contract.message("suggestion", FEED, **c))

    def info(self) -> dict:
        return {"enabled": True, "clock": "2026-12-11 09:00", "mail": "", "shop": "",
                "beliefs": [dict(b) for b in self.beliefs]}

    def close(self) -> None:
        pass
