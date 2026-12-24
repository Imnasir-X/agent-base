"""Record a person doing a task in a visible browser, as a run log the SFT exporter and the checks understand.

  python record_demo.py --list                         the sandbox presets
  python record_demo.py --preset mail_reply_karim      a sandbox task on the local apps (checked when you finish)
  python record_demo.py --task "..." --url https://... any site; you say at the end whether it worked

Do the task in the browser window. Each click, typed field, Enter, choice and
scroll is written as one step, with the screenshot you saw before doing it,
the element it hit and that element's box: the same intent/outcome events an
agent run writes (logs/demo_<task>_<time>.jsonl). Then in the terminal:
  Enter   finish (you are asked for the answer, if the task asks a question)
  ask     record that the agent should ask you something here, and your answer
  cancel  throw the recording away

How it lines up with the agent: after each action, once the page is quiet, the
recorder takes a snapshot exactly as the agent would (perception.observe: it
numbers the elements, saves the screenshot with secrets blacked out). A script
in the page reports which numbered element each action hit, so an action is
paired with the snapshot the person was looking at. Typing in one field is one
"type" step with the field's final text (the harness's type fills the field),
taken on the screenshot from before the typing started. A step whose element is
not in its snapshot (the page changed faster than the recorder could look) is
marked stale_snapshot, and the exporter ends the demo there. Password fields
become fill_secret with no value: a password is never written down.
"""
import argparse
import json
import queue
import sys
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import config
from actions import Action
from events import EventLog
from grounding import boxes
from perception import observe

RECORD_JS = """
(() => {
  if (window.__abRec) return; window.__abRec = true;
  let keys = 0, enterAt = 0;
  const send = (kind, data) => { try { window.__abRecord(Object.assign({kind}, data)); } catch (e) {} };
  const stamped = (node) => {  // the stamped element around node, across shadow roots (events are retargeted to the host)
    for (let n = node; n; n = n.getRootNode && n.getRootNode().host) {
      const hit = n.closest ? n.closest('[data-agent-id]') : null;
      if (hit) return hit;
    }
    return null;
  };
  const tgt = (e) => (e.composedPath && e.composedPath()[0]) || e.target;  // the real node, inside shadow roots
  const info = (node) => {
    const el = stamped(node);
    if (!el) return null;
    if (!el.__abKey) el.__abKey = ++keys;
    return {id: Number(el.getAttribute('data-agent-id')), key: el.__abKey, tag: el.tagName.toLowerCase(),
            password: String(el.type || '').toLowerCase() === 'password' || el.getAttribute('data-agent-secret') === '1'};
  };
  const field = (el) => el && (el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' &&
    !['checkbox', 'radio', 'submit', 'button', 'reset', 'image', 'file'].includes(String(el.type || '').toLowerCase())));
  document.addEventListener('click', (e) => {
    if (e.detail === 0 && Date.now() - enterAt < 500) return;  // Enter in a field "clicks" the form's submit button
    send('click', {target: info(tgt(e)), x: e.clientX, y: e.clientY});
  }, true);
  document.addEventListener('input', (e) => {
    if (!field(tgt(e))) return;
    const target = info(tgt(e));
    send('input', {target, value: target && target.password ? '' : String(tgt(e).value || '')});
  }, true);
  document.addEventListener('change', (e) => {
    if (tgt(e).tagName === 'SELECT') send('select', {target: info(tgt(e)), option: (tgt(e).selectedOptions[0] || {}).text || ''});
  }, true);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && field(tgt(e)) && tgt(e).tagName !== 'TEXTAREA') enterAt = Date.now();
    if (e.key === 'Enter' && !e.shiftKey) send('enter', {target: info(tgt(e)), field: field(tgt(e)), multiline: tgt(e).tagName === 'TEXTAREA'});
  }, true);
  let wheel = 0, timer = null;
  window.addEventListener('wheel', (e) => {
    wheel += e.deltaY; clearTimeout(timer);
    timer = setTimeout(() => { send('scroll', {dy: wheel}); wheel = 0; }, 350);
  }, {capture: true, passive: true});
})();
"""
SETTLE_S = 0.7      # a quiet page this long gets a new snapshot
TYPING_IDLE_S = 1.0  # typing paused this long: snapshot the page with the text in it


