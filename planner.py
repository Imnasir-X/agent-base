"""Subgoal planner and per-task context.

next_subgoal returns the task, then 'done' after any success. observation is
part of the signature so a later planner can read the page without an
interface change. context() gathers what the policy may use beyond the page:
matching skills from skills.json and, when HARNESS_MEMORY=1, hints from past
successful episodes of the same task on the same site.
"""


def next_subgoal(state, observation) -> str:
    if state.completed:
        return "done"
    return state.task


def context(task: str, url: str) -> dict:
    import agent_memory
    import skills
    memory = agent_memory.hints(task, url) if agent_memory.enabled() else []
    return {"skills": skills.for_task(task), "memory": memory}
