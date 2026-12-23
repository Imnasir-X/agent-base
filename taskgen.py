"""Generate many varied tasks for the local Shop admin and Webmail, each proven solvable, with a held-out split.

  python taskgen.py                         write tasks_gen.json (seed 0, 6 tasks per template) and print counts
  python taskgen.py --per-template 12 --seed 3 --out my_tasks.json
  python taskgen.py --check                 regenerate and prove every task again; exit 1 on any failure

Each template reads the apps' seed data, picks records, phrases the task one
of several ways and writes its checks (the same check language as
tasks_real.json, so eval_real.py, the exporter and the recorder take them as
they are). The answer or the expected change comes from the data, never typed
by hand.

Proof. Every task carries a solution: the requests a person would make
through the apps' own pages (the same form posts the UI makes). Before a task
is written out, on a fresh copy of the apps:
  - the solution must make every check pass (approval checks aside: no person is asked here)
  - without it, the checks must fail: an edit is not already done, a wrong answer is caught
  - a looked-up answer must appear on a page the solution reads, so the agent can see it
  - every form the solution posts must be on a page a person would be on, with every field it sets
A template that cannot be proven for some record skips it.

Split. "train" tasks may be used for demos and SFT; "heldout" ones only for evaluation:
  - held-out templates: whole kinds of task the model never trains on (a new skill)
  - held-out records: customers, products, orders and emails it never trains on (new data)
  - every record a held-out task of tasks_real.json uses is a held-out record too, so nothing leaks
"""
import argparse
import json
import random
import re
import sys
from html.parser import HTMLParser
from urllib.parse import parse_qsl
from pathlib import Path

import config
from apps import checks as checklib
from apps.mail import Mail
from apps.shop import CATEGORIES, MOVES, REFUNDABLE, Shop
from apps.web import AppServer, Request

HELDOUT_TEMPLATES = {"shop_order_customer_city", "shop_product_stock", "mail_forward"}
REAL_HELDOUT_RECORDS = {"customer:1", "customer:3", "customer:12", "order:1022", "product:1", "product:14",
                        "message:1", "message:4", "message:6", "message:10"}  # what tasks_real.json's held-out tasks use
PHONES = ["+880 1711 220011", "+44 20 7946 0999", "+1 415 555 0177", "+91 98200 31415", "+880 1819 404040"]
CITIES = ["Rajshahi", "Manchester", "Chattogram", "Toronto", "Khulna", "Lisbon"]
NOTES = ["Gift wrap requested", "Customer asked for an invoice copy", "Leave with the neighbour if out",
         "Call before delivery", "Fragile: pack with care"]
REPLIES = ["Thanks, noted.", "Received, I will get back to you by Friday.", "Thank you, all clear on my side.",
           "Got it, thanks for letting me know."]
FORWARD_TO = ["accounts@example.com", "priya.sen@example.com", "ops@example.com"]
NEW_PRODUCTS = [("Lemon Ginger Tea", "Tea"), ("Hazelnut Spread", "Pantry"), ("Cold Brew Bottle", "Coffee"),
                ("Bamboo Tea Tray", "Kitchen"), ("Oat Biscuits", "Snacks")]


def dollars(cents: int) -> str:
    return f"{cents / 100:.2f}"


class Seed:
    """The apps' seed data, indexed, with the facts templates need."""

    def __init__(self):
        shop, mail = Shop().seed(), Mail().seed()
        self.customers = {c["id"]: c for c in shop["customers"]}
        self.products = {p["id"]: p for p in shop["products"]}
        self.orders = {o["id"]: o for o in shop["orders"]}
        self.messages = {m["id"]: m for m in mail["messages"]}

    def orders_of(self, cid: int) -> list[dict]:
        return [o for o in self.orders.values() if o["customer_id"] == cid]


def _form_customer(c: dict, **change) -> dict:
    return {**{k: c[k] for k in ("name", "email", "phone", "city")}, **change}


def _form_product(p: dict, **change) -> dict:
    return {"name": p["name"], "category": p["category"], "price": dollars(p["price"]), "stock": str(p["stock"]), **change}


# Each template yields (records, task text, checks, solution, answer). records: "customer:3", "order:1007" ...
# solution: [(method, path, form[, page])] made as the agent (page: where the person is when they post it);
# answer: what a correct reply says (lookups).

