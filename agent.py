"""Entry point to the loop. It does not import Playwright, a model SDK, or the filesystem.

run_episode keeps its old signature and wraps the architecture: it starts an
Episode (state machine + append-only event log + settings) from the caller's
TaskState, which then mirrors the episode's state, and hands it to
runtime.run. Success and reward are still judged after the run by the caller.
approver None means no person can be asked: risky turns are refused.
"""
import episode as episodes
import runtime
import safety
from settings import Settings


def approved(actions, approver) -> bool:
    """None allows ordinary actions. A callable gates the whole turn."""
    if approver is None:
        return True
    return bool(approver(actions))


def must_pause(actions, obs, approver) -> bool:
    """True when the Safety Policy would not run this turn now."""
    return safety.check(actions, obs, approver).decision != "allow"


def run_episode(page, state, decide, approver=None, max_steps: int = 5, answerer=None, criteria=None) -> dict:
    episode = episodes.start(state, Settings.from_env(max_steps))
    return runtime.run(episode, page, decide, approver, answerer, criteria)
