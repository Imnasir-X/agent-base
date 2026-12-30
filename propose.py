"""Ask the policy for its next action, and give it one second chance when the reply cannot be used.

An unknown action type, a missing id or broken JSON is a slip, not a reason to end a person's task: the model is told
what was wrong and asked again, once per turn. A model that is down or refuses the key raises something else, and that
still stops the task at once.
"""
from dataclasses import replace

import form_batch
import uploads
from action_schema import validate_all
from grounding import ground_all
from logger import scrub

AGAIN = "bad_reply: {why}. Your last reply could not be used and nothing was done. Return only the JSON, with an allowed type."


def next_actions(episode, policy, view, snap) -> list:
    """This turn's actions, checked, grounded on the snapshot and cut to what may share one turn."""
    state = episode.state
    for last in (False, True):
        try:
            meant = [uploads.adapt(a, snap, state) for a in ground_all(validate_all(policy(view, state)), snap.elements)]
            actions = form_batch.limit(meant, snap, state)
            return [form_batch.unfold(action, snap) for action in actions]
        except ValueError as exc:  # InvalidAction and every parse error
            if last:
                raise
            why = scrub(str(exc))[:200]
            episode.emit("bad_reply", why=why, usage=getattr(policy, "last_usage", None))
            state = replace(state, last_failure={"action": None, "reason": AGAIN.format(why=why)})
