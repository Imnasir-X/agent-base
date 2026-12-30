"""A tiny local web-app framework for realistic eval tasks. Standard library only.

Three layers, kept apart so the pages can be replaced by a real frontend later
without touching data, tasks or checks:
  Store     the data: one dict of tables per app, seeded, with an audit log of
            every change a person (or the agent) makes through the app
  App       routes: (method, path pattern, handler). A handler reads the
            request, changes the store through Ctx, and returns either a
            redirect or view data (or Json, for an app's API); it never builds HTML
  views     each app's *_views.py turns view data into plain semantic HTML
            (labelled fields, real buttons and links, tables)

Every audit entry names its actor: "user" (a person in the browser), "agent" (a
browser or tool that sends X-Actor: agent) or "world" (mail and orders arriving
from outside, through Store.world). The store keeps a clock ("YYYY-MM-DD HH:MM")
that a simulation may move forward; apps stamp new records with it.

AppServer serves every app under /<app>/ on 127.0.0.1 and adds two control
endpoints for the eval runner, both needing the X-Control-Token header:
  GET  /__control/state   tables and audit log as JSON
  POST /__control/reset   reseed every app and clear the audit log
The runner, in the same process, may call server.state() and server.reset().
"""
import copy
import json
import re
import secrets
import threading
from dataclasses import dataclass, field
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

QUIET_FIELDS = {("mail", "messages", "read"), ("social", "threads", "unread")}  # opening a message is not a change worth auditing
START_CLOCK = "2026-12-01 09:00"
ACTORS = ("user", "agent", "world")


@dataclass
class Request:
    method: str
    path: str
    query: dict
    form: dict
    actor: str = "user"
    headers: dict = field(default_factory=dict)  # names in lower case
    files: dict = field(default_factory=dict)  # field name -> (file name, bytes), from a multipart form
    json: object = None  # the parsed body of an application/json POST; None if absent or not JSON


@dataclass
class Redirect:
    location: str
    flash: str = ""


@dataclass
class View:
    name: str
    data: dict = field(default_factory=dict)
    status: int = 200


@dataclass
class Json:
    """A handler's answer for an API route: sent as application/json, never rendered."""
    data: object
    status: int = 200


@dataclass
class Download:
    """A handler's answer that the browser saves as a file."""
    name: str
    body: bytes
    kind: str = "text/csv"


class Store:
    def __init__(self, apps: list):
        self.apps = {app.name: app for app in apps}
        self.lock = threading.RLock()
        self.reset()

    def reset(self) -> None:
        with self.lock:
            self.tables = {name: _index(app.seed()) for name, app in self.apps.items()}
            self.audit: list[dict] = []
            self.flash: dict[str, str] = {}
            self.clock = START_CLOCK

    def state(self) -> dict:
        with self.lock:
            tables = {app: {table: list(rows.values()) for table, rows in data.items()}
                      for app, data in self.tables.items()}
            return copy.deepcopy({"tables": tables, "audit": self.audit, "clock": self.clock})

    def log(self, app, table, rid, action, changes, actor="user") -> None:
        self.audit.append({"seq": len(self.audit) + 1, "app": app, "table": table, "id": rid, "action": action,
                           "changes": copy.deepcopy(changes), "actor": actor, "at": self.clock})

    def world(self, app: str) -> "Ctx":
        """A Ctx for events from outside (new mail, new orders): audited with actor "world"."""
        return Ctx(self, app, Request("WORLD", "", {}, {}, "world"))

    def act_as(self, app: str, actor: str = "agent") -> "Ctx":
        """A Ctx for a tool acting without the browser (the proactive agent's API executor)."""
        return Ctx(self, app, Request("TOOL", "", {}, {}, actor))


def _index(seed: dict) -> dict:
    return {table: {row["id"]: dict(row) for row in rows} for table, rows in seed.items()}


class Ctx:
    """What a handler may touch: its own app's tables, the request, and a flash message."""

    def __init__(self, store: Store, app: str, request: Request):
        self.store, self.app, self.request = store, app, request
        self.query, self.form, self.actor = request.query, request.form, request.actor

    @property
    def now(self) -> str:
        return self.store.clock

    def rows(self, table: str) -> list[dict]:
        return [dict(row) for row in self.store.tables[self.app][table].values()]

    def get(self, table: str, rid) -> dict | None:
        row = self.store.tables[self.app][table].get(_id(rid))
        return dict(row) if row else None

    def change(self, table: str, rid, **fields) -> dict:
        row = self.store.tables[self.app][table][_id(rid)]
        diff = {key: [row.get(key), value] for key, value in fields.items() if row.get(key) != value}
        row.update(fields)
        loud = {key: pair for key, pair in diff.items() if (self.app, table, key) not in QUIET_FIELDS}
        if loud:
            self.store.log(self.app, table, row["id"], "update", loud, self.actor)
        return dict(row)

    def insert(self, table: str, record: dict) -> int:
        rows = self.store.tables[self.app][table]
        rid = max(rows, default=0) + 1
        rows[rid] = {**record, "id": rid}
        self.store.log(self.app, table, rid, "insert", rows[rid], self.actor)
        return rid

    def delete(self, table: str, rid) -> None:
        old = self.store.tables[self.app][table].pop(_id(rid))
        self.store.log(self.app, table, old["id"], "delete", old, self.actor)


def _id(rid):
    try:
        return int(rid)
    except (TypeError, ValueError):
        return rid


