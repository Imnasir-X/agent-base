"""Keeping a file that a page gives, in the person's files folder.

Only a kind attachments.py takes, and only when it really is what its name says; a program, an archive or a video is
cancelled. The file then counts as one of the task's files: the model reads it and may upload it (uploads.py, on a card).
collect(episode, page, results) runs after every act and every look: browser_tabs.py only notes that a download started.
"""
import asyncio
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

import attachments
from logger import scrub

MOST, WAIT_S = 10, 60


def _keep(download, folder) -> dict:
    """The stored file's entry, or ValueError with why it was not kept."""
    if folder is None:
        download.cancel()
        raise ValueError("Downloads are off here.")
    try:
        name = attachments.safe_name(download.suggested_filename)
    except ValueError:  # a program, an archive, a video: never written to the files folder
        download.cancel()
        raise ValueError("Only pictures, PDF, Office, text, CSV and JSON files are kept.") from None
    try:  # download.path() alone waits for ever: a stalled download would hang the task, and Stop with it
        path = download._sync(asyncio.wait_for(download._impl_obj.path(), WAIT_S))
    except asyncio.TimeoutError:
        download.cancel()
        raise ValueError(f"It took longer than {WAIT_S} seconds.") from None
    if Path(path).stat().st_size > attachments.MAX_BYTES:
        raise ValueError(f"Files can be up to {attachments.MAX_BYTES // (1024 * 1024)} MB.")
    return attachments.store(folder, name, Path(path).read_bytes())


def collect(episode, page, results=()) -> list:
    """Keep what the browser downloaded since the last look; the last result says what became of it."""
    waiting, results = getattr(page, "downloads", None) or [], list(results)
    while waiting:
        download = waiting.pop(0)
        name = scrub(str(download.suggested_filename))[:120]
        try:
            if sum(bool(item.get("downloaded")) for item in episode.state.attachments) >= MOST:
                download.cancel()
                raise ValueError(f"This task already downloaded {MOST} files.")
            entry = _keep(download, page.files_dir)
            item = {**attachments.for_model([Path(page.files_dir) / entry["name"]])[0], "downloaded": True}
        except Exception as exc:
            why = str(exc) if isinstance(exc, ValueError) else "it did not finish"
            episode.emit("download_refused", name=name, why=why[:200])
            told = (False, f"download_refused: {name}: {why[:200]}")
        else:
            episode.emit("downloaded", file=entry, source=scrub(page.url))
            episode.emit("attachments", items=[a for a in episode.state.attachments if a["name"] != entry["name"]] + [item])
            told = (True, f"downloaded: {entry['name']} is saved and in attached_files now")
        with suppress(Exception):
            download.delete()  # the browser's own copy
        if results:
            # a refused file never undoes a press that worked: "Send" would look failed and go out twice
            results[-1] = replace(results[-1], success=told[0] or results[-1].success, reason=told[1])
    return results


def named(folder, task: str) -> list[Path]:
    """Files in the files folder that the person's own words name in full ("send cv.pdf to ...")."""
    low = task.casefold()
    found = [e["name"] for e in attachments.listing(folder) if len(e["name"]) > 4]
    whole = [n for n in found if any(not low[i - 1:i].isalnum() and low[i - 1:i] not in ("/", "\\", "-", "_", ".")
                                     for i in range(len(low)) if low.startswith(n.casefold(), i))]
    return [Path(folder) / n for n in whole][:attachments.MAX_FILES]
