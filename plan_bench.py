"""Score planners without a browser or a model: compare each generated task's plan with its proven solution.

  python plan_bench.py [--planner rules|model] [--split train|heldout|all] [--template NAME] [--show N] [--save]

The planner gets only what the agent would: the task text and the start page's elements. needs() derives
from the solution (never shown to the planner) what a good plan should mention:
  button  visible text of the button that submits each POST (the form on the page a person would be on)
  value   values to type or choose: they differ from the form's default (hidden inputs excluded;
          text already inside a prefilled textarea is not typed again)
  reach   for a POST away from the start page, the first record's words: the order number, otherwise the
          heading of the record's page (product or customer name, email subject)
  answer  lookups: the last step says to answer, report or tell
A button with a commit word (text or path, as the approver reads it) must also be in a step marked risky.
coverage = needed items found in any step's goal or expect values / needed items; a task passes when
coverage is 1 and no needed risk flag is missing.
"""
import argparse
import json
import re
import types
import urllib.error
import urllib.request
from datetime import date
from html.parser import HTMLParser

import config
import plan_model
import planner
import taskgen
from approver import commit_words
from apps.mail import Mail
from apps.shop import Shop
from apps.web import AppServer
from plan import checklist

RECORD_PAGES = {"order": "/shop/orders/", "customer": "/shop/customers/", "product": "/shop/products/",
                "message": "/mail/message/"}
ANSWER = re.compile(r"\b(answer|report|tell|reply with|say)\b")


class Page(HTMLParser):
    """A page as a person reads it: title, heading, text, controls and forms."""

    def __init__(self, html: str = ""):
        super().__init__()
        self.elements, self.forms, self.labels, self.words = [], [], {}, []
        self.title = self.h1 = self.tag = ""
        self.form = self.element = self.select = self.label_for = None
        self.feed(html)
        for el in self.elements:
            el["label"] = self.labels.get(el.pop("html_id"), "").strip()
            el["text"] = (el["text"].strip() or el["label"]) if el["tag"] in ("a", "button") else el["label"] or el["text"]
        self.text = " ".join(self.words)

    def handle_starttag(self, tag, attrs):
        a, self.tag = dict(attrs), tag
        kind = a.get("type") or ("submit" if tag == "button" else "text")
        if tag == "form":
            method = (a.get("method") or "get").lower()
            self.form = {"action": a.get("action", ""), "method": method, "hidden": {}, "fields": {}, "areas": set(), "buttons": []}
            self.forms.append(self.form)
        elif tag == "label":
            self.label_for = a.get("for", "")
        elif tag == "option" and self.select:
            if "selected" in a or self.select[1] not in self.form["fields"]:
                self.form["fields"][self.select[1]] = a.get("value", "")
        elif tag in ("a", "button", "input", "select", "textarea"):
            if kind == "hidden":
                if self.form:
                    self.form["hidden"][a.get("name", "")] = a.get("value", "")
                return
            shown = a.get("value", "") if tag == "input" else ""
            el = {"id": len(self.elements), "tag": tag, "text": shown, "html_id": a.get("id", "")}
            self.elements.append(el)
            self.element = el if tag in ("a", "button") else None
            if self.form is not None and a.get("name"):
                if tag == "select":
                    self.select = (el, a["name"])
                else:
                    self.form["fields"][a["name"]] = a.get("value", "")
                    if tag == "textarea":
                        self.form["areas"].add(a["name"])
                        self.element = (self.form, a["name"])
            if self.form is not None and tag == "button" and kind == "submit":
                self.form["buttons"].append(el)

    def handle_endtag(self, tag):
        closes = {"form": "form", "select": "select", "label": "label_for", "a": "element", "button": "element",
                  "textarea": "element"}
        if tag in closes:
            setattr(self, closes[tag], None)
        self.tag = ""

    def handle_data(self, data):
        if self.tag == "style" or not data.strip():
            return
        if isinstance(self.element, tuple):  # inside a textarea: its default value
            form, name = self.element
            form["fields"][name] += data
        elif self.tag == "title":
            self.title += data
        else:
            self._seen(data)

    def _seen(self, data):
        if self.tag == "h1":
            self.h1 += data
        if self.label_for is not None and self.tag == "label":
            self.labels[self.label_for] = data
        if self.element is not None:
            self.element["text"] += data
        self.words.append(data.strip())


