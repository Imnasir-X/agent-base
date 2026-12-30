"""Webmail pages as plain HTML. Replace this module to restyle the app; mail.py stays."""
from apps.html import area, button, choose, esc, field, form, link, page, search, table

NAMES = {"inbox": "Inbox", "archive": "Archive", "sent": "Sent", "trash": "Trash"}


def render(name: str, data: dict, flash: str = "", path: str = "") -> str:
    unread = data.pop("unread")
    data.pop("folders")
    nav = [(f"/mail/{f}", NAMES[f] + (f" ({unread[f]} unread)" if unread[f] else "")) for f in NAMES]
    nav.append(("/mail/compose", "Compose"))
    title, body = globals()["_" + name](**data)
    return page("Webmail", title, nav, body, flash)


def _folder(name, messages, q):
    rows = []
    for m in messages:
        who = m["to"] if name == "sent" else f"{m['from_name']} <{m['from_addr']}>"
        subject = link(f"/mail/message/{m['id']}", m["subject"])
        if not m["read"]:
            subject = f'<span class="unread">{subject} (unread)</span>'
        rows.append([esc(who), subject, esc(m["date"])])
    head = "To" if name == "sent" else "From"
    return NAMES[name], search(f"/mail/{name}", f"Search {NAMES[name]}", "q", q) + table([head, "Subject", "Date"], rows)


def _message(message):
    m = message
    meta = (f"<p><strong>From:</strong> {esc(m['from_name'])} &lt;{esc(m['from_addr'])}&gt;<br>"
            f"<strong>To:</strong> {esc(m['to'])}<br><strong>Date:</strong> {esc(m['date'])}<br>"
            f"<strong>Folder:</strong> {esc(NAMES[m['folder']])}</p>")
    body = f'<div class="note">{esc(m["body"])}</div>'
    if m.get("attached"):
        body += f"<p><strong>Attachment:</strong> {esc(m['attached'])}</p>"
    acts = [link(f"/mail/compose?reply={m['id']}", "Reply"), link(f"/mail/compose?forward={m['id']}", "Forward")]
    if m["folder"] != "archive":
        acts.append(button(f"/mail/message/{m['id']}/move", "Archive", {"to": "archive"}))
    if m["folder"] != "trash":
        acts.append(button(f"/mail/message/{m['id']}/move", "Delete", {"to": "trash"}))
    targets = [(f, NAMES[f]) for f in NAMES if f not in ("sent", m["folder"])]
    mover = form(f"/mail/message/{m['id']}/move", choose("Move to folder", "to", targets), "Move")
    return m["subject"], meta + body + "<p>" + " ".join(acts) + "</p>" + mover


def _compose(values, error):
    err = f'<p role="alert">{esc(error)}</p>' if error else ""
    inner = field("To", "to", values.get("to", "")) + field("Subject", "subject", values.get("subject", "")) + area("Message", "body", values.get("body", ""))
    hidden = {key: values[key] for key in ("forward_of", "reply_to") if values.get(key)}
    inner += field("Attach a file", "file", kind="file")
    return "Compose", err + form("/mail/send", inner, "Send", hidden=hidden, files=True)
