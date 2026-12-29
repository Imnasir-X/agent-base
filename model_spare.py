"""A second model for when the first is busy: "overloaded" can come only after 9-18 s; another model answers in seconds.
<PROVIDER>_FALLBACK (GEMINI_, DEEPSEEK_, AMD_, ZAI_) names it: same host, same key. Unset, ask() is one plain call.
It is asked when the main model is unavailable, or silent for HARNESS_HEDGE_S seconds (default 4), at most
HARNESS_FALLBACK_PER_HOUR times (default 60): it uses a quota and may cost money. Neither try waits for a busy API:
when both are busy at once, both are asked again after a short pause, and only then the main model is waited for.
"""
import contextvars
import os
import queue
import threading
import time
from collections import deque

import config
import model_http

SENT: deque = deque()  # when each spare request of the last hour went out
_LOCK = threading.Lock()


def hedge_after(name: str) -> float | None:
    """Seconds before the spare is also asked. None with thinking on: slow is normal then, so only a failure counts."""
    thinks = os.environ.get(f"{name.upper()}_EFFORT", "none").lower() != "none"
    return None if thinks else float(os.environ.get("HARNESS_HEDGE_S", "4"))


def _allowed() -> bool:
    now = time.monotonic()
    with _LOCK:
        while SENT and now - SENT[0] > 3600:
            SENT.popleft()
        if len(SENT) >= int(os.environ.get("HARNESS_FALLBACK_PER_HOUR", "60")):
            return False
        SENT.append(now)
        return True


def _run(answers: queue.Queue, model: str, send) -> None:
    model_http.BUDGET.set(0)  # no retry waits here: the other model is the retry
    try:
        answers.put((model, send(model), None))
    except BaseException as exc:  # noqa: BLE001  handed to ask(), which decides; a lost thread would hang it
        answers.put((model, None, exc))


PAUSES = (0, 1.5, 3)  # seconds before each round; "overloaded" often passes within a few


def ask(name: str, main: str, send, hedge: float | None):
    """send(model) -> (actions, usage) is one whole call, parse included. The first good answer wins; a late one is
    dropped. The main model's own mistakes (a bad key, an unreadable reply, an empty account) are raised as ever."""
    spare = config.fallback_model(name)
    if not spare:
        return send(main)
    for pause in PAUSES:
        if pause:
            model_http.sleep(pause)
        answer = _race(main, spare, send, hedge)
        if answer is not None:
            return answer
    return send(main)  # still busy, or no spare left this hour: wait for the main model on this thread


def _race(main: str, spare: str, send, hedge: float | None):
    """One round: the main model, then the spare when needed. None when both are unavailable."""
    answers, pending, asked, why, started = queue.Queue(), 0, False, "", time.monotonic()

    def start(model):
        nonlocal pending
        pending += 1
        threading.Thread(target=contextvars.copy_context().run, args=(_run, answers, model, send), daemon=True).start()

    start(main)
    while pending:
        try:
            left = None if asked or hedge is None else max(0.0, started + hedge - time.monotonic())
            model, answer, error = answers.get(timeout=left)
        except queue.Empty:
            reason = f"slow: no answer after {hedge:g} s"
        else:
            pending -= 1
            if error is None:
                if model == spare:
                    answer[1].update(fallback_for=main, fallback_why=why)
                return answer
            if model != main:
                continue  # the spare's failures never hide or replace what the main model says
            if not isinstance(error, model_http.ModelUnavailable) or error.empty:
                raise error
            reason = str(error)[:200]
        if not asked and _allowed():
            why = reason
            start(spare)
        asked = True
    return None
