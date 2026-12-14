# Architecture

agent-base runs a GUI agent as an **episode**: one attempt at one task. An episode
is a small state machine, its turns are a fixed pipeline of stages, and every stage
writes **events** to an append-only log. The episode's state is never edited
directly: one pure function, the **reducer**, rebuilds it from those events.

```
 Task ──► Episode (state machine, settings, event log) ◄── reducer ◄── events
                │                                               ▲
                ▼ one turn                                      │ every stage emits
  1 Observe ─► 2 Snapshot ─► 3 Guard ─────blocked──────────────► STOPPED
                  │ (page truth)   │ allowed
                  │                ▼
                  │      4 ContextBuilder ─► 5 ModelView ─► 6 Policy ─► 7 Validate
                  │        (skills, memory, lessons, budget)                │ invalid → model error → STOPPED
                  │                                                         ▼
                  └──────────────────────────► 8 Ground ─► 9 Safety ─┬─ allow ─► 10 Execute ─► 11 Verify
                        (both read the Snapshot, never the ModelView) ├─ ask ───► WAITING_FOR_HUMAN
                                                                      └─ deny ──► held turn (not_approved)
                                                                                         │
                                12 Task Progress ◄───────────────────────────────────────┘
                       continue / replan ─► next turn · complete ─► COMPLETED
                       wait ─► WAITING_FOR_HUMAN · stop ─► STOPPED (with a reason)

 event log ─► replay.py · replay_html.py · failure_analysis.py · improve.py · (live UI)
 finished episode ─► memory_writer.py (episodic memory) · improve.py (lessons)
```

## The episode's life (`episode.py`)

| status | meaning | entered when |
|---|---|---|
| `created` | task accepted, nothing run | `episode.start()` |
| `running` | the turn loop is active | `runtime.run()`, or a person answered or decided |
| `waiting_for_human` | paused on a question or an approval | `ask_user` with no answerer, or an approver that returns `None` |
| `completed` | a `done` the verifier accepted (`goal` is `verified` or `unverified`) | Task Progress: complete |
| `stopped` | ended without success, **always with a reason** | `budget_exhausted`, `model_error`, `step_limit`, `repeated_failure`, `domain_blocked` |

Only the transitions in `episode.TRANSITIONS` are allowed; anything else raises
`IllegalTransition`. Each transition is a `status` event.

## The 12 stages of a turn (`runtime.py`)

| # | stage | module | in → out | rule it enforces |
|---|---|---|---|---|
| 1 | Observe | `perception.observe` | page → raw DOM, screenshot | fresh look every turn; ids are cleared and re-stamped |
| 2 | Snapshot | `perception.Observation` (alias `Snapshot`) | → frozen page truth | one source of truth, never edited |
| 3 | Guard | `guard.blocked` | Snapshot + state → allowed / stop | cheap hard limits, every turn, after the snapshot (the URL is known) |
| 4 | ContextBuilder | `context_builder.build` | Snapshot + state + settings → ModelView | the **only** place that may hide elements (lessons, element budget) |
| 5 | ModelView | `context_builder.ModelView` | → the policy's whole input | what the model sees is an object you can log and replay |
| 6 | Policy | `models.py` adapters | ModelView → proposed actions | the model proposes; the system decides |
| 7 | Validate | `action_schema.validate_all` | → typed actions | LLM output is outside input: check it |
| 8 | Ground | `grounding.ground_all` | actions + **Snapshot** → page targets | ids not on the Snapshot are refused, never executed |
| 9 | Safety | `safety.check` (rules in `approver.is_risky`) | actions + **Snapshot** → allow / ask / deny | one policy, fail closed, approval bound to the exact page |
| 10 | Execute | `runtime.execute` → `actions.execute_turn` | → results | side effects only here; actions after a navigation do not run |
| 11 | Verify | `verifier.check_turn` | page + `expect` + criteria → checked results | an action can say what success looks like; `done` can be checked against the goal |
| 12 | Progress | `progress.decide` | turn → continue / replan / complete / wait / stop | every outcome has a named next step |

Around the loop:

- **Events** (`events.py`): `EventLog.append(kind, **data)` keeps raw values in memory and writes a
  scrubbed JSONL line; subscribers (a UI) see each event as it happens; `events.read()` loads a file back.
- **Reducer** (`reducer.py`): `reduce(state, event) -> new state`, pure. `episode.rebuild()` replays a log.
- **Settings** (`settings.py`): read once at episode start (`Settings.from_env`), logged in the first
  `status` event. The loop never reads `os.environ`.
- **Human channel** (`human.py`): `answer()` delivers a later reply; `resolve_approval()` runs a held
  action only if the page's DOM hash still matches the one the person saw.
- **Memory writer** (`memory_writer.py`): runs after an episode, never during one.

## Events

| kind | written by | effect on state |
|---|---|---|
| `status` | `episode.move` | status, stop reason |
| `context` | runtime, first turn | hints (skills, memory) |
| `intent` | runtime | the turn's grounded actions become `proposed` |
| `safety` | runtime | audit only |
| `approval_requested` / `approval_resolved` | `human` | resolved clears `pending_approval` |
| `user_answer` | `human` | the answer joins the ask_user action |
| `targets`, `recovery`, `verify`, `progress` | runtime, hooks | audit only (read by failure analysis and UIs) |
| `outcome` | runtime | results → completed / failures, `step + 1` (not for a guard stop), held turns set `pending_approval` |
| `replan` | runtime (planning rule) | forget an unproven `done`, once |
| `plan` | (planner phase) | subgoal list |

`intent` and `outcome` keep the fields earlier logs had, so `replay.py`, `replay_html.py`,
`failure_analysis.py` and `hurdle.py` read old and new logs alike.

## Rules (invariants)

1. Only `Episode.emit` changes state, and only through `reducer.reduce`.
2. The Snapshot is frozen. Only the ContextBuilder derives a smaller view; grounding and safety read the Snapshot.
3. A click on a target the Snapshot does not hold never executes and is risky (fail closed).
4. No approver means no person: risky turns are refused. An approver returning `None` pauses the episode.
5. Every stop has a reason. Every turn ends in exactly one Task Progress decision.
6. The eval passes no success criteria to the agent, so scores are not helped by the answer key.

## What is still simple on purpose (the next phases)

- **Planner**: `planner.next_subgoal` still returns the task, then `done`; `state.plan` and the `plan` event are the slot for it.
- **Verifier**: step checks only run when an action carries `expect`; no policy emits it yet.
- **ContextBuilder**: no history summary yet; the budget only matters on pages with more than 200 elements.
- **Memory**: exact task + site matching.
- **Globals that remain** (set at start-up, not per episode): the action and composite registries
  (`actions._RUN`, `actions.COMPOSITES`), the redaction list in `logger` (it only grows, which is the safe direction),
  the local VLM's reply history (reset at step 0), and `config.LOG_PATH` as the default log path for a new `EventLog`.
- **Layout**: still flat modules; a package split comes after the phases above settle.
