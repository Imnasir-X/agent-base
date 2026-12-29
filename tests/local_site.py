"""A small in-memory site for browser tests: pages are strings, and every request is kept."""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class Site:
    def __init__(self):
        self.pages: dict[str, str] = {}
        self.seen: list[tuple[str, str, dict, dict]] = []  # (method, path, headers, form)
        self.delay: dict[str, float] = {}
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                self._reply({})

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                self._reply({key: values[0] for key, values in parse_qs(body).items()})

            def _reply(self, form):
                path = urlsplit(self.path).path
                site.seen.append((self.command, path, dict(self.headers), form))
                time.sleep(site.delay.get(path, 0))
                text = site.pages.get(path, "")
                for key, value in form.items():
                    text = text.replace("{" + key + "}", value)
                body = text.encode()
                self.send_response(200 if path in site.pages else 404)
                self.send_header("Content-Type", "text/css" if path.endswith(".css") else "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, path: str, host: str = "127.0.0.1") -> str:
        return f"http://{host}:{self.port}{path}"

    def stop(self) -> None:
        self.httpd.shutdown()