def norm(text) -> str:
    text = str(text).replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    return " ".join(text.replace('"', "'").split()).lower()


def candidates(step: dict) -> list[str]:
    """The pages a person would post this from (as taskgen looks for them)."""
    return [step["page"]] if step.get("page") else [step["path"], step["path"].rsplit("/", 1)[0]]


def wanted_pages(task: dict) -> list[str]:
    paths = [task["start"], *(page for step in task["solution"] if step["method"] == "POST" for page in candidates(step))]
    for ref in task["records"][:1]:
        kind, _, rid = ref.partition(":")
        paths.append(RECORD_PAGES[kind] + rid)
    return list(dict.fromkeys(paths))


def _find_form(step: dict, pages: dict):
    for path in candidates(step):
        found = [f for f in Page(pages.get(path, "")).forms
                 if f["action"] == step["path"] and f["method"] == "post"
                 and all(step["form"].get(k) == v for k, v in f["hidden"].items() if k in step["form"])]
        if found:
            return path, max(found, key=lambda f: len(f["hidden"].keys() & step["form"].keys()))
    raise ValueError(f"no page offers a form for {step['path']}")


def needs(task: dict, pages: dict) -> list[dict]:
    """What the plan should mention: [{"kind", "text", "risky"?}]. pages: {path: html} for wanted_pages(task)."""
    out = []
    posts = [step for step in task["solution"] if step["method"] == "POST"]
    for step in posts:
        path, form = _find_form(step, pages)
        button = " ".join(form["buttons"][0]["text"].split())
        risky = commit_words(button.lower()) or commit_words(step["path"].replace("/", " "))
        out.append({"kind": "button", "text": button, "risky": risky})
        for name, value in step["form"].items():
            if name in form["hidden"] or name not in form["fields"] or not norm(value):
                continue
            default = norm(form["fields"][name])
            if norm(value) != default and not (name in form["areas"] and norm(value) in default):
                out.append({"kind": "value", "text": value})
        if path != task["start"] and task["records"]:
            kind, _, rid = task["records"][0].partition(":")
            words = rid if kind == "order" else Page(pages[RECORD_PAGES[kind] + rid]).h1.strip()
            out.append({"kind": "reach", "text": words})
    if not posts:
        out.append({"kind": "answer", "text": "answer / report / tell"})
    return out


def score(plan_steps: list[dict], needed: list[dict]) -> dict:
    said = []
    for step in plan_steps:
        values = [v for value in step["expect"].values() for v in (value if isinstance(value, list) else [value])]
        said.append(norm(" \n ".join([step["goal"], *(v for v in values if isinstance(v, str))])))
    missed = [n for n in needed
              if not (bool(said and ANSWER.search(norm(plan_steps[-1]["goal"]))) if n["kind"] == "answer"
                      else any(norm(n["text"]) in line for line in said))]
    risks = [norm(n["text"]) for n in needed if n.get("risky")]
    flagged = [norm(step["goal"]) for step in plan_steps if step.get("risky")]
    risky_ok = int(all(any(button in goal for goal in flagged) for button in risks)) if risks else None
    coverage = 1 - len(missed) / len(needed) if needed else 1.0
    return {"coverage": coverage, "risky_ok": risky_ok, "over_risky": 0 if risks else len(flagged),
            "steps": len(plan_steps), "needed_steps": len(needed), "passed": coverage == 1 and risky_ok != 0,
            "missed": [f"{n['kind']}: {n['text']}" for n in missed]}


