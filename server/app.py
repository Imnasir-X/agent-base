"""FastAPI app: REST for task lists and replay, one WebSocket for live messages and commands.

Every request needs the server token: "Authorization: Bearer <token>" on REST, and on the WebSocket
that header or ?token=<token>. Without it anyone on the network could drive your logged-in browser.

  GET  /health                        no token; {"ok": true, "mode": "real" | "fake" | "sandbox"}
  GET  /dev                           no token; the dev console (it asks for the token)
  GET  /presets                       ready-made tasks: [{"id", "app", "task", "start_url", "scripted", "note"}]
  GET  /tasks                         newest first
  POST /tasks       {"task", "start_url"?}  -> the task record (same as WebSocket start)
  GET  /tasks/{id}
  GET  /tasks/{id}/events?after=0     replay: every message after seq
  POST /tasks/{id}/stop
  WS   /ws                            send start / approve / reject / answer / stop / resume; receive every task's messages
A start is answered {"type": "notice", "ok": true, "text": "started", "task_id", "client_ref"} before the task's
first message; a refused command gets a notice with ok false (409 on REST) and never ends a task.
"""
import asyncio
import secrets
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, ValidationError

from server import contract


class StartBody(BaseModel):
    task: str = Field(min_length=1, max_length=2000)
    start_url: str | None = None


CONSOLE = Path(__file__).resolve().parent / "static" / "dev.html"


def create_app(hub, runner, token: str, mode: str = "real", presets: list[dict] | None = None) -> FastAPI:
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

    def start(task: str, start_url: str | None):
        record = hub.create(task, start_url or "")
        runner.submit(record)
        return record

    @app.get("/health")
    def health():
        return {"ok": True, "mode": mode}

    @app.get("/dev", response_class=HTMLResponse)
    def console():
        return HTMLResponse(CONSOLE.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})

    @app.get("/presets")
    def preset_list(authorization: str | None = Header(default=None)):
        check(authorization)
        return presets or []

    @app.get("/tasks")
    def tasks(authorization: str | None = Header(default=None)):
        check(authorization)
        return hub.summaries()

    @app.post("/tasks")
    def new_task(body: StartBody, authorization: str | None = Header(default=None)):
        check(authorization)
        return start(body.task, body.start_url).summary()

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
        sender = asyncio.create_task(_pump(ws, outbox))
        try:
            while True:
                await _handle(await ws.receive_json(), outbox, hub, runner)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.unlisten(loop, outbox)
            sender.cancel()

    return app


async def _pump(ws: WebSocket, outbox: asyncio.Queue) -> None:
    """The only writer to the socket, so replies and live messages keep their order."""
    while True:
        await ws.send_json(await outbox.get())


def notice(text: str, task_id: str | None, ok: bool = False, **extra) -> dict:
    return {"type": "notice", "ok": ok, "text": text, "task_id": task_id, **extra}


async def _handle(raw, outbox: asyncio.Queue, hub, runner) -> None:
    try:
        msg = contract.INBOUND.validate_python(raw).model_dump()
    except ValidationError as exc:
        return outbox.put_nowait(notice(f"Bad message: {exc.errors()[0]['msg']}", None))
    if msg["type"] == "start":
        record = hub.create(msg["task"], msg.get("start_url") or "")
        outbox.put_nowait(notice("started", record.id, ok=True, client_ref=msg.get("client_ref")))
        return await asyncio.to_thread(runner.submit, record)
    if not hub.get(msg["task_id"]):
        return outbox.put_nowait(notice("No such task.", msg["task_id"]))
    if msg["type"] == "resume":
        for old in hub.since(msg["task_id"], msg["after"]):
            outbox.put_nowait(old)
        return None
    problem = await asyncio.to_thread(runner.command, msg)
    if problem:
        outbox.put_nowait(notice(problem, msg["task_id"]))
    return None
