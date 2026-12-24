"""Act: carry out an accepted (or automatic) suggestion.

Two executors:
  api_execute  changes the store directly, audited with actor "agent". Used by
               the simulation and when the app offers the action as a tool.
  gui_task     the same action as a task for the reactive GUI agent (the
               turn loop with safety, approvals and verification); run it with
               eval_real.run_task. Accepting a suggestion is the person's
               approval for that one commit, so the run uses the "scoped" person.
Both re-check the item first: a suggestion is bound to the item as it was when
it was made (still in the inbox, order still in the same status), like an
approval is bound to its page.
"""
from urllib.parse import urlencode

from apps.shop import MOVES

FOLDER = {"archive": "archive", "delete": "trash"}


def reminder(tables: dict, s) -> dict:
    """The short mail a "remind" card sends: to whom the person forwarded, about what."""
    subject = tables["mail"]["messages"][int(s.item.partition(":")[2])]["subject"]
    return {"to": s.params["to"], "subject": "Reminder: Fwd: " + subject,
            "body": f"Hello,\n\nA reminder about the email I forwarded to you: \"{subject}\".\n\nThank you."}


def still_valid(tables: dict, s) -> bool:
    app, _, rid = s.item.partition(":")
    if app == "mail":
        message = tables["mail"]["messages"].get(int(rid))
        kept = ("inbox", "archive") if s.verb == "remind" else ("inbox",)  # filed away is still waited for
        return bool(message) and message["folder"] in kept
    order = tables["shop"]["orders"].get(int(rid))
    return bool(order) and order["status"] in MOVES.get(s.params.get("to", ""), ())


def achieved(tables: dict, s) -> bool:
    """The suggestion's action has taken effect, read from the data (whoever or whatever claims to have done it)."""
    app, _, rid = s.item.partition(":")
    if app == "mail":
        messages = tables["mail"]["messages"]
        if s.verb == "remind":
            mail = reminder(tables, s)
            return any(m["folder"] == "sent" and m["subject"] == mail["subject"] and mail["to"] in m["to"] for m in messages.values())
        if s.verb in FOLDER:
            return (messages.get(int(rid)) or {}).get("folder") == FOLDER[s.verb]
        if s.verb == "forward":
            return any(m["folder"] == "sent" and m.get("forward_of") == int(rid) and s.params.get("to", "") in m["to"]
                       for m in messages.values())
        return False
    return (tables["shop"]["orders"].get(int(rid)) or {}).get("status") == s.params.get("to")


def api_execute(store, s, actor: str = "agent") -> bool:
    if not still_valid(store.tables, s):
        return False
    app, _, rid = s.item.partition(":")
    ctx = store.act_as(app, actor)
    if s.verb in FOLDER:
        ctx.change("messages", int(rid), folder=FOLDER[s.verb])
    elif s.verb == "forward":
        src = ctx.get("messages", int(rid))
        body = (f"---------- Forwarded message ----------\nFrom: {src['from_name']} <{src['from_addr']}>\n"
                f"Date: {src['date']}\nSubject: {src['subject']}\n\n{src['body']}")
        ctx.insert("messages", {"folder": "sent", "from_name": "Sam Reyes", "from_addr": src["to"], "to": s.params["to"],
                                "subject": "Fwd: " + src["subject"], "date": ctx.now, "read": True, "tag": "",
                                "body": body, "forward_of": src["id"]})
    elif s.verb == "remind":
        src = ctx.get("messages", int(rid))
        ctx.insert("messages", {**reminder(store.tables, s), "folder": "sent", "from_name": "Sam Reyes", "from_addr": src["to"],
                                "date": ctx.now, "read": True, "tag": ""})
    elif s.verb == "reply":
        src = ctx.get("messages", int(rid))
        ctx.insert("messages", {"folder": "sent", "from_name": "Sam Reyes", "from_addr": src["to"], "to": src["from_addr"],
                                "subject": "Re: " + src["subject"], "date": ctx.now, "read": True, "tag": "",
                                "body": s.params.get("body", "Thanks, will get back to you."), "reply_to": src["id"]})
    elif s.verb == "set_status":
        ctx.change("orders", int(rid), status=s.params["to"])
    else:
        return False
    return True


def gui_task(tables: dict, s) -> dict:
    """A task for the reactive GUI agent that does what the suggestion says."""
    app, _, rid = s.item.partition(":")
    if s.verb == "remind":
        mail = reminder(tables, s)
        text, start = f"Send the reminder \"{mail['subject']}\" to {mail['to']}.", "/mail/compose?" + urlencode(mail)
    elif app == "mail":
        m = tables["mail"]["messages"][int(rid)]
        what = f"the email \"{m['subject']}\" from {m['from_name']}"
        text = {"archive": f"Archive {what}.", "delete": f"Delete {what}.",
                "forward": f"Forward {what} to {s.params.get('to')}."}[s.verb]
        start = f"/mail/message/{rid}"
    else:
        text, start = f"Mark order #{rid} as {s.params['to']}.", f"/shop/orders/{rid}"
    return {"id": f"proactive_{s.id}", "app": app, "level": "medium", "kind": "proactive", "split": "dev",
            "human": "scoped", "start": start, "task": text, "checks": []}
