"""One JSON POST to a model API, waiting out a busy API instead of failing the task.

post_json(url, body, headers, label) -> dict
  Retries 429, 500, 502, 503, 504 and dropped connections. Each wait is what the API asked for (a Retry-After header,
  or Google's "retryDelay" in the error body), else 2, 4, 8 ... seconds; one wait is at most MAX_WAIT, and all waits
  of one call together at most HARNESS_MODEL_WAIT seconds (default 180).
  A used-up daily quota is not waited on: no wait inside a task brings it back.
  An empty account (402, or Z.AI's 429 with code 1113) is not waited on either.
  When the API stays unavailable it raises ModelUnavailable: the task stops as "model_unavailable" ("nothing was done,
  try later"), not as the agent failing, and an eval stops instead of failing every task after it.
Other HTTP errors (a wrong key, a bad request) raise RuntimeError at once: waiting does not fix them.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

RETRY = (429, 500, 502, 503, 504)
MAX_WAIT = 60.0
_DELAY = re.compile(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"')
sleep = time.sleep  # tests replace it


class ModelUnavailable(RuntimeError):
    """The model API is busy, over its limit or unreachable. str() starts with "unavailable"."""

    def __init__(self, label: str, detail: str, daily: bool = False, why: str = ""):
        self.daily = daily
        why = why or ("its daily limit is used up" if daily else "it stayed busy or unreachable")
        super().__init__(f"unavailable: {label}: {why} ({detail[:200]})")


def _daily(detail: str) -> bool:
    return "RESOURCE_EXHAUSTED" in detail and ("PerDay" in detail or "per day" in detail.lower())


def _asked_wait(exc: urllib.error.HTTPError, detail: str) -> float | None:
    header = (exc.headers or {}).get("Retry-After") if exc.headers else None
    if header and str(header).strip().replace(".", "", 1).isdigit():
        return float(header)
    found = _DELAY.search(detail)
    return float(found.group(1)) if found else None


def post_json(url: str, body: dict, headers: dict, label: str, timeout: float = 150, opener=None) -> dict:
    budget = float(os.environ.get("HARNESS_MODEL_WAIT", "180"))
    waited, attempt, data = 0.0, 0, json.dumps(body).encode()
    open_ = opener.open if opener else urllib.request.urlopen
    while True:
        request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers},
                                         method="POST")
        try:
            with open_(request, timeout=timeout) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:2000]
            if exc.code == 402 or (exc.code == 429 and "insufficient balance" in detail.lower()):
                raise ModelUnavailable(label, f"{exc.code}: {detail}", why="the account has no balance left") from None
            if exc.code not in RETRY:
                raise RuntimeError(f"{label} {exc.code}: {detail[:240]}") from None
            if exc.code == 429 and _daily(detail):
                raise ModelUnavailable(label, f"{exc.code}: {detail}", daily=True) from None
            wait, last = _asked_wait(exc, detail), f"{exc.code}: {detail}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            wait, last = None, f"transport: {getattr(exc, 'reason', exc)}"
        attempt += 1
        wait = min(MAX_WAIT, wait if wait is not None else 2.0 ** attempt)
        if waited + wait > budget:
            raise ModelUnavailable(label, last)
        sleep(wait)
        waited += wait
