"""Putting the person's file into a web page (downloads.py keeps the ones a page gives).

upload  {"id", "files": [names]}: names only, from state.attachments (what the person attached or named, and what this
        task downloaded). The path is added by ready() after every check, so neither the model nor a page can name one.
        Choosing a file often sends it at once, so an upload is always a risky step (approver.py) with its own card.
        id may be the file field, its label, or a button that opens the computer's file window.
"""
from contextlib import suppress
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, model_validator

import attachments
import press_words
from actions import Action, ActionResult, locate, register_action
from approver import is_risky
from page_actions import settle
from perception_js import FILE_FIELD_JS


class Upload(BaseModel):
    model_config = ConfigDict(extra="allow")
    type: Literal["upload"]
    id: int = Field(ge=1)
    files: list[str] = Field(min_length=1, max_length=attachments.MAX_FILES)

    @model_validator(mode="before")
    @classmethod
    def _names(cls, data):
        """file, name or one string is read as meant; a path never comes from outside."""
        if not isinstance(data, dict):
            return data
        out = {k: v for k, v in data.items() if k not in ("paths", "path", "file", "name")}
        given = data.get("files") or data.get("file") or data.get("name") or data.get("path") or []
        return {**out, "files": [given] if isinstance(given, str) else given}


def _given(state) -> dict:
    return {item["name"]: item for item in getattr(state, "attachments", None) or []}


def _el(snapshot, eid) -> dict:
    return next((el for el in snapshot.elements or [] if el.get("id") == eid), {})


def adapt(action: Action, snapshot, state) -> Action:
    """What the model meant: a click on, or typing into, a file field is an upload of the task's one file; a name with
    a folder in front or in other capitals is the attached file's name."""
    params, given = action.params or {}, _given(state)
    field = _el(snapshot, params.get("id")).get("file")
    if action.type == "click_element" and field and len(given) == 1 and not field["has"]:
        return Action("upload", {"id": params["id"], "files": list(given)})
    if action.type == "type" and field:
        action = Action("upload", {"id": params["id"], "files": [str(params.get("text") or "")]})
    if action.type != "upload":
        return action
    known = {name.casefold(): name for name in given}
    plain = [str(name).replace("\\", "/").rsplit("/", 1)[-1] for name in action.params["files"]]
    return Action("upload", {**action.params, "files": list(dict.fromkeys(known.get(n.casefold(), n) for n in plain))})


def _takes(accept: str, name: str) -> bool:
    suffix = Path(name).suffix.lower()
    mime, wanted = attachments.MIME.get(suffix, ""), [part.strip().lower() for part in accept.split(",") if part.strip()]
    return not wanted or any(w in (suffix, mime, "*/*", "*") or (w.endswith("/*") and mime.startswith(w[:-1])) for w in wanted)


def refusal(action: Action, snapshot, state) -> str:
    """Why this upload (or a click that would only open a file window) cannot run, or "". Said before anybody is asked."""
    if action.type not in ("upload", "click_element"):
        return ""
    el, given = _el(snapshot, action.params.get("id")), _given(state)
    field = el.get("file") or {}
    if action.type == "click_element":
        return needs(given) if field else ""
    if not el:
        return "no_element_found"
    if not given:
        return needs(given)
    names = action.params["files"]
    if stranger := next((name for name in names if name not in given), ""):
        return f"not_attached: {stranger[:80]!r} is not a file of this task. You can upload only: {list(given)}."
    if gone := next((name for name in names if not Path(given[name]["path"]).is_file()), ""):
        return f"file_gone: {gone!r} is not in the files folder any more. Finish with done and say so."
    if not field and not press_words.picks_file(el) and is_risky([Action("click_element", {"id": el["id"]})], snapshot):
        return f"not_a_file_field: {str(el.get('text') or '')[:40]!r} does something else. Find the file field or the attach button."
    if field and len(names) > 1 and not field["multiple"]:
        return "one_file_only: this field takes one file. Upload one."
    if wrong := next((name for name in names if not _takes(field.get("accept") or "", name)), ""):
        return f"wrong_kind: this field takes only {field['accept'][:120]}, and {wrong!r} is not that. Tell the person in done."
    return ""


def needs(given) -> str:
    if not given:
        return "needs_file: this asks for a file and none is attached. Finish with done and tell the person which file to attach."
    return f"needs_file: this opens a file window. Return upload with this id and files, one or more of {list(given)}."


def goes_to(el: dict, url: str) -> str:
    """The host a file chosen here is sent to: where its form posts, else the site of the frame it is in."""
    return (str((el.get("finder") or {}).get("to") or "") or urlparse(el.get("frame_url") or url).hostname or "").lower()


def ready(action: Action, state) -> Action:
    """The action with the paths to open, for the executor only: the log and the model see names."""
    if action.type != "upload":
        return action
    given = _given(state)
    return Action("upload", {**action.params, "paths": [given[name]["path"] for name in action.params["files"]]})


def _field(loc, near: bool):
    return loc.evaluate_handle(FILE_FIELD_JS, near).as_element()


def _upload(page, params) -> ActionResult:
    paths, loc = params.get("paths"), locate(page, params["id"])
    if not paths:
        return ActionResult(False, "not_attached")
    if loc.count() == 0:
        return ActionResult(False, "no_element_found")
    field = _field(loc, near=False)
    if field is None:
        try:
            with page.expect_file_chooser(timeout=3000) as opened:
                loc.click(timeout=3000)
            chooser = opened.value
            if len(paths) > 1 and not chooser.is_multiple():
                return ActionResult(False, "one_file_only: this takes one file. Upload one.")
            chooser.set_files(paths)
        except Exception as exc:
            if "Timeout" not in type(exc).__name__:
                raise
            field = _field(loc, near=True)  # no window opened: the box's own field, if there is exactly one
            if field is None:
                return ActionResult(False, "no_file_window: this does not take a file. Look for the page's upload button or field.")
        finally:
            with suppress(Exception):
                page.choosers.clear()  # taken here: not a window nobody answered (browser_tabs.after)
    if field is not None:
        field.set_input_files(paths)
    page.wait_for_timeout(300)
    settle(page, 10000)  # many pages send the file at once and show a progress bar
    return ActionResult(True, "")


register_action("upload", _upload)
