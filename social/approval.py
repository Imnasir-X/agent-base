"""The owner's acceptance of a card, bound to one commit in the GUI run (as server/feed.py's preapproved does).

S3 gives one GuiBinding to Hands(binding=...) and to the runner in sites=[...]. It approves exactly one step:
a single click on the job's own button, in the form of the job's own target, on the job's page, while the form's
text (and time) equal, character for character, what the owner accepted. Anything else risky still asks.
"""
import threading
from urllib.parse import urlparse


def _plain(text: str) -> str:
    return str(text).replace("\r\n", "\n").strip()


class GuiBinding:
    def __init__(self, site: str, reader=None):
        """site: where the jobs run (only its pages are approved). reader: a Connector, to verify from the data."""
        self.host, self.reader, self.lock = urlparse(site).netloc, reader, threading.RLock()
        self.waiting: dict[str, list[dict]] = {}  # task text -> jobs not yet claimed by a task
        self.jobs: dict[str, dict] = {}  # task id -> job
        self.pages: dict[str, object] = {}

    def expect(self, job: dict) -> None:
        with self.lock:
            self.waiting.setdefault(job["task"].strip(), []).append({**job, "used": False})

    def job(self, record) -> dict | None:
        with self.lock:
            if record.id not in self.jobs and self.waiting.get(record.task.strip()):
                self.jobs[record.id] = self.waiting[record.task.strip()].pop(0)
            return self.jobs.get(record.id)

    def prepare(self, page, record) -> None:
        if self.job(record):
            self.pages[record.id] = page
            page.set_extra_http_headers({"X-Actor": "agent"})

    def preapproved(self, record, actions, snapshot) -> bool:
        job, page = self.job(record), self.pages.get(record.id)
        if not job or job["used"] or page is None or len(actions) != 1 or actions[0].type != "click_element":
            return False
        target = next((el for el in snapshot.elements if el["id"] == (actions[0].params or {}).get("id")), {})
        label, wanted = target.get("text") or "", job["button"]
        url = urlparse(snapshot.url)
        named = label == wanted or label.startswith(wanted + " ")
        if (url.netloc != self.host or url.path != job["path"] or target.get("tag") != "button" or not named
                or target.get("form_action") != job["form_action"]):
            return False
        try:
            form = f'form[action="{job["form_action"]}"]'
            same = _plain(page.locator(f"{form} textarea").input_value(timeout=2000)) == _plain(job["text"])
            if same and job["kind"] == "schedule":
                same = page.locator(f'{form} input[name="publish_at"]').input_value(timeout=2000).strip() == job["when"]
        except Exception:
            return False  # fail closed: the person is asked instead
        job["used"] = bool(same)
        return job["used"]

    def judge(self, record, answer, events):
        """(done, problems) from the platform's data, or None when this is not a social task or it cannot be read."""
        job = self.job(record)
        if not job or not self.reader:
            return None
        try:
            done = self._done(job)
        except Exception:
            return None
        return done, [] if done else ["the platform does not show what was approved"]

    def _done(self, job: dict) -> bool:
        text = _plain(job["text"])
        if job["kind"] in ("publish", "schedule"):
            return any(_plain(p["text"]) == text and (job["kind"] == "publish" or p["publish_at"] == job["when"]
                       or p["published_at"] == job["when"]) for p in self.reader.posts())
        if job["kind"] == "reply_comment":
            return any(c["from_page"] and str(c["reply_to"]) == job["target"] and _plain(c["text"]) == text
                       for c in self.reader.comments(job["post_id"]))
        return any(str(t["id"]) == job["target"] and any(m["from_page"] and _plain(m["text"]) == text for m in t["messages"])
                   for t in self.reader.threads())
