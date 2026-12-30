"""New tabs. A site may open its next step in a new tab; a harness that keeps looking at the old one repeats the click
for ever. Tabs stands in for the page: what it does not define goes to the current tab.
A popup is only QUEUED when it opens: switching inside the event could send an already approved Enter to another page.
The switch happens in follow(), between steps: after an action (after) and before the next look (adopt).
"""
from contextlib import suppress
from dataclasses import replace
from urllib.parse import urlparse

import guard
import page_dialogs
QUIET = ("no_screen_change", "no_dom_change", "exception")  # the step may have opened a tab that is not here yet
PUMPS, BLANK_TRIES = 15, 10  # of 100 ms each
FILE_WINDOW = "needs_file: this opens a file window. To put a file in, return upload with this id and files from attached_files."


class Tabs:
    def __init__(self, page, files_dir=None):
        self._page, self.files_dir = page, files_dir  # where a download is kept (downloads.collect); None: nowhere
        self.downloads, self.choosers = [], []  # what a step started: a download, or the computer's file window
        self.said, self.approved = [], None  # the page's alert and confirm windows (page_dialogs.py)
        self._tabs, self._opener, self._queued = [page], {}, []
        self._routes, self._headers = [], None
        self._watch(page)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._page, name)

    def _watch(self, tab) -> None:
        tab.on("popup", lambda popup: self._queue(popup, tab))
        tab.on("dialog", lambda dialog: page_dialogs.answer(self, dialog))
        tab.on("download", lambda download: self.downloads.append(download))
        tab.on("filechooser", lambda chooser: self.choosers.append(chooser))  # listening keeps the real window from opening

    def _queue(self, popup, opener) -> None:
        self._watch(popup)  # it may open its own before it is adopted
        self._queued.append((popup, opener))
    def route(self, url, handler, **options) -> None:
        """Also set on the context: a popup's first request leaves before the popup can be given its own route."""
        self._routes.append((url, handler, options))
        self._page.context.route(url, handler, **options)
        for tab in self._tabs:
            tab.route(url, handler, **options)

    def set_extra_http_headers(self, headers: dict) -> None:
        self._headers = dict(headers)
        self._page.context.set_extra_http_headers(self._headers)
        for tab in self._tabs:
            tab.set_extra_http_headers(self._headers)

    def wait_for_timeout(self, ms: float) -> None:
        """A tab that closed itself must not end the turn: follow() then goes back to its opener."""
        try:
            self._page.wait_for_timeout(ms)
        except Exception:
            if not self._page.is_closed(): raise  # noqa: E701

    def pump(self) -> None:
        """Let a slow popup or download arrive: events come only while Playwright is being called."""
        for _ in range(PUMPS):
            if self._queued or self.downloads or self.choosers or self._page.is_closed():
                return
            self._page.wait_for_timeout(100)

    def _opener_of(self, tab):
        back = self._opener.get(tab)
        while back is not None and back.is_closed():
            back = self._opener.get(back)
        return back or next((t for t in reversed(self._tabs) if t is not tab and not t.is_closed()), None)

    def _adopt(self, popup, opener) -> None:
        for url, handler, options in self._routes: popup.route(url, handler, **options)  # noqa: E701
        if self._headers is not None:
            popup.set_extra_http_headers(self._headers)
        self._tabs.append(popup)
        self._opener[popup] = opener
        self._page = popup

    def follow(self) -> tuple[bool, str] | None:
        """Move to where the browser is now: (success, reason) for the step that caused it, or None when nothing moved."""
        closed = switched = blocked = None
        if self._page.is_closed() and (back := self._opener_of(self._page)) is not None:
            self._page = back
            closed = (True, f"tab_closed: back on {back.url}")
        queued, self._queued = self._queued, []
        for popup, opener in queued:
            with suppress(Exception):  # it closed while we looked
                if popup.is_closed(): continue  # noqa: E701
                with suppress(Exception):
                    popup.wait_for_load_state("domcontentloaded", timeout=3000)
                for _ in range(BLANK_TRIES):
                    if popup.url not in ("", "about:blank") or self.downloads:
                        break
                    popup.wait_for_timeout(100)
                if self.downloads and popup.url in ("", "about:blank"):
                    popup.close()  # it opened only to download: there is no page in it
                    continue
                host = (urlparse(popup.url).hostname or "").lower()
                if host and host not in guard.allow_hosts():
                    popup.close()
                    blocked = (False, f"new_tab_blocked:{host} is not an allowed site")
                    continue
                self._adopt(popup, opener)
                switched = (True, f"new_tab: now on {popup.url}")
        return switched or blocked or closed
    def go_back(self, **options):
        """A new tab has no history: back closes it and returns to the page that opened it."""
        before = self._page.url
        response = self._page.go_back(**options)
        opener = self._opener.get(self._page) and self._opener_of(self._page)
        if response is None and self._page.url == before and opener:
            self._page.close(); self._page = opener  # noqa: E702
        return response

    def close(self) -> None:
        context = self._page.context
        for url, handler, _ in self._routes:  # the context outlives the task
            with suppress(Exception):
                context.unroute(url, handler)
        if self._headers is not None:
            with suppress(Exception):
                context.set_extra_http_headers({})
        for tab in [*self._tabs, *(popup for popup, _ in self._queued)]:
            with suppress(Exception):
                tab.close()


def after(page, result):
    """The result of an action, told where the browser ended up. A plain page is left alone; never raises."""
    if not isinstance(page, Tabs): return result  # noqa: E701
    try:
        if not result.success and result.reason in QUIET:
            page.pump()
        moved = page.follow()
    except Exception:
        return result
    if page.choosers:
        page.choosers.clear()
        return replace(result, success=False, reason=FILE_WINDOW)
    return replace(result, success=moved[0], reason=moved[1]) if moved else page_dialogs.told(page, result)


def adopt(page) -> None:
    """Before looking: take a tab that opened (or closed) since the last action."""
    if isinstance(page, Tabs):
        with suppress(Exception):
            if page.follow():
                page.wait_for_load_state("networkidle", timeout=3000)
