"""Compositional recipes: find the object, the action or question and the values in a task, then join their steps.

Which verbs, fields and buttons exist is data in site_notes.json. A recipe sees only the
task string and the start URL, never a task's checks or solution. When it is unsure
(a chain, a negation, two different actions, no object) it returns [] and the wording
fallback in plan_rules.py is used.
"""
import re

from plan_steps import NOTES, answer, app_of, fill, follow, narrow, open_list, press, reach, step

_QUOTE = re.compile(r"""(?<!\w)(['"])(.+?)\1(?!\w)""")
_BODY = re.compile(r"(?:\bsaying\b|\bthat says\b|\bwith\b(?=\s*:)|\bnote\b(?=\s*:))\s*:?\s*(.+)$", re.I)
_POLITE = re.compile(r"^(?:(?:please|kindly|can you|could you|would you|i need you to|i want you to)[, ]+)+", re.I)
_ASKS = re.compile(r"^(?:who|what|which|when|where|how|is|are|has|have|does|did|count|tell|check|look up|find)\b"
                   r"|\b(?:what|how many|how much|want to know|like to know)\b", re.I)
# chains, conditions, negations, advice and relative changes ("by $1"): a composed plan could do the wrong thing
_UNSURE = re.compile(r"\b(?:then|if|not|never|without|unless|should (?:i|we))\b|n't\b|\bby \$?\d", re.I)
_NAME = re.compile(r"\b[A-Z][a-zA-Z-]*(?: [A-Z][a-zA-Z-]*)*")
_NOT_NAMES = set("a add an and answer archive are bin can change check could count customer delete do does email find forward "
                 "from give has have how i if in is it kindly look make mark me move new on open order our please product put "
                 "refund remove reply send set show shop tell the their this update we what when where which who would".split())
_STATUS = re.compile(r"\b(pending|paid|shipped|overdue|refunded|cancelled)\b", re.I)
_FOLDER = re.compile(r"\b(inbox|archive|sent|trash)\b", re.I)
_CATEGORY = re.compile(r"\b([A-Z][a-z]+) category|category (?:of )?([A-Z][a-z]+)|[Pp]roducts (?:are )?in (?:the )?([A-Z][a-z]+)")


def has(words: str, text: str) -> bool:
    return bool(re.search(rf"\b(?:{words})\b", text, re.I))


class Task:
    """What the wording names. `bare` is the task without quoted text and message body."""

    def __init__(self, text: str):
        self.text = text.strip().replace("\u2019", "'")
        self.quotes = [m[2] for m in _QUOTE.finditer(self.text)]
        masked = _QUOTE.sub(lambda m: "Q" * len(m[0]), self.text)  # same length, so positions match
        body = _BODY.search(masked)
        self.bare = masked[:body.start(1)] if body else masked
        said = self.text[body.start(1):].strip() if body else ""
        self.body = re.sub(r"""^(['"])(.*)\1[.!]?$""", r"\2", said)
        order = re.search(r"(?:\border\s*#?|#)(\d+)\b", self.bare, re.I)
        self.order = order[1] if order else ""
        address = re.search(r"[\w.+-]+@[\w-]+\.[\w.]*\w", self.text)
        self.address = address[0] if address else ""
        self.asks = bool(_ASKS.search(_POLITE.sub("", self.bare.strip())))

    def name(self) -> str:
        """The longest run of capitalised words that are not sentence words."""
        runs = []
        for run in _NAME.findall(re.sub(r"'s\b", " ,", re.sub(r"Q{3,}", " , ", self.bare))):
            words = run.split()
            while words and words[0].lower() in _NOT_NAMES:
                words = words[1:]
            runs.append(" ".join(words))
        return max(runs, key=lambda r: len(r.split()), default="")


def subject_of(t: Task, kind: str) -> str:
    """The key of the object the task is about: an order number, a subject or a name."""
    if kind == "order":
        return t.order
    if kind == "email":
        return t.quotes[0] if t.quotes else ""
    return (t.quotes[0] if t.quotes else "") or t.name()