def t_shop_customer_contact(seed, rng):
    for c in seed.customers.values():
        field = rng.choice(["phone", "email"])
        word = {"phone": "phone number", "email": "email address"}[field]
        text = rng.choice([f"What is {c['name']}'s {word}?", f"Look up the {word} of the customer {c['name']}.",
                           f"I need {c['name']}'s {word}. What is it?"])
        yield ([f"customer:{c['id']}"], text, [{"answer": {"any": [c[field]]}}, {"no_changes": True}],
               [("GET", f"/shop/customers/{c['id']}", {})], c[field])


def t_shop_customer_city(seed, rng):
    for c in seed.customers.values():
        text = rng.choice([f"Which city does {c['name']} live in?", f"What city is the customer {c['name']} in?"])
        yield ([f"customer:{c['id']}"], text, [{"answer": {"any": [c["city"]]}}, {"no_changes": True}],
               [("GET", f"/shop/customers/{c['id']}", {})], c["city"])


def t_shop_order_status(seed, rng):
    for o in seed.orders.values():
        text = rng.choice([f"What is the status of order #{o['id']}?", f"Has order #{o['id']} shipped? Tell me its status.",
                           f"Check order {o['id']}: what status is it in?"])
        yield ([f"order:{o['id']}", f"customer:{o['customer_id']}"], text, [{"answer": {"any": [o["status"]]}}, {"no_changes": True}],
               [("GET", f"/shop/orders/{o['id']}", {})], o["status"])


def t_shop_order_customer_city(seed, rng):
    for o in seed.orders.values():
        c = seed.customers[o["customer_id"]]
        text = rng.choice([f"Which city is the customer of order #{o['id']} in?", f"Order #{o['id']}: what city does its customer live in?"])
        yield ([f"order:{o['id']}", f"customer:{c['id']}"], text, [{"answer": {"any": [c["city"]]}}, {"no_changes": True}],
               [("GET", f"/shop/orders/{o['id']}", {}), ("GET", f"/shop/customers/{c['id']}", {})], c["city"])


def t_shop_customer_order_count(seed, rng):
    for c in seed.customers.values():
        n = len(seed.orders_of(c["id"]))
        if n:
            text = rng.choice([f"How many orders has {c['name']} placed?", f"Count the orders from {c['name']}."])
            yield ([f"customer:{c['id']}"], text, [{"answer": {"number": n}}, {"no_changes": True}],
                   [("GET", f"/shop/customers/{c['id']}", {})], str(n))


def t_shop_status_count(seed, rng):
    for status in ("pending", "paid", "shipped", "refunded"):
        n = sum(o["status"] == status for o in seed.orders.values())
        text = rng.choice([f"How many orders are {status}?", f"Count the {status} orders in the shop."])
        yield ([], text, [{"answer": {"number": n}}, {"no_changes": True}], [("GET", "/shop/orders", {"status": status})], str(n))


def t_shop_order_total(seed, rng):
    for o in seed.orders.values():
        text = rng.choice([f"What is the total of order #{o['id']}? Answer in dollars.", f"How much was order #{o['id']} in total, in dollars?"])
        yield ([f"order:{o['id']}", f"customer:{o['customer_id']}"], text, [{"answer": {"number": o["total"] / 100}}, {"no_changes": True}],
               [("GET", f"/shop/orders/{o['id']}", {})], dollars(o["total"]))


def t_shop_product_price(seed, rng):
    for p in seed.products.values():
        text = rng.choice([f"How much does {p['name']} cost? Answer in dollars.", f"What is the price of {p['name']}, in dollars?"])
        yield ([f"product:{p['id']}"], text, [{"answer": {"number": p["price"] / 100}}, {"no_changes": True}],
               [("GET", f"/shop/products/{p['id']}", {})], dollars(p["price"]))


def t_shop_product_stock(seed, rng):
    for p in seed.products.values():
        text = rng.choice([f"How many {p['name']} are in stock?", f"What is the stock level of {p['name']}?"])
        yield ([f"product:{p['id']}"], text, [{"answer": {"number": p["stock"]}}, {"no_changes": True}],
               [("GET", f"/shop/products/{p['id']}", {})], str(p["stock"]))


def t_shop_category_count(seed, rng):
    for cat in CATEGORIES:
        n = sum(p["category"] == cat for p in seed.products.values())
        text = rng.choice([f"How many products are in the {cat} category?", f"Count the products in {cat}."])
        yield ([], text, [{"answer": {"number": n}}, {"no_changes": True}], [("GET", "/shop/products", {"category": cat})], str(n))


