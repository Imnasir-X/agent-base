"""Ask the policy for its next action, and give it one second chance when the reply cannot be used.

An unknown action type, a missing id or broken JSON is a slip, not a reason to end a person's task: the model is told
what was wrong and asked again, once per turn. A model that is down or refuses the key raises something else, and that
still stops the task at once.
"""
import re
from dataclasses import replace

import form_batch
import uploads
from actions import Action
from action_schema import validate_all
from grounding import ground_all
from logger import scrub

AGAIN = "bad_reply: {why}. Your last reply could not be used and nothing was done. Return only the JSON, with an allowed type."


def _press(action):
    """"approval_needed" with an element is that press: it comes on a card anyway. As it was, the person said yes to
    nothing, and was asked a second time when the model then pressed the button."""
    named = action.type == "approval_needed" and (action.params or {}).get("id") is not None
    return Action("click_element", action.params) if named else action


_BARE = re.compile(r"\b(?:empty|blank|nothing|no (?:\w+ ){0,3}(?:visible|found|shown|displayed|content|listed|available)|(?:not|n't) (?:\w+ ){0,2}"
                   r"(?:show|see|find|display|displayed|contain|visible|shown|loaded|have|list)|cannot (?:see|find))\b", re.I)


_PAGER = re.compile(r"^\W*(next|previous|prev|older|newer)( page| posts)?\W*$", re.I)


def _turns_away(action, snap) -> bool:
    """A press on Next or Previous on a list page that shows no list: its rows may still be coming. A form has no such link."""
    el = next((e for e in snap.elements if e.get("id") == (action.params or {}).get("id")), {}) if action.type == "click_element" else {}
    return bool(el.get("tag") == "a" and el.get("path") and not el.get("in_form") and _PAGER.match(str(el.get("text") or "")))


def patient(action, snap, state):
    """"The page is empty" on a page with hardly a word: many pages fill themselves seconds after they open. The harness
    looks once more before the person is asked, or told that there is nothing."""
    said = str((action.params or {}).get("question" if action.type == "ask_user" else "answer") or "")
    if len(getattr(snap, "text", "") or "") > 400 or not (_turns_away(action, snap) or (action.type in ("ask_user", "done") and _BARE.search(said))):
        return action
    waits = [r for r in getattr(state, "completed", None) or [] if (r.get("params") or {}).get("kind") == "content"]
    here = [r for r in waits if (r.get("params") or {}).get("url") == snap.url]
    return action if here or len(waits) >= 3 else Action("wait", {"kind": "content", "url": snap.url})


def next_actions(episode, policy, view, snap) -> list:
    """This turn's actions, checked, grounded on the snapshot and cut to what may share one turn."""
    state = episode.state
    for last in (False, True):
        try:
            meant = [uploads.adapt(patient(_press(a), snap, state), snap, state) for a in ground_all(validate_all(policy(view, state)), snap.elements)]
            actions = form_batch.limit(meant, snap, state)
            return [form_batch.unfold(action, snap) for action in actions]
        except ValueError as exc:  # InvalidAction and every parse error
            if last:
                raise
            why = scrub(str(exc))[:200]
            episode.emit("bad_reply", why=why, usage=getattr(policy, "last_usage", None))
            state = replace(state, last_failure={"action": None, "reason": AGAIN.format(why=why)})
