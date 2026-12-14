"""After an episode: turn what happened into memory. Never runs mid-episode.

Learning happens offline from the finished run, so it cannot change a live
episode. Today it writes episodic memory (agent_memory, when settings.memory);
lessons are written by improve.py from failure analysis over the event logs.
"""
import agent_memory


def write(task: str, start_url: str, state, success: bool, settings) -> bool:
    """Record a finished episode. Returns True when something was written."""
    if not settings.memory:
        return False
    agent_memory.record(task, start_url, state.completed, bool(success))
    return True