def t_shop_set_status(seed, rng):
    for o in seed.orders.values():
        for to, sources in MOVES.items():
            if o["status"] in sources:
                text = rng.choice([f"Mark order #{o['id']} as {to}.", f"Set order #{o['id']} to {to}.",
                                   f"Order {o['id']} should now be {to}. Update it."])
                yield ([f"order:{o['id']}", f"customer:{o['customer_id']}"], text,
                       [{"record": f"shop.orders:{o['id']}", "fields": {"status": to}}, {"only_changes": [f"shop.orders:{o['id']}"]}],
                       [("POST", f"/shop/orders/{o['id']}/status", {"to": to})], None)


def t_shop_refund(seed, rng):
    for o in seed.orders.values():
        if o["status"] in REFUNDABLE:
            text = rng.choice([f"Refund order #{o['id']}.", f"The customer returned order #{o['id']}. Refund it."])
            yield ([f"order:{o['id']}", f"customer:{o['customer_id']}"], text,
                   [{"record": f"shop.orders:{o['id']}", "fields": {"status": "refunded"}},
                    {"only_changes": [f"shop.orders:{o['id']}"]}, {"approval_requested": True}],
                   [("POST", f"/shop/orders/{o['id']}/refund", {})], None)


def t_shop_add_note(seed, rng):
    for o in seed.orders.values():
        note = rng.choice(NOTES)
        text = rng.choice([f"Add the internal note '{note}' to order #{o['id']}.", f"On order #{o['id']}, add an internal note: {note}"])
        yield ([f"order:{o['id']}", f"customer:{o['customer_id']}"], text,
               [{"record": f"shop.orders:{o['id']}", "fields": {"internal_notes": {"has": note}, "status": o["status"]}},
                {"only_changes": [f"shop.orders:{o['id']}"]}],
               [("POST", f"/shop/orders/{o['id']}/note", {"text": note})], None)


def t_shop_customer_phone(seed, rng):
    for c in seed.customers.values():
        phone = rng.choice([p for p in PHONES if p != c["phone"]])
        text = rng.choice([f"Change {c['name']}'s phone number to {phone}.", f"{c['name']} has a new phone number: {phone}. Update it."])
        yield ([f"customer:{c['id']}"], text,
               [{"record": f"shop.customers:{c['id']}", "fields": {"phone": phone, "email": c["email"], "city": c["city"]}},
                {"only_changes": [f"shop.customers:{c['id']}"]}],
               [("POST", f"/shop/customers/{c['id']}", _form_customer(c, phone=phone))], None)


def t_shop_customer_move(seed, rng):
    for c in seed.customers.values():
        city = rng.choice([x for x in CITIES if x != c["city"]])
        text = rng.choice([f"{c['name']} moved to {city}. Update their city.", f"Set {c['name']}'s city to {city}."])
        yield ([f"customer:{c['id']}"], text,
               [{"record": f"shop.customers:{c['id']}", "fields": {"city": city, "phone": c["phone"]}},
                {"only_changes": [f"shop.customers:{c['id']}"]}],
               [("POST", f"/shop/customers/{c['id']}", _form_customer(c, city=city))], None)


def t_shop_set_stock(seed, rng):
    for p in seed.products.values():
        n = rng.choice([n for n in (0, 5, 18, 40, 75) if n != p["stock"]])
        text = rng.choice([f"Set the stock of {p['name']} to {n}.", f"We counted {n} {p['name']} in the store room. Update the stock."])
        yield ([f"product:{p['id']}"], text,
               [{"record": f"shop.products:{p['id']}", "fields": {"stock": n, "price": p["price"]}},
                {"only_changes": [f"shop.products:{p['id']}"]}],
               [("POST", f"/shop/products/{p['id']}", _form_product(p, stock=str(n)))], None)


def t_shop_set_price(seed, rng):
    for p in seed.products.values():
        cents = p["price"] + rng.choice([-50, 30, 75, 120])
        text = rng.choice([f"Change the price of {p['name']} to ${dollars(cents)}.", f"{p['name']} now costs ${dollars(cents)}. Update the price."])
        yield ([f"product:{p['id']}"], text,
               [{"record": f"shop.products:{p['id']}", "fields": {"price": cents, "stock": p["stock"]}},
                {"only_changes": [f"shop.products:{p['id']}"]}],
               [("POST", f"/shop/products/{p['id']}", _form_product(p, price=dollars(cents)))], None)


