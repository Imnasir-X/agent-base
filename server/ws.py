"""The WebSocket's message handling: one writer per socket, and every inbound command routed or refused with a notice."""
import asyncio

from fastapi import WebSocket
from pydantic import ValidationError

from server import contract, login_card


async def pump(ws: WebSocket, outbox: asyncio.Queue) -> None:
    """The only writer to the socket, so replies and live messages keep their order."""
    while True:
        await ws.send_json(await outbox.get())


def notice(text: str, task_id: str | None, ok: bool = False, **extra) -> dict:
    return {"type": "notice", "ok": ok, "text": text, "task_id": task_id, **extra}


async def handle(raw, outbox: asyncio.Queue, hub, runner, feed=None, watches=None, secure: bool = True) -> None:
    try:
        msg = contract.INBOUND.validate_python(raw).model_dump()
    except ValidationError as exc:
        return outbox.put_nowait(notice(f"Bad message: {exc.errors()[0]['msg']}", None))
    watch_card = msg["type"] == "suggestion_reply" and msg["id"] >= contract.WATCH_CARDS
    if msg["type"] in ("watch", "watch_stop", "watch_run") or watch_card:
        if not watches:
            return outbox.put_nowait(notice("Watches are off on this server. Start it with --apps or --fake.", contract.FEED))
        ok, text, extra = await asyncio.to_thread(watches.command, msg)
        return outbox.put_nowait(notice(text, contract.FEED, ok=ok, **extra))
    if msg["type"] in ("suggestion_reply", "advance", "belief_reply", "question_reply"):
        if not feed:
            return outbox.put_nowait(notice("Suggestions are off on this server. Start it with --apps or --fake.", contract.FEED))
        if msg.get("reply") == "stop":
            return outbox.put_nowait(notice("Only a watch card can be stopped.", contract.FEED))
        ok, text = await asyncio.to_thread(feed.command, msg)
        extra = {"beliefs": (await asyncio.to_thread(feed.info))["beliefs"]} if msg["type"] == "belief_reply" else {}
        return outbox.put_nowait(notice(text, contract.FEED, ok=ok, **extra))
    if msg["type"] == "start":
        record = hub.create(msg["task"], msg.get("start_url") or "", files=msg.get("files") or [])
        outbox.put_nowait(notice("started", record.id, ok=True, client_ref=msg.get("client_ref")))
        return await asyncio.to_thread(runner.submit, record)
    if not hub.get(msg["task_id"]):
        return outbox.put_nowait(notice("No such task.", msg["task_id"]))
    if msg["type"] == "login" and not secure:  # a password must not cross the Wi-Fi in plain text
        return outbox.put_nowait(notice(login_card.REFUSED, msg["task_id"]))
    if msg["type"] == "resume":
        for old in hub.since(msg["task_id"], msg["after"]):
            outbox.put_nowait(old)
        return None
    problem = await asyncio.to_thread(runner.command, msg)
    if problem:
        outbox.put_nowait(notice(problem, msg["task_id"]))
    return None
