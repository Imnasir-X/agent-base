"""Plain semantic HTML pieces shared by the app views. No styling framework, no scripts.

Every input has a <label for>, every action is a real <button> in a <form>
or a real <a href>, so the agent's element list reads them by name. A
frontend can replace the *_views.py modules that use these helpers.
"""
from html import escape


def esc(value) -> str:
    return escape("" if value is None else str(value), quote=True)


STYLE = """
body { font-family: system-ui, sans-serif; margin: 0; color: #1d2330; background: #f6f7f9; }
header { background: #1d2330; color: #fff; padding: 10px 24px; display: flex; gap: 24px; align-items: center; }
header a { color: #dfe6f2; text-decoration: none; } header strong { font-size: 18px; }
main { padding: 18px 24px; max-width: 1040px; }
table { border-collapse: collapse; width: 100%; background: #fff; margin: 8px 0 16px; }
th, td { border-bottom: 1px solid #e3e6ea; padding: 6px 8px; text-align: left; font-size: 14px; }
form.inline { display: inline; } button { padding: 5px 12px; margin: 2px 4px 2px 0; cursor: pointer; }
label { display: block; margin-top: 8px; font-size: 13px; } input, select, textarea { padding: 5px; min-width: 260px; }
textarea { width: 520px; height: 120px; } .flash { background: #e5f4e8; border: 1px solid #a7d7b1; padding: 8px; }
.note { background: #fff8e1; border: 1px solid #f0d98a; padding: 8px; white-space: pre-wrap; }
.muted { color: #69707d; font-size: 13px; } nav.pager a { margin-right: 10px; } .unread { font-weight: 600; }
"""


def page(app_title: str, title: str, nav: list[tuple[str, str]], body: str, flash: str = "") -> str:
    links = "".join(f'<a href="{esc(href)}">{esc(text)}</a>' for href, text in nav)
    note = f'<p class="flash" role="status">{esc(flash)}</p>' if flash else ""
    return (f"<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{esc(title)} - {esc(app_title)}</title>"
            f"<style>{STYLE}</style></head><body><header><strong>{esc(app_title)}</strong>"
            f"<nav>{links}</nav></header><main><h1>{esc(title)}</h1>{note}{body}</main></body></html>")


def link(href: str, text: str) -> str:
    return f'<a href="{esc(href)}">{esc(text)}</a>'


def table(headers: list[str], rows: list[list[str]], caption: str = "") -> str:
    """Cells are HTML already (escape text with esc, or build with link)."""
    head = "".join(f"<th scope=\"col\">{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    cap = f"<caption>{esc(caption)}</caption>" if caption else ""
    if not rows:
        body = f'<tr><td colspan="{len(headers)}">Nothing to show.</td></tr>'
    return f"<table>{cap}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def field(label: str, name: str, value="", kind: str = "text", fid: str = "") -> str:
    fid = fid or f"f-{name}"
    return f'<label for="{esc(fid)}">{esc(label)}</label><input id="{esc(fid)}" name="{esc(name)}" type="{esc(kind)}" value="{esc(value)}">'


def area(label: str, name: str, value="", fid: str = "") -> str:
    fid = fid or f"f-{name}"
    return f'<label for="{esc(fid)}">{esc(label)}</label><textarea id="{esc(fid)}" name="{esc(name)}">{esc(value)}</textarea>'


def choose(label: str, name: str, options: list, value="", fid: str = "") -> str:
    """options: values, or (value, text) pairs."""
    fid = fid or f"f-{name}"
    opts = []
    for opt in options:
        val, text = opt if isinstance(opt, tuple) else (opt, opt)
        chosen = " selected" if str(val) == str(value) else ""
        opts.append(f'<option value="{esc(val)}"{chosen}>{esc(text)}</option>')
    return f'<label for="{esc(fid)}">{esc(label)}</label><select id="{esc(fid)}" name="{esc(name)}">{"".join(opts)}</select>'


def form(action: str, inner: str, submit: str, method: str = "post", hidden: dict | None = None, files: bool = False) -> str:
    extra = "".join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">' for k, v in (hidden or {}).items())
    kind = ' enctype="multipart/form-data"' if files else ""
    return f'<form method="{method}" action="{esc(action)}"{kind}>{extra}{inner}<p><button type="submit">{esc(submit)}</button></p></form>'


def button(action: str, text: str, hidden: dict | None = None) -> str:
    """One POST button: the usual shape of a commit in an admin page."""
    extra = "".join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">' for k, v in (hidden or {}).items())
    return f'<form class="inline" method="post" action="{esc(action)}">{extra}<button type="submit">{esc(text)}</button></form>'


def search(action: str, label: str, name: str, value="", extra: str = "", submit: str = "Search") -> str:
    return form(action, field(label, name, value) + extra, submit, method="get")


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"
