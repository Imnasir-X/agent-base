"""Login and CAPTCHA handoff: the harness, not the model, decides that a page needs the person.

Checked on every turn's snapshot, before the policy is called:
  captcha  the page shows a CAPTCHA or a "verify you are human" check
  denied   the whole page is a bot-protection refusal ("Access Denied", "you have been blocked")
  login    the page shows a login wall and the vault holds no secret for its host
The question goes the ask_user way (human.ask), so an answerer replies now or the episode waits.
The repeat rule, per blocker and page (host and path), for the whole episode:
  after "done" or "skip" it is not asked again: the policy takes over, whatever the page still shows
  after any other reply it is asked once more, then the policy takes over
"""
from urllib.parse import urlparse

import human
import vault
from actions import Action
from episode import WAITING

SETTLED = ("done", "skip")
MAX_ASKS = 2


def needed(snapshot, state) -> dict | None:
    """What to ask the person about this page, or None when the policy may go on."""
    flags = getattr(snapshot, "state", None) or {}
    url = urlparse(getattr(snapshot, "url", "") or "")
    host, page = (url.hostname or "").lower(), url.netloc.lower() + url.path
    blockers = []
    if flags.get("captcha"):
        blockers.append(("captcha", "This page needs you: please solve the CAPTCHA in the browser, then reply done."))
    if flags.get("denied"):
        blockers.append(("denied", f"{host} refused the agent's browser (bot protection). Open the page yourself in that "
                                   "browser if you can, then reply done; or reply skip."))
    if flags.get("login") and not vault.has_login(host):
        blockers.append(("login", f"Please log in to {host} in the browser, then reply done."))
    for blocker, question in blockers:
        asked = state.handoffs.get(f"{blocker}|{page}")
        if asked is None:
            return {"blocker": blocker, "host": host, "page": page, "question": question}
        reply = str(asked.get("reply") or "").strip().rstrip(".!").lower()
        if reply not in SETTLED and asked["asks"] < MAX_ASKS:
            return {"blocker": blocker, "host": host, "page": page, "question": question}
    return None


def hand_over(episode, snapshot, answerer) -> bool:
    """Ask the person when this page needs them. True: this turn is theirs, the policy is not called."""
    need = needed(snapshot, episode.state)
    if need is None:
        return False
    episode.emit("handoff", **need, raw=snapshot.raw_screenshot_path)
    question = [Action("ask_user", {"question": need["question"]})]
    if human.ask(episode, question, snapshot, answerer)[1]:  # nobody to answer now
        episode.move(WAITING, "waiting_user")
    return True
