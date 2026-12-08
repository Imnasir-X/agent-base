"""SQLite-backed local admin app used by the long-task benchmark."""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from agent_base import config

ROOT = config.ROOT
PAGE_SIZE = 5


@contextmanager
def connection(path):
    db = sqlite3.connect(path, timeout=10)
    try:
        with db:
            yield db
    finally:
        db.close()


def seed_users():
    return [
        {"name": f"Seed User {index:02}", "email": f"seed{index:02}@example.test",
         "role": "Member", "active": 1}
        for index in range(1, 31)
    ]


def seed_products():
    return [
        {"sku": f"SKU-{index:04}", "name": f"Product {index:02}",
         "stock": index * 3, "price_cents": 1000 + index * 25}
        for index in range(1, 31)
    ]


def initialize(path, scenario=None):
    with connection(path) as db:
        db.executescript("""
            DROP TABLE IF EXISTS users;
            DROP TABLE IF EXISTS products;
            DROP TABLE IF EXISTS events;
            DROP TABLE IF EXISTS settings;
            CREATE TABLE users(
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                role TEXT NOT NULL, active INTEGER NOT NULL
            );
            CREATE TABLE products(
                sku TEXT PRIMARY KEY, name TEXT NOT NULL, stock INTEGER NOT NULL,
                price_cents INTEGER NOT NULL
            );
            CREATE TABLE events(
                id INTEGER PRIMARY KEY, kind TEXT NOT NULL, entity_key TEXT NOT NULL,
                outcome TEXT NOT NULL, detail TEXT NOT NULL
            );
            CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        db.executemany(
            "INSERT INTO users(name,email,role,active) VALUES(:name,:email,:role,:active)",
            seed_users(),
        )
        db.executemany(
            "INSERT INTO products(sku,name,stock,price_cents) VALUES(:sku,:name,:stock,:price_cents)",
            seed_products(),
        )
        values = {
            "scenario": json.dumps(scenario or {}),
            "save_attempts": "0",
            "successful_mutations": "0",
            "session_expired": "0",
        }
        db.executemany("INSERT INTO settings(key,value) VALUES(?,?)", values.items())


def _setting(db, key):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def _event(db, kind, key, outcome, detail=""):
    db.execute(
        "INSERT INTO events(kind,entity_key,outcome,detail) VALUES(?,?,?,?)",
        (kind, key, outcome, detail),
    )


def _mutated(db):
    count = int(_setting(db, "successful_mutations") or 0) + 1
    db.execute("UPDATE settings SET value=? WHERE key='successful_mutations'", (str(count),))
    scenario = json.loads(_setting(db, "scenario") or "{}")
    expire_after = int(scenario.get("expire_after_mutations") or 0)
    if expire_after and count >= expire_after:
        db.execute("UPDATE settings SET value='1' WHERE key='session_expired'")


def _page(query, table, column, page):
    pattern = f"%{query}%"
    count = table.execute(
        f"SELECT COUNT(*) FROM {column[0]} WHERE {column[1]} LIKE ? OR {column[2]} LIKE ?",
        (pattern, pattern),
    ).fetchone()[0]
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(1, page), pages)
    rows = table.execute(
        f"SELECT * FROM {column[0]} WHERE {column[1]} LIKE ? OR {column[2]} LIKE ? "
        f"ORDER BY {column[3]} LIMIT ? OFFSET ?",
        (pattern, pattern, PAGE_SIZE, (page - 1) * PAGE_SIZE),
    ).fetchall()
    return [dict(row) for row in rows], count, pages, page


def handler_for(database):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            del fmt, args
            return

        def _json(self, status, value):
            body = json.dumps(value).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            size = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(size).decode("utf-8"))

        def _expired(self, db):
            return _setting(db, "session_expired") == "1"

        def _protected(self, db):
            if self._expired(db):
                self._json(401, {"error": "Session expired"})
                return True
            return False

        def do_GET(self):
            route = urlparse(self.path)
            if route.path == "/":
                body = (ROOT / "data" / "benchmark" / "long_task_ui.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if route.path not in ("/api/users", "/api/products"):
                self._json(404, {"error": "Not found"})
                return
            with connection(database) as db:
                db.row_factory = sqlite3.Row
                if self._protected(db):
                    return
                args = parse_qs(route.query)
                query = (args.get("q") or [""])[0].strip()
                page = int((args.get("page") or ["1"])[0])
                if route.path == "/api/users":
                    result = _page(query, db, ("users", "name", "email", "id"), page)
                else:
                    result = _page(query, db, ("products", "sku", "name", "sku"), page)
            rows, total, pages, current = result
            self._json(200, {"rows": rows, "total": total, "pages": pages, "page": current})

        def _save_attempt(self, kind, key):
            with connection(database) as db:
                attempt = int(_setting(db, "save_attempts") or 0) + 1
                db.execute("UPDATE settings SET value=? WHERE key='save_attempts'", (str(attempt),))
                scenario = json.loads(_setting(db, "scenario") or "{}")
                failed = attempt in scenario.get("fail_save_attempts", [])
                if failed:
                    _event(db, f"{kind}.save", key, "failed", f"attempt={attempt}")
                delay = int(scenario.get("save_delay_ms") or 0)
            if delay:
                time.sleep(min(delay, 5000) / 1000)
            return failed, attempt

        def do_POST(self):
            route = urlparse(self.path).path
            try:
                data = self._body()
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                self._json(400, {"error": "Invalid JSON"})
                return
            if route == "/api/session/resume":
                with connection(database) as db:
                    db.execute("UPDATE settings SET value='0' WHERE key='session_expired'")
                    _event(db, "session.resume", "local", "success")
                self._json(200, {"resumed": True})
                return
            if route not in ("/api/users", "/api/users/deactivate", "/api/products/stock"):
                self._json(404, {"error": "Not found"})
                return
            with connection(database) as db:
                if self._protected(db):
                    return
            if route in ("/api/users", "/api/products/stock"):
                entity = "user" if route == "/api/users" else "product"
                key = data.get("email", "") if entity == "user" else data.get("sku", "")
                failed, attempt = self._save_attempt(entity, key)
                if failed:
                    self._json(503, {"error": "Temporary save failure", "attempt": attempt})
                    return
            with connection(database) as db:
                if route == "/api/users":
                    email = str(data.get("email") or "").strip().lower()
                    name = str(data.get("name") or "").strip()
                    if not name or not email or "@" not in email:
                        self._json(400, {"error": "Name and valid email required"})
                        return
                    try:
                        db.execute(
                            "INSERT INTO users(name,email,role,active) VALUES(?,?,?,1)",
                            (name, email, "Member"),
                        )
                    except sqlite3.IntegrityError:
                        _event(db, "user.create", email, "conflict")
                        self._json(409, {"error": "Email already exists"})
                        return
                    _event(db, "user.create", email, "success")
                    _mutated(db)
                    self._json(201, {"email": email, "name": name})
                    return
                if route == "/api/users/deactivate":
                    email = str(data.get("email") or "").strip().lower()
                    changed = db.execute(
                        "UPDATE users SET active=0 WHERE email=? AND active=1", (email,),
                    ).rowcount
                    if not changed:
                        _event(db, "user.deactivate", email, "missing_or_inactive")
                        self._json(404, {"error": "Active user not found"})
                        return
                    _event(db, "user.deactivate", email, "success")
                    _mutated(db)
                    self._json(200, {"email": email, "active": False})
                    return
                sku = str(data.get("sku") or "").strip().upper()
                try:
                    stock = int(data.get("stock"))
                except (TypeError, ValueError):
                    self._json(400, {"error": "Stock must be an integer"})
                    return
                if stock < 0:
                    self._json(400, {"error": "Stock cannot be negative"})
                    return
                changed = db.execute("UPDATE products SET stock=? WHERE sku=?", (stock, sku)).rowcount
                if not changed:
                    _event(db, "product.stock", sku, "missing")
                    self._json(404, {"error": "Product not found"})
                    return
                _event(db, "product.stock", sku, "success")
                _mutated(db)
                self._json(200, {"sku": sku, "stock": stock})

    return Handler


def serve(database, port=0):
    server = ThreadingHTTPServer(("127.0.0.1", port), handler_for(database))
    server.daemon_threads = False
    server.worker = threading.Thread(target=server.serve_forever, daemon=True)
    server.worker.start()
    return server


def close_server(server):
    server.shutdown()
    server.server_close()
    server.worker.join(timeout=5)
    if server.worker.is_alive():
        raise RuntimeError("long-task server did not stop")
