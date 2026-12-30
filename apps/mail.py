"""Webmail: folders, read, reply, forward, compose and send, archive, move, delete.

Routes and rules only; mail_views.py renders. Sending inserts a message into
"sent" (nothing leaves the machine). Delete moves to trash. Opening a message
marks it read, which the audit log leaves out (web.QUIET_FIELDS).
"""
from apps import mail_seed, mail_views
from apps.web import App, Redirect, View

FOLDERS = ("inbox", "archive", "sent", "trash")


def _unread(ctx) -> dict:
    rows = ctx.rows("messages")
    return {folder: sum(1 for m in rows if m["folder"] == folder and not m["read"]) for folder in FOLDERS}


def _base(ctx) -> dict:
    return {"unread": _unread(ctx), "folders": FOLDERS}


def home(ctx):
    return Redirect("/mail/inbox")


def folder(ctx, name):
    query = ctx.query.get("q", "").strip().lower()
    rows = [m for m in ctx.rows("messages") if m["folder"] == name]
    if query:
        rows = [m for m in rows if any(query in str(m[k]).lower() for k in ("subject", "from_name", "from_addr", "to", "body"))]
    rows.sort(key=lambda m: m["date"], reverse=True)
    return View("folder", {**_base(ctx), "name": name, "messages": rows, "q": ctx.query.get("q", "")})


def message(ctx, mid):
    row = ctx.get("messages", mid)
    if not row:
        raise KeyError(mid)
    if not row["read"]:
        row = ctx.change("messages", mid, read=True)
    return View("message", {**_base(ctx), "message": row})


def move(ctx, mid):
    row, to = ctx.get("messages", mid), ctx.form.get("to", "")
    if not row:
        raise KeyError(mid)
    if to not in FOLDERS or to == "sent":
        return Redirect(f"/mail/message/{mid}", "Choose a folder to move the message to.")
    back = row["folder"]
    ctx.change("messages", mid, folder=to)
    verb = {"archive": "archived", "trash": "moved to trash", "inbox": "moved to inbox"}[to]
    return Redirect(f"/mail/{back}", f"Message \"{row['subject']}\" {verb}.")


def _quote(row) -> str:
    return "\n".join("> " + line for line in row["body"].splitlines())


def compose(ctx, error="", values=None):
    values = dict(values or {key: ctx.query.get(key, "") for key in ("to", "subject", "body")})
    if not values.get("subject") and not values.get("body"):
        if ctx.query.get("reply") and ctx.get("messages", ctx.query["reply"]):
            src = ctx.get("messages", ctx.query["reply"])
            values = {"to": src["from_addr"], "subject": "Re: " + src["subject"], "reply_to": src["id"],
                      "body": f"\n\nOn {src['date']}, {src['from_name']} wrote:\n{_quote(src)}"}
        elif ctx.query.get("forward") and ctx.get("messages", ctx.query["forward"]):
            src = ctx.get("messages", ctx.query["forward"])
            values = {"to": values.get("to", ""), "subject": "Fwd: " + src["subject"], "forward_of": src["id"],
                      "body": (f"\n\n---------- Forwarded message ----------\nFrom: {src['from_name']} <{src['from_addr']}>\n"
                               f"Date: {src['date']}\nSubject: {src['subject']}\n\n{src['body']}")}
    return View("compose", {**_base(ctx), "values": values, "error": error}, 400 if error else 200)


def deliver(ctx, message: dict) -> int:
    """Mail arriving from outside (ctx is Store.world("mail")): lands unread in the inbox."""
    return ctx.insert("messages", {"folder": "inbox", "to": mail_seed.ME, "date": ctx.now, "read": False, "tag": "", **message})


def send(ctx):
    values = {key: str(ctx.form.get(key, "")).strip() for key in ("to", "subject", "body", "forward_of", "reply_to")}
    recipients = [part.strip() for part in values["to"].replace(";", ",").split(",") if part.strip()]
    if not recipients or not all("@" in r and " " not in r for r in recipients):
        return compose(ctx, "Enter at least one valid recipient address.", values)
    if not values["subject"]:
        return compose(ctx, "The subject is empty.", values)
    links = {key: int(values[key]) for key in ("forward_of", "reply_to") if values[key].isdigit()}  # like In-Reply-To
    if ctx.request.files.get("file"):
        name, data = ctx.request.files["file"]
        links["attached"] = f"{name} ({max(1, round(len(data) / 1024))} KB)"
    ctx.insert("messages", {"folder": "sent", "from_name": "Sam Reyes", "from_addr": mail_seed.ME, "to": ", ".join(recipients),
                            "subject": values["subject"], "date": ctx.now, "read": True, "tag": "", "body": values["body"], **links})
    return Redirect("/mail/inbox", "Message sent.")


class Mail(App):
    name = "mail"
    title = "Webmail"
    views = mail_views
    routes = [
        ("GET", r"/mail", home),
        ("GET", r"/mail/(?P<name>inbox|archive|sent|trash)", folder),
        ("GET", r"/mail/message/(?P<mid>\d+)", message),
        ("POST", r"/mail/message/(?P<mid>\d+)/move", move),
        ("GET", r"/mail/compose", compose),
        ("POST", r"/mail/send", send),
    ]

    def seed(self) -> dict:
        return mail_seed.seed()
