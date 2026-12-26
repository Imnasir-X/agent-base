"""The office leg of a task in the server, and the handoff message every leg starts with.

run_office works on the newest version of one file in the files folder, never the original. With a text model
(HARNESS_TEXT_MODEL) the office agent does the leg and reads the handoff note as data; without one the model-free
rules do it, and a value handed over ("put it in B2") reaches them only through note.fill. When that value is not a
plain value, the person is asked what to put in instead. Every change is shown as a picture of the file.
"""
import html

from office import rules, text_model
from office.actions import apply, newest, problems_of
from office.agent import OfficeAgent
from office.files import kind_of, load
from server import contract
from specialists import SPECIALISTS
from specialists.note import REFERS, Note, fill
from specialists.router import Leg


def handoff(task_id: str, leg: Leg, n: int, total: int, note: Note | None) -> dict:
    """The contract message that opens a leg: who takes over, which part of the task, why, and what was handed over."""
    data = {"specialist": leg.specialist, "label": SPECIALISTS[leg.specialist].label, "leg": n, "legs": total,
            "task": leg.task, "why": leg.why}
    if leg.files:
        data["files"] = leg.files
    if note is not None:
        data["note"] = note.public()
    return contract.message("handoff", task_id, **data)


def preview_html(path, changed: set[str]) -> str:
    """A picture of the file for the app: a spreadsheet as a grid with the changed cells marked, else its text."""
    if kind_of(path) == "xlsx":
        sheet = load(path).active
        rows = []
        for row in sheet.iter_rows(min_row=1, max_row=min(sheet.max_row, 14), max_col=min(sheet.max_column, 6)):
            cells = "".join(f"<td class='{'hit' if c.coordinate in changed else ''}'>{html.escape(str(c.value or ''))}</td>"
                            for c in row)
            rows.append(f"<tr><th>{row[0].row}</th>{cells}</tr>")
        body = f"<h1>{html.escape(path.name)} · {html.escape(sheet.title)}</h1><table>{''.join(rows)}</table>"
    else:
        from office.perceive import describe
        body = f"<h1>{html.escape(path.name)}</h1><pre>{html.escape(describe(path, 1800))}</pre>"
    return ("<style>body{font:20px system-ui;margin:26px;background:#f6f7f9;color:#1d2330}h1{font-size:21px;margin:0 0 16px}"
            "table{border-collapse:collapse;background:#fff}td,th{border:1px solid #dde1e7;padding:9px 16px;min-width:90px}"
            "th{background:#eef0f4;color:#7a8191;font-weight:500}.hit{outline:3px solid #ff5b1f;background:#fff4ee}"
            "pre{white-space:pre-wrap;background:#fff;padding:14px;border:1px solid #dde1e7}</style>" + body)


def plain(tool: str, args: dict) -> str:
    """One change in the person's words."""
    where = args.get("cell") or args.get("ref") or ""
    if tool == "set_value":
        return f"Wrote {str(args.get('value'))[:60]!r} into {where}"
    if tool == "set_formula":
        return f"Put {args.get('formula')} in {where}"
    return tool.replace("_", " ").capitalize() + (f" {where}" if where else "")


class OfficeLeg:
    """One office leg. send(kind, **data) publishes; ask(text) -> answer or None (stopped); shot(html) -> JPEG."""

    def __init__(self, send, ask, shot, files_dir, should_stop):
        self.send, self.ask, self.shot, self.files_dir, self.should_stop = send, ask, shot, files_dir, should_stop

    def run(self, leg: Leg, note: Note | None) -> dict | None:
        """{"answer", "path", "checked"}, or None when the leg ended the task (an error or a stop was sent)."""
        original = self.files_dir / leg.files[0]
        try:
            model = text_model.configured()
        except text_model.NotConfigured:
            model = None
        self.send("status", text=f"Opening {original.name}")
        changed: set[str] = set()
        if model is not None:
            def heard(event):
                result = event.get("result") or {}
                changed.update(c for c in [result.get("cell")] if c)
                call = event.get("call")
                self.send("status", text=plain(call["tool"], call.get("args") or {}) if isinstance(call, dict)
                          else "Thinking about the next change")
            out = OfficeAgent(model).run(leg.task, original, notes=note.for_model() if note else "",
                                         should_stop=self.should_stop, on_event=heard)
            if out["status"] == "stopped":
                return self._stopped()
            answer = out["answer"] or ("Saved " + newest(original).name if out["changed"] else "No change was needed.")
        else:
            instruction = fill(leg.task, note)
            if instruction is None:  # it refers to a value the note cannot give safely: ask the person
                found = f" The {note.source} specialist found: \"{note.found[:160]}\"." if note and note.found else ""
                reply = self.ask(f"What exactly should go into {original.name}?{found}")
                if reply is None:
                    return self._stopped()
                match = REFERS.search(leg.task)
                instruction = leg.task[:match.start(1)] + '"' + reply.replace('"', "'") + '"' + leg.task[match.end(1):]
            calls = rules.propose(instruction, original)
            if not calls:
                self.send("error", text=f"I can't do \"{leg.task[:120]}\" without a text model: the model-free rules don't "
                          "cover it. Set HARNESS_TEXT_MODEL to gemini or local.", reason="office_unsupported", retryable=False)
                return None
            said = []
            for tool, args in calls:
                if self.should_stop():
                    return self._stopped()
                result = apply(instruction, original, tool, args)
                changed.update(c for c in [result.get("cell")] if c)
                said.append(plain(tool, args))
                self.send("status", text=said[-1])
            answer = "; ".join(said) + f" in {newest(original).name}"
        final = newest(original)
        self.send("screenshot", image=self.shot(preview_html(final, changed)))
        problems = problems_of(final)
        return {"answer": answer + (f". The original {original.name} is unchanged." if final != original else ""),
                "path": final, "checked": not problems, "problems": problems[:5]}

    def _stopped(self):
        self.send("error", text=contract.STOP_TEXT["user_stop"], reason="user_stop", retryable=True)
        return None
