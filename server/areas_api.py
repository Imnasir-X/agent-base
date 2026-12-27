"""Rules and trust per area over HTTP, for the app's "Rules and trust" page (areas.py holds the rules themselves).

GET /areas  {"areas": [{"name", "sites", "words", "dial", "rules"}], "levels": [{"id", "label", "says"}]}
PUT /areas  {"areas": [...]} -> the same, saved to DATA/areas.json; 400 with a reason the app can show.
Only the owner, through this page, writes the file. The runner reads it when each task starts.
"""
from pathlib import Path

from fastapi import Header, HTTPException
from pydantic import BaseModel, Field

import areas


class AreasBody(BaseModel):
    areas: list = Field(default_factory=list)


def reply(saved: list) -> dict:
    return {"areas": saved, "levels": [{"id": level, "label": areas.LABELS[level], "says": areas.SAYS[level]}
                                       for level in areas.LEVELS]}


def mount(app, check, path: Path) -> None:
    @app.get("/areas")
    def areas_get(authorization: str | None = Header(default=None)):
        check(authorization)
        return reply(areas.load(path))

    @app.put("/areas")
    def areas_put(body: AreasBody, authorization: str | None = Header(default=None)):
        check(authorization)
        try:
            return reply(areas.save(path, body.areas))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