class Recorder:
    """Turns a person's browser events into harness steps. Call pump() often (it runs on Playwright's thread)."""

    def __init__(self, page, task: str, log_path: Path, task_id: str = "demo", start_url: str = "", echo=print):
        self.page, self.task, self.task_id, self.echo = page, task, task_id, echo
        self.log = EventLog(log_path)
        self.path = Path(log_path)
        self.inbox: list[dict] = []
        self.snap = None
        self.typing = None  # {"key", "id", "snap", "value", "password"}
        self.step, self.last_event, self.last_action, self.dirty = 0, 0.0, 0.0, False
        self.log.append("task", id=task_id, task=task, start=start_url, human="demo", model="human")
        page.expose_binding("__abRecord", lambda source, data: self.inbox.append({**data, "at": time.monotonic()}))
        page.add_init_script(RECORD_JS)
        page.on("framenavigated", lambda frame: frame == page.main_frame and self.inbox.append(
            {"kind": "navigated", "url": frame.url, "at": time.monotonic()}))

    def start(self, url: str) -> None:
        if url:
            self.page.goto(url)
        self.page.evaluate(RECORD_JS)
        self.snap = observe(self.page)

    # events -> steps --------------------------------------------------------------
    def pump(self) -> None:
        events, self.inbox = self.inbox, []
        for event in sorted(events, key=lambda e: e["at"]):
            if event["kind"] != "navigated":
                self.last_event = self.last_action = event["at"]  # a page load soon after this was caused by it
            getattr(self, "_on_" + event["kind"])(event)
        now = time.monotonic()
        if self.typing and now - self.last_event > TYPING_IDLE_S and self.dirty:
            self.snap, self.dirty = observe(self.page), False  # the text is in the field now; the type step keeps its own snapshot
        elif not self.typing and self.dirty and now - self.last_event > SETTLE_S:
            self.snap, self.dirty = observe(self.page), False

    def wait(self, seconds: float) -> None:
        """Let the page run and record what happens, for this long."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.page.wait_for_timeout(50)
            self.pump()

    def _on_click(self, event) -> None:
        target = event.get("target")
        if self.typing and target and target["key"] == self.typing["key"]:
            return  # a click inside the field being typed in
        self._flush()
        if target:
            self._record(Action("click_element", {"id": target["id"]}), target["id"])
        else:
            self._record(Action("click_xy", {"x": event["x"], "y": event["y"]}), None)

    def _on_input(self, event) -> None:
        target = event.get("target")
        if not target:
            return
        if self.typing and self.typing["key"] != target["key"]:
            self._flush()
        if not self.typing:
            self.typing = {"key": target["key"], "id": target["id"], "snap": self.snap, "password": target["password"]}
        self.typing["value"] = event.get("value", "")
        self.dirty = True

    def _on_enter(self, event) -> None:
        if event.get("multiline"):
            return  # a new line in a text area
        if event.get("field"):
            if self.typing:
                self._flush(submit=True)
            else:
                self._record(Action("key", {"key": "Enter"}), None)
            return
        if (event.get("target") or {}).get("tag") in ("button", "a", "input", "select"):
            return  # Enter on a button or link fires its click, which is recorded
        self._flush()
        self._record(Action("key", {"key": "Enter"}), None)

    def _on_select(self, event) -> None:
        self._flush()
        target = event.get("target")
        if target:
            self._record(Action("select", {"id": target["id"], "option": event.get("option", "")}), target["id"])

    def _on_scroll(self, event) -> None:
        self._flush()
        if abs(event.get("dy", 0)) >= 40:
            self._record(Action("scroll", {"direction": "down" if event["dy"] > 0 else "up"}), None)

    def _on_navigated(self, event) -> None:
        if self.step and event["at"] - self.last_action > 1.5:  # an address typed by hand, or Back: no element did it
            self._flush()
            self._record(Action("goto", {"url": event["url"]}), None)

    def _flush(self, submit: bool = False) -> None:
        typing, self.typing = self.typing, None
        if not typing:
            return
        if typing["password"]:
            action = Action("fill_secret", {"id": typing["id"]})  # the value is never recorded
        else:
            action = Action("type", {"id": typing["id"], "text": typing["value"], "submit": submit})
        self._record(action, typing["id"], snap=typing["snap"])

    def _record(self, action: Action, target, snap=None) -> None:
        snap = snap or self.snap
        known = target is None or any(el["id"] == target for el in snap.elements)
        error = None if known else "stale_snapshot"
        turn = uuid.uuid4().hex[:12]
        self.log.append("intent", turn_id=turn, step=self.step, task=self.task, subgoal=None,
                        observation={"raw": snap.raw_screenshot_path, "som": snap.som_screenshot_path, "url": snap.url,
                                     "boxes": boxes(snap.elements, [action])},
                        actions=[{"type": action.type, "params": dict(action.params)}], model="human")
        self.log.append("outcome", turn_id=turn, step=self.step, num_actions=1, latency_ms=0, usage=None, goal=None,
                        results=[{"success": error is None, "reason": error or ""}], error=error)
        label = next((el.get("text", "") for el in snap.elements if el["id"] == target), "") if target is not None else ""
        shown = {k: v for k, v in action.params.items() if k != "id"}
        self.echo(f"  {self.step + 1:>2}. {action.type} {label[:40]!r} {json.dumps(shown)[:80] if shown else ''}"
                  + (" (stale: will not be exported)" if error else ""))
        self.step += 1
        self.dirty = True

    # the person's commands -----------------------------------------------------------
    def ask(self, question: str, answer: str) -> None:
        self._settle()
        self._record(Action("ask_user", {"question": question}), None)
        self.log.append("user_answer", answer=answer)

    def finish(self, answer: str | None = None, checker=None, success: bool | None = None) -> dict:
        """End the demo: a done step (with the answer, if any), then task_end judged by checker or by the person."""
        self._settle()
        self._record(Action("done", {"answer": answer} if answer else {}), None)
        events = [{"kind": e.kind, **e.data} for e in self.log.events]
        failures = checker(answer, events) if checker else []
        passed = not failures if checker else bool(success)
        self.log.append("task_end", success=passed, failures=failures, answer=answer, judge="checks" if checker else "person")
        return {"success": passed, "failures": failures, "steps": self.step, "log": str(self.path)}

    def cancel(self) -> None:
        self.path.unlink(missing_ok=True)

    def _settle(self) -> None:
        self.wait(0.2)
        self._flush()
        self.snap, self.dirty = observe(self.page), False


def demo_checker(sandbox, preset: dict):
    """The preset's checks, less approval_requested: a person acting directly is asked nothing."""
    from apps import checks
    kept = [c for c in preset["checks"] if "approval_requested" not in c]
    return lambda answer, events: checks.run(kept, sandbox.server.state(), answer, events)


