"""Planner: makes the plan, checks its active step after each turn, and revises it.

next_subgoal returns the active plan step's goal (or, without a plan, the task
and then 'done'). context() gathers what the policy may use beyond the page:
matching skills from skills.json and, when HARNESS_MEMORY=1, hints from past
successful episodes of the same task on the same site.

With settings.planner "rules" or "model", the runtime calls:
  start(episode, snapshot)     first turn: make a plan, emit it as a "plan" event
  after_turn(...)              the verifier checks the active step: "step_done"
  revise(episode, snapshot, r) its turns ran out: "step_failed", then a new plan
                               version, until settings.max_replans is spent
The planner only ever writes events; the reducer applies them.
"""


def next_subgoal(state, observation) -> str:
    """With a plan: the active step's goal ("done" once every step is). Without: the task. (It used to turn into
    "done" after the first action, and a small model read that as an order to finish: a real run answered a phone
    number lookup from the customer list without opening the customer.)"""
    import whole_list
    import worklist
    if (item := worklist.subgoal(state)) is not None:
        return item
    if (listing := whole_list.subgoal(state)) is not None:
        return listing
    if getattr(state, "plan", None):
        steps, index = state.plan, state.step_index
        return steps[index]["goal"] if index < len(steps) else "done"
    return state.task


def context(task: str, url: str) -> dict:
    import agent_memory
    import skills
    import whole_list
    memory = agent_memory.hints(task, url) if agent_memory.enabled() else []
    out = {"skills": skills.for_task(task), "memory": memory}
    if (kind := whole_list.wanted(task)) is not None:
        out["whole_list"] = kind
    return out


def batch(task: str) -> bool:
    import worklist
    return worklist.enabled(task)


def make_plan(task: str, snapshot, settings):
    if settings.planner == "model":
        import plan_model
        return plan_model.make(task, snapshot)
    import plan_rules
    return plan_rules.make(task, getattr(snapshot, "url", ""))


def start(episode, snapshot) -> None:
    episode.emit("plan", **make_plan(episode.state.task, snapshot, episode.settings).to_event())


def after_turn(episode, page, snapshot, actions, results) -> None:
    from plan import current
    from verifier import check_plan_step
    step = current(episode.state)
    if step is None:
        return
    done, evidence = check_plan_step(page, snapshot, step, actions, results)
    if done:
        episode.emit("step_done", index=episode.state.step_index, evidence=evidence)


def revise(episode, snapshot, reason: str) -> bool:
    """Replace the plan after a step failed. False when no replans are left."""
    state = episode.state
    if state.plan_version - 1 >= episode.settings.max_replans:
        return False
    episode.emit("step_failed", index=state.step_index, reason=reason)
    if episode.settings.planner == "model":
        import plan_model
        new = plan_model.revise(episode.state, snapshot, reason)
    else:
        import plan_rules
        new = plan_rules.revise(episode.state, reason)
    episode.emit("plan", **new.to_event())
    return True
