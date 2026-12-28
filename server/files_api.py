"""The files folder over HTTP: the app attaches files to a task, lists them, and opens what the agent made.

POST /files?name=photo.jpg   the raw bytes as the body (no form encoding) -> {"name", "size", "kind", "modified"}.
                             The name may come back changed ("plan (2).xlsx") when another file has that name. 400
                             with a reason: a video, a web page or program, a renamed file, over 25 MB (413).
GET  /files                  [{"name", "size", "kind", "modified"}], newest first
GET  /files/{name}           the file. Pictures and PDFs are served as themselves, everything else as a download, and
                             nothing can run as a page in the app's origin (nosniff, a sandbox CSP).
Start a task with their names in "files". Every route needs the token, like the rest of the server.
"""
import mimetypes
from pathlib import Path

from fastapi import Header, HTTPException, Request
from fastapi.responses import FileResponse

import attachments

SHOWN = {"image/png", "image/jpeg", "image/webp", "image/gif", "application/pdf"}


def mount(app, check, folder: Path) -> None:
    folder = Path(folder)

    @app.get("/files")
    def files_list(authorization: str | None = Header(default=None)):
        check(authorization)
        return attachments.listing(folder)

    @app.post("/files")
    async def files_add(request: Request, name: str, authorization: str | None = Header(default=None)):
        check(authorization)
        size = int(request.headers.get("content-length") or 0)
        if size > attachments.MAX_BYTES:
            raise HTTPException(413, f"Files can be up to {attachments.MAX_BYTES // (1024 * 1024)} MB.")
        data = await request.body()
        try:
            return attachments.store(folder, name, data)
        except ValueError as exc:
            raise HTTPException(413 if len(data) > attachments.MAX_BYTES else 400, str(exc)) from None

    @app.get("/files/{name}")
    def files_get(name: str, authorization: str | None = Header(default=None)):
        check(authorization)
        try:
            path = attachments.find(folder, name)
        except FileNotFoundError:
            raise HTTPException(404, "No such file in your files folder.") from None
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        shown = kind in SHOWN
        return FileResponse(path, media_type=kind if shown else "application/octet-stream", filename=path.name,
                            content_disposition_type="inline" if shown else "attachment",
                            headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox; default-src 'none'"})