def question(t: Task, app: str, site: dict) -> list[dict]:
    counting = has("how many|count", t.bare)
    if app == "/mail":
        folder = _FOLDER.search(t.bare)
        if counting and folder:
            name = folder[1].capitalize()
            return [step(f"Open the {name} folder", {"url_contains": f"/mail/{name.lower()}"}), answer(t.text, name)]
        return [*reach("email", t.quotes[0]), answer(t.text, t.quotes[0])] if t.quotes else []
    status, category = _STATUS.search(t.bare), _CATEGORY.search(t.bare)
    if t.order:
        linked = [step("Follow the customer link on the order page", {"url_contains": "/shop/customers/"})]
        return [*reach("order", t.order), *(linked if has("customer|who", t.bare) else []), answer(t.text, t.order)]
    if counting and category:
        name = next(g for g in category.groups() if g)
        return [open_list("Products"), narrow("Category", name, "category"), answer(t.text, name)]
    if counting and status and has("orders", t.bare):
        return [open_list("Orders"), narrow("Status", status[1].capitalize(), "status"), answer(t.text, "orders")]
    spec = next((spec for spec in site["fields"].values() if has(spec["words"], t.bare)), {})
    kind = spec.get("on") or ("product" if has("product", t.bare) else "customer")
    key = subject_of(t, kind)
    if not key:
        return [open_list("Orders"), answer(t.text, "orders")] if counting and has("orders", t.bare) else []
    return [*reach(kind, key, opened=spec.get("page", False)), answer(t.text, key)]


def create(t: Task, spec: dict) -> list[dict]:
    named = re.search(r"(?:product:|called|named) ([^,.;]+)", t.text, re.I)
    values = {"name": t.quotes[0] if t.quotes else named[1].strip() if named else ""}
    for field, pattern in (("category", r"category:? (\w+)"), ("price", r"\$ ?(\d+(?:\.\d+)?)"), ("stock", r"stock:? (\d+)")):
        found = re.search(pattern, t.text, re.I)
        values[field] = found[1] if found else ""
    if not values["name"]:
        return []
    return [open_list(spec["open"]), follow(spec["link"]),
            *(fill(f.capitalize(), values[f]) for f in spec["fields"] if values[f]), press(spec["press"])]


def act(t: Task, verb: dict) -> list[dict]:
    key = subject_of(t, verb["on"])
    if not key:
        return []
    steps = reach(verb["on"], key)
    for kind, label, *source in verb["do"]:
        if kind == "fill":
            value = t.address if source[0] == "address" else t.body or (t.quotes[0] if verb["on"] != "email" and t.quotes else "")
            if not value:
                return []
            steps.append(fill(label, value))
        else:
            steps.append(press(label) if kind == "press" else follow(label))
    return steps


def edit(t: Task, site: dict) -> list[dict]:
    """Change one field of a customer or product and save."""
    for spec in site["fields"].values():
        if "value" not in spec or not has(spec["words"], t.bare):
            continue
        value = re.search(spec["value"], t.bare)
        key = subject_of(t, spec["on"])
        if value and key and value[1] != key:
            return [*reach(spec["on"], key), fill(spec["label"], value[1]), press(site["save"][spec["on"]])]
    return []


def steps_for(task: str, url: str) -> list[dict]:
    """The composed steps for this task on this app, or [] when the wording is not understood."""
    app = app_of(url)
    t = Task(task or "")
    if not app or _UNSURE.search(t.bare) or len(set(re.findall(r"#?\b(\d{4,})\b", t.bare.split("+")[0]))) > 1:
        return []
    site = NOTES[app]
    if t.asks:
        return question(t, app, site)
    if "create" in site and has(site["create"]["words"], t.bare):
        return create(t, site["create"])
    verbs = [v for v in site["verbs"] if has(v["words"], t.bare)]
    if len(verbs) == 1:
        return act(t, verbs[0])
    return edit(t, site) if not verbs and "fields" in site else []