class App:
    """Subclass: set name and title, implement seed(), list routes as (method, pattern, handler)."""

    name = ""
    title = ""
    routes: list = []
    views = None  # the module that renders this app's View names to HTML

    def seed(self) -> dict:
        raise NotImplementedError

    def before(self, ctx) -> None:
        """Runs before every routed request: for changes that are due by the store clock."""

    def match(self, method: str, path: str):
        for verb, pattern, handler in self.routes:
            found = re.fullmatch(pattern, path)
            if verb == method and found:
                return handler, found.groupdict()
        return None, {}


def with_flash(location: str, flash: str) -> Redirect:
    return Redirect(location, flash)


def url_with(path: str, **params) -> str:
    pairs = [f"{key}={quote(str(value))}" for key, value in params.items() if value not in (None, "")]
    return path + ("?" + "&".join(pairs) if pairs else "")


class AppServer:
    def __init__(self, apps: list, port: int = 0):
        self.store = Store(apps)
        self.token = secrets.token_hex(16)
        handler = type("Handler", (_Handler,), {"server_ref": self})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> "AppServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def reset(self) -> None:
        self.store.reset()

    def state(self) -> dict:
        return self.store.state()

    def url(self, path: str) -> str:
        return self.base + path

    def handle(self, request: Request) -> tuple[int, dict, bytes]:
        parts = request.path.strip("/").split("/", 1)
        app = self.store.apps.get(parts[0])
        if not app:
            return _html(404, _plain("Not found", "No such app."))
        handler, args = app.match(request.method, request.path)
        if not handler:
            return _html(404, _plain("Not found", "No such page."))
        with self.store.lock:
            ctx = Ctx(self.store, app.name, request)
            try:
                app.before(ctx)
                result = handler(ctx, **args)
            except KeyError:
                return _html(404, _plain("Not found", "That record does not exist."))
            if isinstance(result, Redirect):
                if result.flash:
                    self.store.flash[app.name] = result.flash
                return 303, {"Location": result.location}, b""
            if isinstance(result, Json):
                body = json.dumps(result.data, ensure_ascii=False).encode("utf-8")
                return result.status, {"Content-Type": "application/json"}, body
            if isinstance(result, Download):
                return 200, {"Content-Type": result.kind, "Content-Disposition": f'attachment; filename="{result.name}"'}, result.body
            flash = self.store.flash.pop(app.name, "")
        body = app.views.render(result.name, result.data, flash=flash, path=request.path)
        return _html(result.status, body)


def _plain(title: str, text: str) -> str:
    return f"<!DOCTYPE html><html><head><title>{title}</title></head><body><h1>{title}</h1><p>{text}</p></body></html>"


def _html(status: int, body: str) -> tuple[int, dict, bytes]:
    return status, {"Content-Type": "text/html; charset=utf-8"}, body.encode("utf-8")


class _Handler(BaseHTTPRequestHandler):
    server_ref: AppServer = None

    def log_message(self, fmt, *args):
        return

    def _send(self, status: int, headers: dict, body: bytes) -> None:
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _control(self, method: str, path: str) -> bool:
        if not path.startswith("/__control/"):
            return False
        server = self.server_ref
        if not secrets.compare_digest(self.headers.get("X-Control-Token", ""), server.token):
            self._send(403, {"Content-Type": "text/plain"}, b"forbidden")
        elif method == "GET" and path == "/__control/state":
            self._send(200, {"Content-Type": "application/json"}, json.dumps(server.state()).encode())
        elif method == "POST" and path == "/__control/reset":
            server.reset()
            self._send(200, {"Content-Type": "application/json"}, b'{"ok": true}')
        else:
            self._send(404, {"Content-Type": "text/plain"}, b"not found")
        return True

    def _serve(self, method: str) -> None:
        parsed = urlparse(self.path)
        if self._control(method, parsed.path):
            return
        form, payload, files = {}, None, {}
        if method == "POST":
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            if self.headers.get_content_type() == "application/json":
                payload = _json_body(raw)
            elif self.headers.get_content_type() == "multipart/form-data":
                form, files = _multipart(self.headers["Content-Type"], raw)
            else:
                form = _flat(parse_qs(raw.decode("utf-8"), keep_blank_values=True))
        actor = "agent" if self.headers.get("X-Actor", "") == "agent" else "user"  # "world" never comes over HTTP
        request = Request(method, parsed.path.rstrip("/") or "/", _flat(parse_qs(parsed.query)), form, actor,
                          {key.lower(): value for key, value in self.headers.items()}, files, payload)
        self._send(*self.server_ref.handle(request))

    def do_GET(self):
        self._serve("GET")

    def do_POST(self):
        self._serve("POST")


def _json_body(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return None


def _multipart(kind: str, raw: bytes) -> tuple[dict, dict]:
    form, files = {}, {}
    for part in BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + kind.encode() + b"\r\n\r\n" + raw).iter_parts():
        name, data = part.get_param("name", header="content-disposition"), part.get_payload(decode=True) or b""
        if part.get_filename():
            files[name] = (part.get_filename(), data)
        elif part.get_param("filename", header="content-disposition") is None:  # an empty file field sends filename=""
            form[name] = data.decode("utf-8")
    return form, files


def _flat(parsed: dict) -> dict:
    return {key: values[-1] if len(values) == 1 else values for key, values in parsed.items()}