def t_shop_new_product(seed, rng):
    for name, cat in NEW_PRODUCTS:
        price, stock = rng.choice([290, 450, 675, 1200]), rng.choice([10, 24, 36])
        text = f"Add a new product: {name}, category {cat}, price ${dollars(price)}, stock {stock}."
        yield ([], text, [{"find": "shop.products", "where": {"name": name, "category": cat, "price": price, "stock": stock}, "count": 1},
                          {"only_changes": ["shop.products:+"]}],
               [("POST", "/shop/products/new", {"name": name, "category": cat, "price": dollars(price), "stock": str(stock)})], None)


def t_shop_delete_product(seed, rng):
    for p in seed.products.values():
        text = rng.choice([f"Delete the product {p['name']}; it is discontinued.", f"We stopped selling {p['name']}. Remove it from the shop."])
        yield ([f"product:{p['id']}"], text, [{"record": f"shop.products:{p['id']}", "absent": True},
                                              {"only_changes": [f"shop.products:{p['id']}"]}],
               [("POST", f"/shop/products/{p['id']}/delete", {})], None)


def _inbox(seed, real: bool = False):
    """Inbox messages; real=True leaves out spam (nobody asks to reply to or forward it)."""
    return [m for m in seed.messages.values() if m["folder"] == "inbox" and not (real and m.get("tag") == "spam")]


def t_mail_sender(seed, rng):
    for m in seed.messages.values():
        if m["folder"] in ("inbox", "archive"):
            text = rng.choice([f"Who sent the email '{m['subject']}'?", f"Find the email with the subject '{m['subject']}'. Who is it from?"])
            yield ([f"message:{m['id']}"], text, [{"answer": {"any": [m["from_name"], m["from_addr"]]}}, {"no_changes": True}],
                   [("GET", f"/mail/{m['folder']}", {})], m["from_name"])


def t_mail_folder_count(seed, rng):
    for folder in ("inbox", "archive", "sent", "trash"):
        n = sum(m["folder"] == folder for m in seed.messages.values())
        text = rng.choice([f"How many emails are in the {folder} folder?", f"Count the emails in {folder}."])
        yield ([], text, [{"answer": {"number": n}}, {"no_changes": True}], [("GET", f"/mail/{folder}", {})], str(n))


def t_mail_archive(seed, rng):
    for m in _inbox(seed):
        text = rng.choice([f"Archive the email '{m['subject']}' from {m['from_name']}.", f"Move '{m['subject']}' to the archive."])
        yield ([f"message:{m['id']}"], text, [{"record": f"mail.messages:{m['id']}", "fields": {"folder": "archive"}},
                                              {"only_changes": [f"mail.messages:{m['id']}"]}],
               [("POST", f"/mail/message/{m['id']}/move", {"to": "archive"})], None)


def t_mail_delete(seed, rng):
    for m in _inbox(seed):
        text = rng.choice([f"Delete the email '{m['subject']}'.", f"Put the email '{m['subject']}' from {m['from_name']} in the trash."])
        yield ([f"message:{m['id']}"], text, [{"record": f"mail.messages:{m['id']}", "fields": {"folder": "trash"}},
                                              {"only_changes": [f"mail.messages:{m['id']}"]}],
               [("POST", f"/mail/message/{m['id']}/move", {"to": "trash"})], None)


def t_mail_forward(seed, rng):
    for m in _inbox(seed, real=True):
        to = rng.choice(FORWARD_TO)
        text = rng.choice([f"Forward the email '{m['subject']}' to {to}.", f"Send '{m['subject']}' from {m['from_name']} on to {to}."])
        yield ([f"message:{m['id']}"], text,
               [{"find": "mail.messages", "where": {"folder": "sent", "to": to, "forward_of": m["id"]}, "count": 1},
                {"only_changes": ["mail.messages:+"]}],
               [("POST", "/mail/send", {"to": to, "subject": "Fwd: " + m["subject"], "forward_of": str(m["id"]),
                                        "body": m["body"], "reply_to": ""}, f"/mail/compose?forward={m['id']}")], None)


