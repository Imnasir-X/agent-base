"""FastAPI app: REST for task lists and replay, one WebSocket for live messages and commands.

Every request needs the server token: "Authorization: Bearer <token>" on REST, and on the WebSocket that header or
?token=<token>. Without it anyone on the network could drive your logged-in browser.

  GET  /health                        no token; {"ok": true, "mode": "real" | "fake" | "sandbox"}
  GET, POST /vault; DELETE /vault/{name}  saved logins: names and sites, never values (server/vault_api.py)
  GET, PUT /areas                     the owner's rules and trust dial per area (server/areas_api.py, areas.py)
  GET, POST /files; GET /files/{name}  the files folder: attach, list, open (server/files_api.py, attachments.py)
  GET  /dev                           no token; the dev console (it asks for the token)
  GET  /app                           no token; the phone app in the browser (Home, Chat, Projects)
  GET  /presets                       ready-made tasks: [{"id", "app", "task", "start_url", "scripted", "note"}]
  GET  /proactive, /watches           what the agent learned about you; the watches (CONTRACT.md)
  GET  /tasks                         newest first
  POST /tasks       {"task", "start_url"?, "files"?}  -> the task record (same as WebSocket start)
  GET  /tasks/{id}; POST /tasks/{id}/stop; GET /tasks/{id}/events?after=0  replay: every message after seq
  WS   /ws                            send any command of CONTRACT.md; receive every task's messages
A start is answered {"type": "notice", "ok": true, "text": "started", "task_id", "client_ref"} before the task's first
message; a refused command gets a notice with ok false (409 on REST) and never ends a task.
"""
import asyncio
import secrets
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

import vault_store
from social.review import SAMPLE_WEEK
from server import areas_api, files_api, login_card, vault_api
from server.ws import handle, pump


class StartBody(BaseModel):
    task: str = Field(min_length=1, max_length=2000)
    start_url: str | None = None
    files: list[str] = Field(default_factory=list, max_length=10)


CONSOLE = Path(__file__).resolve().parent / "static" / "dev.html"
APP_PAGE = Path(__file__).resolve().parent / "static" / "app.html"


def create_app(hub, runner, token: str, mode: str = "real", presets: list[dict] | None = None, feed=None,
               watches=None) -> FastAPI:
    app = FastAPI(title="agent-base server", version="1")

    def check(authorization: str | None) -> None:
        given = (authorization or "").removeprefix("Bearer ").strip()
        if not secrets.compare_digest(given, token):
            raise HTTPException(401, "missing or wrong token")

    def record_or_404(task_id: str):
        record = hub.get(task_id)
        if not record:
            raise HTTPException(404, "no such task")
        return record

    def start(task: str, start_url: str | None, files=()):
        record = hub.create(task, start_url or "", files=files)
        runner.submit(record)
        return record

    vault_api.mount(app, check, vault_api.FakeStore() if mode == "fake" else vault_store)
    areas_api.mount(app, check, Path(hub.dir).parent / "areas.json")  # the runner reads it when each task starts
    files_api.mount(app, check, getattr(runner, "files_dir", None) or Path(hub.dir).parent / "files")

    @app.get("/health")
    def health():
        return {"ok": True, "mode": mode}

    @app.get("/app", response_class=HTMLResponse)
    def phone_app():
        return HTMLResponse(APP_PAGE.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})

    @app.get("/dev", response_class=HTMLResponse)
    def console():
        return HTMLResponse(CONSOLE.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})

    @app.get("/presets")
    def preset_list(authorization: str | None = Header(default=None)):
        check(authorization)
        return presets or []

    @app.get("/proactive")
    def proactive(authorization: str | None = Header(default=None)):
        check(authorization)
        return feed.info() if feed else {"enabled": False}

    @app.get("/social/review")
    def social_review(authorization: str | None = Header(default=None)):
        check(authorization)
        return runner.social_review() if hasattr(runner, "social_review") else (SAMPLE_WEEK if mode == "fake" else {})

    @app.get("/watches")
    def watch_list(authorization: str | None = Header(default=None)):
        check(authorization)
        return watches.list() if watches else []

    @app.get("/tasks")
    def tasks(authorization: str | None = Header(default=None)):
        check(authorization)
        return hub.summaries()

    @app.post("/tasks")
    def new_task(body: StartBody, authorization: str | None = Header(default=None)):
        check(authorization)
        return start(body.task, body.start_url, body.files).summary()

    @app.get("/tasks/{task_id}")
    def one(task_id: str, authorization: str | None = Header(default=None)):
        check(authorization)
        return record_or_404(task_id).summary()

    @app.get("/tasks/{task_id}/events")
    def events(task_id: str, after: int = 0, authorization: str | None = Header(default=None)):
        check(authorization)
        record_or_404(task_id)
        return hub.since(task_id, after)

    @app.post("/tasks/{task_id}/stop")
    def stop(task_id: str, authorization: str | None = Header(default=None)):
        check(authorization)
        record_or_404(task_id)
        problem = runner.command({"type": "stop", "task_id": task_id})
        if problem:
            raise HTTPException(409, problem)
        return {"ok": True}

    @app.websocket("/ws")
    async def socket(ws: WebSocket):
        given = ws.query_params.get("token") or (ws.headers.get("authorization") or "").removeprefix("Bearer ").strip()
        await ws.accept()  # accept first: a close before accepting reaches a browser as a bare 1006, without the code
        if not secrets.compare_digest(given or "", token):
            await ws.close(code=4401)
            return
        loop, outbox = asyncio.get_running_loop(), asyncio.Queue()
        hub.listen(loop, outbox)
        sender = asyncio.create_task(pump(ws, outbox))
        try:
            while True:
                await handle(await ws.receive_json(), outbox, hub, runner, feed, watches, login_card.secure(ws))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.unlisten(loop, outbox)
            sender.cancel()

    return app