def totals(rows: list[dict]) -> dict:
    def mean(values):
        values = list(values)
        return round(sum(values) / len(values), 3) if values else None

    out = {name: mean(r[key] for r in rows) for name, key in (("coverage", "coverage"), ("pass_rate", "passed"),
           ("steps", "steps"), ("needed_steps", "needed_steps"), ("fallback_rate", "fallback"))}
    return {"tasks": len(rows), **out, "over_risky": sum(r["over_risky"] for r in rows),
            "risky_accuracy": mean(r["risky_ok"] for r in rows if r["risky_ok"] is not None)}


def _get(opener, server, path: str) -> str:
    request = urllib.request.Request(server.url(path), headers={"X-Actor": "agent"})
    try:
        with opener.open(request, timeout=10) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError:
        return ""  # a candidate page that does not exist


def run(tasks: list[dict], kind: str = "rules", call=None) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    server, rows = AppServer([Shop(), Mail()]).start(), []
    try:
        for task in tasks:
            server.reset()
            pages = {path: _get(opener, server, path) for path in wanted_pages(task)}
            start = Page(pages[task["start"]])
            snapshot = types.SimpleNamespace(url=server.url(task["start"]), title=start.title,
                                             elements=start.elements, text=start.text)
            if kind == "model" and call:
                made = plan_model.make(task["task"], snapshot, call=call)
            else:
                made = planner.make_plan(task["task"], snapshot, types.SimpleNamespace(planner=kind))
            steps = made.to_event()["steps"]
            rows.append({"id": task["id"], "template": task["template"], "split": task["split"], "task": task["task"],
                         **score(steps, needs(task, pages)), "fallback": made.note.startswith("fallback"),
                         "note": made.note, "plan": steps})
    finally:
        server.stop()

    def grouped(key):
        return {name: totals([r for r in rows if r[key] == name]) for name in sorted({r[key] for r in rows})}

    return {"planner": kind, "totals": totals(rows), "by_split": grouped("split"), "by_template": grouped("template"),
            "tasks": rows}


def _line(name: str, t: dict) -> str:
    risky = "-" if t["risky_accuracy"] is None else f"{t['risky_accuracy']:.2f}"
    return (f"{name:28} n={t['tasks']:<4} coverage {t['coverage']:.2f}  pass {t['pass_rate']:.2f}  risky {risky:>4}  "
            f"over-risky {t['over_risky']:<3} steps {t['steps']:.2f}/{t['needed_steps']:.2f}  fallback {t['fallback_rate']:.2f}")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Score plans against the generated tasks' proven solutions")
    parser.add_argument("--planner", choices=("rules", "model"), default="rules")
    parser.add_argument("--split", choices=("train", "heldout", "all"), default="all")
    parser.add_argument("--template")
    parser.add_argument("--show", type=int, default=0, metavar="N")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    tasks = [t for t in taskgen.load()
             if args.split in ("all", t["split"]) and args.template in (None, t["template"])]
    if not tasks:
        parser.error("no task matches")
    report = run(tasks, args.planner)
    for row in report["tasks"][:args.show]:
        print(f"\n{row['id']} [{row['split']}] {row['task']}")
        print("\n".join("  " + line for line in checklist(row["plan"])))
        print(f"  coverage {row['coverage']:.2f}  risky_ok {row['risky_ok']}  missed: {', '.join(row['missed']) or 'nothing'}")
    print(f"\nplanner: {args.planner} (steps = planned/needed items)")
    for name, t in report["by_template"].items():
        print(_line(name, t))
    print()
    for name, t in report["by_split"].items():
        print(_line(name, t))
    print(_line("overall", report["totals"]))
    if args.save:
        out = config.ROOT / "results" / f"plan_{date.today().isoformat()}_{args.planner}.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"saved {out}")


if __name__ == "__main__":
    main()