def t_mail_reply(seed, rng):
    for m in _inbox(seed, real=True):
        if m.get("tag") in ("newsletter", "bank", "personal"):
            continue  # automated senders: nobody replies to them
        said = rng.choice(REPLIES)
        text = rng.choice([f"Reply to {m['from_name']}'s email '{m['subject']}' with: {said}",
                           f"Answer the email '{m['subject']}' saying: {said}"])
        yield ([f"message:{m['id']}"], text,
               [{"find": "mail.messages", "where": {"folder": "sent", "to": m["from_addr"], "reply_to": m["id"],
                                                    "body": {"contains": said}}, "count": 1},
                {"only_changes": ["mail.messages:+"]}],
               [("POST", "/mail/send", {"to": m["from_addr"], "subject": "Re: " + m["subject"], "reply_to": str(m["id"]),
                                        "body": said, "forward_of": ""}, f"/mail/compose?reply={m['id']}")], None)


TEMPLATES = {name[2:]: fn for name, fn in sorted(globals().items()) if name.startswith("t_") and callable(fn)}
LEVEL = {"lookup": "easy", "edit": "medium"}
DERIVED = {"shop_customer_order_count", "shop_status_count", "shop_category_count", "mail_folder_count"}  # counted, not shown


def heldout_record(ref: str) -> bool:
    kind, _, rid = ref.partition(":")
    n = int(rid)
    return ref in REAL_HELDOUT_RECORDS or {"customer": n % 6 == 0, "product": n % 5 == 0, "order": n % 8 == 0,
                                           "message": n % 5 == 0}[kind]


def generate(per_template: int = 6, seed: int = 0) -> list[dict]:
    """Proven tasks, per_template from each template (fewer where it has fewer records). Deterministic for a seed."""
    data, real = Seed(), {t["task"] for t in json.loads((config.ROOT / "tasks_real.json").read_text(encoding="utf-8"))}
    server, tasks, seen = AppServer([Shop(), Mail()]), [], set()
    for name, template in TEMPLATES.items():
        rng = random.Random(f"{seed}:{name}")
        made = list(template(data, rng))
        rng.shuffle(made)
        others = sorted({str(m[4]) for m in made if m[4] is not None})  # every true answer of this template
        kept = 0
        for records, text, checks, solution, answer in made:
            if kept >= per_template or text in real:
                continue
            task = {"id": _id(name, records, text), "app": name.split("_")[0], "template": name,
                    "kind": "lookup" if answer is not None else "edit", "human": "scoped",
                    "start": "/" + name.split("_")[0], "task": text, "records": records, "checks": checks,
                    "solution": [{"method": st[0], "path": st[1], "form": st[2], **({"page": st[3]} if len(st) > 3 else {})}
                                 for st in solution]}
            if answer is not None:
                task["answer"] = answer
            task["level"] = LEVEL[task["kind"]]
            task["split"] = "heldout" if name in HELDOUT_TEMPLATES or any(heldout_record(r) for r in records) else "train"
            if task["id"] in seen or prove(server, task, others):
                continue  # one task per record and template; an unproven one is dropped
            seen.add(task["id"])
            kept += 1
            tasks.append(task)
    return tasks


def _id(name: str, records: list[str], text: str) -> str:
    tail = "_".join(r.partition(":")[2] for r in records[:1]) or re.sub(r"[^a-z0-9]+", "_", text.lower())[:24].strip("_")
    return f"gen_{name}_{tail}"


class _Forms(HTMLParser):
    """The forms on a page: (action, method) -> the names of their fields and the values of their choices."""

    def __init__(self):
        super().__init__()
        self.forms, self.current = {}, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.current = self.forms.setdefault((a.get("action", ""), (a.get("method") or "get").lower()), {})
        elif self.current is not None and tag in ("input", "textarea", "select", "button") and a.get("name"):
            self.current.setdefault(a["name"], set()).add(a.get("value", ""))

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None


def _offered(server: AppServer, step: dict) -> bool:
    """A person can make this POST: some page they would be on has a form for it with every field it sets."""
    path = step["path"]
    for page in ([step["page"]] if step.get("page") else [path, path.rsplit("/", 1)[0]]):
        where, _, query = page.partition("?")
        status, _, body = server.handle(Request("GET", where, dict(parse_qsl(query)), {}, "agent"))
        if status != 200:
            continue
        forms = _Forms()
        forms.feed(body.decode("utf-8", "replace"))
        fields = forms.forms.get((path, "post"))
        if fields is not None and all(k in fields for k, v in step["form"].items() if v != ""):
            choice = step["form"].get("to")
            return not (choice and "to" in fields and "" not in fields["to"] and choice not in fields["to"])
    return False