def _commands(out: queue.Queue, ask_answer: bool) -> None:
    """Terminal input on its own thread; Playwright stays on the main one."""
    while True:
        try:
            line = input().strip().lower()
        except EOFError:
            line = "cancel"
        if line in ("", "done", "finish"):
            answer = input("Answer, if the task asks a question (Enter for none): ").strip() if ask_answer else ""
            out.put(("finish", answer))
            return
        if line == "ask":
            question = input("What should the agent ask here? ").strip()
            out.put(("ask", question, input("Your answer: ").strip()))
        elif line == "cancel":
            out.put(("cancel",))
            return
        else:
            print("Enter to finish, 'ask' to record a question, 'cancel' to discard.")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Record a person doing a task, as training data")
    parser.add_argument("--preset", help="a sandbox preset id (see --list)")
    parser.add_argument("--task", help="the task, for a site of your own")
    parser.add_argument("--url", help="the start page, for a site of your own")
    parser.add_argument("--list", action="store_true", help="list the sandbox presets")
    args = parser.parse_args(argv)
    from playwright.sync_api import sync_playwright

    from server.sandbox import Sandbox
    sandbox = Sandbox(generated=True) if (args.preset or args.list) else None  # generated tasks can be demoed too
    try:
        if args.list:
            for p in sandbox.presets():
                print(f"{p['id']:28} {p['split']:8} {p['task']}")
            return
        if args.preset:
            preset = sandbox.tasks.get(args.preset) or sys.exit(f"no preset {args.preset!r}; see --list")
            task, url, task_id = preset["task"], sandbox.server.url(preset["start"]), preset["id"]
            if preset.get("split") == "heldout":
                print("Note: a held-out task. The exporter never trains on it, so this demo will not become data.")
        elif args.task and args.url:
            task, url, task_id = args.task, args.url, "demo"
        else:
            parser.error("give --preset, or --task with --url")
        config.ensure_dirs()
        path = config.LOG_DIR / f"demo_{task_id}_{time.strftime('%Y-%m-%d_%H%M%S')}.jsonl"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=False)
            page = browser.new_context(viewport=config.VIEWPORT, device_scale_factor=1).new_page()
            if sandbox:
                sandbox.prepare(page, SimpleNamespace(start_url=url, task=task))
            recorder = Recorder(page, task, path, task_id, url)
            recorder.start(url)
            print(f"Task: {task}\nDo it in the browser window. Enter here to finish, 'ask' to record a question, 'cancel' to discard.")
            commands: queue.Queue = queue.Queue()
            threading.Thread(target=_commands, args=(commands, True), daemon=True).start()
            while True:
                recorder.wait(0.1)
                if commands.empty():
                    continue
                command = commands.get()
                if command[0] == "ask":
                    recorder.ask(command[1], command[2])
                    print(f"  asked {command[1]!r}, answered {command[2]!r}")
                elif command[0] == "cancel":
                    recorder.cancel()
                    print("Discarded.")
                    break
                else:
                    answer = command[1] or None
                    if sandbox:
                        result = recorder.finish(answer, demo_checker(sandbox, preset))
                    else:
                        result = recorder.finish(answer, success=input("Did the task succeed? [y/N] ").strip().lower() == "y")
                    verdict = "passed" if result["success"] else "failed: " + "; ".join(result["failures"] or ["you said no"])
                    print(f"{result['steps']} steps, {verdict}\nwrote {result['log']}\nExport with: python export_sft.py")
                    break
            browser.close()
    finally:
        if sandbox:
            sandbox.close()


if __name__ == "__main__":
    main()