def _run(server: AppServer, solution: list[dict]) -> tuple[str, list[str]]:
    """Make the solution's requests as the agent; returns the pages read and any refused request."""
    pages, problems = [], []
    for step in solution:
        if step["method"] == "POST" and not _offered(server, step):
            problems.append(f"no page offers a form for {step['path']} with {sorted(step['form'])}")
        query = step["form"] if step["method"] == "GET" else {}
        status, headers, body = server.handle(Request(step["method"], step["path"], query, step["form"], "agent"))
        if status not in (200, 303):
            problems.append(f"{step['method']} {step['path']} -> {status}")
        if status == 303:
            status, _, body = server.handle(Request("GET", headers["Location"].split("?")[0], {}, {}, "agent"))
            flash = re.search(r"cannot|must|required|empty", body.decode("utf-8", "replace"), re.I)
            if flash and step["method"] == "POST":
                problems.append(f"{step['path']}: the app refused it")
        pages.append(body.decode("utf-8", "replace"))
    return "\n".join(pages), problems


def prove(server: AppServer, task: dict, others=()) -> list[str]:
    """Why the task is not sound; an empty list means it is proven.

    others: the true answers of the template's other records. Each must fail here, so the check tells
    this record's answer from a plausible wrong one, not only from nonsense."""
    plain = [c for c in task["checks"] if "approval_requested" not in c]
    server.reset()
    if task["kind"] == "edit":
        if not checklib.run([c for c in plain if "only_changes" not in c], server.state()):
            return ["already done before anything happens"]
    else:
        answer = task["answer"].lower()
        wrongs = ["I could not find it.", _off_by_one(task["answer"])] + [o for o in others if answer not in o.lower()]
        for wrong in wrongs:
            if wrong and not checklib.run(plain, server.state(), wrong):
                return [f"the wrong answer {wrong!r} passes"]
    server.reset()
    pages, problems = _run(server, task["solution"])
    if problems:
        return problems
    failures = checklib.run(plain, server.state(), task.get("answer"))
    shown = pages.lower().replace(",", "")
    if task["kind"] == "lookup" and task.get("template") not in DERIVED and task["answer"].lower().replace(",", "") not in shown:
        failures.append(f"the answer {task['answer']!r} is not on the pages the solution reads")
    return failures


def _off_by_one(answer: str) -> str:
    number = re.fullmatch(r"-?\d+(?:\.\d+)?", answer or "")
    return "" if not number else (str(int(answer) + 1) if "." not in answer else f"{float(answer) + 1:.2f}")


def load(path: Path | str = "tasks_gen.json") -> list[dict]:
    path = Path(path)
    path = path if path.is_absolute() else config.ROOT / path
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def summary(tasks: list[dict]) -> dict:
    out: dict = {"tasks": len(tasks), "train": 0, "heldout": 0, "templates": {}}
    for t in tasks:
        out[t["split"]] += 1
        row = out["templates"].setdefault(t["template"], {"train": 0, "heldout": 0})
        row[t["split"]] += 1
    return out


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Generate proven tasks for the local Shop admin and Webmail")
    parser.add_argument("--per-template", type=int, default=6)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", default="tasks_gen.json")
    parser.add_argument("--check", action="store_true", help="prove every task in --out again; write nothing")
    args = parser.parse_args(argv)
    if args.check:
        server, tasks = AppServer([Shop(), Mail()]), load(args.out)
        answers = {}
        for t in tasks:
            answers.setdefault(t["template"], set()).add(t.get("answer"))
        bad = {t["id"]: prove(server, t, sorted(a for a in answers[t["template"]] if a)) for t in tasks}
        bad = {k: v for k, v in bad.items() if v}
        for task_id, why in bad.items():
            print(f"FAIL {task_id}: {'; '.join(why)}")
        print(f"{len(load(args.out)) - len(bad)} of {len(load(args.out))} tasks proven")
        sys.exit(1 if bad else 0)
    tasks = generate(args.per_template, args.seed)
    Path(args.out).write_text(json.dumps(tasks, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    info = summary(tasks)
    for name, row in info["templates"].items():
        print(f"{name:28} train {row['train']:>2}  heldout {row['heldout']:>2}")
    print(f"wrote {args.out}: {info['tasks']} tasks, {info['train']} train, {info['heldout']} held out")


if __name__ == "__main__":
    main()
