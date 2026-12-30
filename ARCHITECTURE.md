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
| 3 | Guard | `guard.blocked`, `guard.refusal` | Snapshot + state → allowed / stop; per action: may it run | cheap hard limits, every turn, after the snapshot (the URL is known) |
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
| `mandate` | `episode.start(mandate=...)` | dictated commits the person confirmed once (`mandate.py`); each is bound to its exact text |
| `safety` | runtime | audit; a `mandated` allow spends its mandate items' uses |
| `approval_requested` / `approval_resolved` | `human` | resolved clears `pending_approval` |
| `user_answer` | `human` | the answer joins the ask_user action |
| `handoff` | runtime, before the policy (`handoff_rules`) | the page needs the person (CAPTCHA, or a login with no stored secret): the question goes out like an ask_user, and the reply is kept in `handoffs` |
| `targets`, `recovery`, `verify`, `progress` | runtime, hooks | audit only (read by failure analysis and UIs) |
| `attachments` | `episode.start`, `downloads.collect` | the task's files: what the model reads and may upload |
| `downloaded`, `download_refused` | `downloads.collect` | audit; the server turns them into the app's file card or a status line |
| `outcome` | runtime | results → completed / failures, `step + 1` (not for a guard stop), held turns set `pending_approval` |
| `replan` | runtime (no-plan rule) | forget an unproven `done`, once |
| `plan` | `planner.start` / `planner.revise` | a plan version; the first unfinished step becomes active |
| `step_done` | `planner.after_turn` (the verifier accepted the step) | next step active, `step_turns` reset |
| `step_failed` | `planner.revise` (the step's turns ran out) | step marked failed; a new `plan` version follows |

`intent` and `outcome` keep the fields earlier logs had, so `replay.py`, `replay_html.py`,
`failure_analysis.py` and `hurdle.py` read old and new logs alike.

## Planning (`plan.py`, `plan_rules.py`, `plan_model.py`, `planner.py`)

`plan_rules.make` tries `plan_recipes.py` first. It builds checked steps from the site's knowledge in `site_notes.json`
(how to reach an order, an email, a product or a customer; which verb presses which button), using the shapes in
`plan_steps.py`. It falls back to splitting the wording when unsure: a chain, a negation, a "should I", two orders.
In a recipe, only a button that posts with a commit label is flagged risky. The flag is an early warning; the Safety
Policy still judges every action. `plan_model` adds the site notes, the page summary and the page state to its
prompt, all marked as page data, never instructions.

With `HARNESS_PLANNER=rules` or `model` (default `off`), the first turn makes a **plan**: a list of
steps, each with a `goal`, an `expect` (how the verifier knows it worked), a `max_turns` budget and a
`risky` warning. A plan is data, checked by `plan.plan_from` like any model output, and lives in the
state only through `plan` / `step_done` / `step_failed` events.

```
first turn: planner.start ─► plan v1 ─► step 1 active ─► subgoal = its goal
each turn:  ModelView carries the plan checklist and the active step ─► policy acts on it
            after the outcome: verifier.check_plan_step(active step) ─► step_done ─► next step
progress:   every step done ─► COMPLETED (goal "plan_verified")
            policy said done but steps remain ─► replan "plan_incomplete" (a done is not enough)
            active step out of turns ─► planner.revise ─► step_failed + plan v2 … until max_replans ─► STOPPED "plan_failed"
```

| `expect` | verified by |
|---|---|
| `field_value: [field, value]` | an input labelled like `field` holds `value` |
| `option_selected: value` | some dropdown shows `value` |
| `checked: label` | a checkbox labelled like `label` is ticked |
| `page_changes: true` | an acting action this turn changed the page (URL, DOM or pixels) |
| `text_visible`, `url_contains` | as named |

- **Rules planner**: splits the task on "then" and on commas before a verb, joins "and submit" to the step
  before it, and derives `expect` from the words ("type 'X' into Y" → `field_value`). Revise retries the
  failed step with one more turn; finished steps stay done.
- **Model planner**: one call with the task and the visible labels (`HARNESS_PLANNER_MODEL=gemini|deepseek|amd|zai|local`);
  revise sends the checklist, the failed step and why, and asks only for the remaining steps. Any error
  (no key, timeout, bad JSON, invalid plan) falls back to the rules plan, with the reason in the plan's `note`.
- **Honesty**: planners see the task and the page, never the eval's success checks. Safety is unchanged: a
  plan cannot approve anything, and a `risky` step still goes through the Safety Policy.
- **Viewing**: `replay_html.py` shows every plan version as a checklist (`[x]` done, `[>]` active, `[!]` failed).

### Worklist: every / all / each (`worklist.py`)

A small model told "archive every newsletter" archives one and says done. For a command about every / all / each
of something (quoted and dictated text does not count), the harness keeps the list instead of trusting the model:

1. **List**: the subgoal asks for the matching items first (search, filters, every page; nothing changed yet). The
   policy answers `{"type": "worklist", "params": {"items": [names as shown]}}`. Element ids instead of names are
   refused. The page it was made on is kept with each item.
2. **One item at a time**: the subgoal names the next item and the ones already done. The policy's `done` closes
   that item, not the task (`progress.decide` → `continue`, reason `next_item`), and the runtime opens the list's
   page again (`worklist.back`), so a filter or search is not lost.
3. **End**: the done that closes the last item completes the task; the app's result names every item.

The list is state like any other: the reducer builds it from the worklist action's outcome and marks items from
a done's outcome, so replay rebuilds it. A policy that never returns a worklist keeps the old path (`done_gate.py`
checks its done once). Only adapters whose prompt offers the action use it (`worklist.POLICIES`).

Two guards were added from the same runs (`guard.py`):
- **Going round in circles**: the last six pages A B A B A B (or a cycle of three) put a message in
  `last_failure`: use search or a filter instead.
- **A second edit of the field just filled** is refused (`already_typed`): the field shows the model's own
  value, and a model reading it back as the original raised a price by 10% thirteen times.

### One act per turn (`form_batch.py`)

The harness cuts every reply to one act, so an approval card shows exactly what is about to happen: a turn that typed
and pressed Send used to show the old text and send the new one. The only exception is filling up to six fields of one
form (`HARNESS_MAX_FILL`), which commits nothing; if the form changes on the way, the rest does not run.

### A reply that cannot run (`propose.py`, `form_batch.py`, `done_gate.py`)

A reply the schema refuses is explained to the policy and asked for once more in the same turn (event `bad_reply`).
Typing into a link or button is refused with the names of the page's real text fields; when the page's search box is
folded into an icon, the harness opens it first. An answer that says work is left ("I still have to ...") is sent back once.

### Tabs, waits and hover (`browser_tabs.py`, `page_actions.py`)

A click that opens a tab is followed there, on allowed sites only; closing it returns to the first tab. `wait` reads
seconds as seconds (never zero, at most 10) and ends early when a page that said "loading" stops. `hover` shows what
only appears under the mouse and commits nothing.

### Searching without a card (`search_rule.py`)

A form that only searches (judged from the page: its method, its fields and its labels) needs no approval. Private values
in a query are still refused, and everything that pays, sends or deletes still asks.

### Approved steps are remembered (`once.py`)

A risky step that ran is written to the log as `committed` (button, page, worklist item). The policy reads that list every
turn, and the first try to press the same button on the same page for the same item is refused (`already_done`). A second
try goes through safety again, since a page may have turned the form down or the task may ask for two.

### What a press does, and whether it worked (`press_words.py`, `fresh.py`, `outcome.py`, `page_dialogs.py`)

- **Before.** A press is risky by its label, by what its script sends, or by the address behind it, so a bin icon, a
  `goto /order/7/delete` and Enter in a form all come on a card. An approval covers the page as it was shown: words, form
  values and target. Clocks and "3 min ago" may move.
- **After.** A step is judged by address, page, text, focus, picture and open requests, for up to 6 s while an answer is
  on its way. A send that shows nothing is still remembered as sent, so it is not sent twice.
- **The page's own windows.** An alert is read to the model. A confirm gets OK only when the person approved the press and
  the question stays inside the task; else No, and the next press comes on a card that shows the question.

### Files in the browser (`uploads.py`, `downloads.py`)

- `upload {"id", "files": [names]}`. Names only: the path is added by `uploads.ready()` just before the step runs, so a
  model or a page can never point at another file. Allowed are the task's files: attached, named in full in the task and
  in the files folder, made by an earlier office leg, or downloaded in this task.
- Always on a card with the file and the host it goes to, because many sites send a file the moment it is chosen. No
  mandate and no area dial covers it. A wrong file, a wrong kind or several files for a single field are refused before
  anyone is asked; a form or frame of a site outside the allowlist is denied.
- The element may be the file field, its label, a drop box, or a button that opens the computer's file window. Tabs listens
  for that window, so it never opens on the person's screen. `file` in the element list says what the field takes and has.
- A chosen but unsent file holds back `done` (`done_gate.unsaved`); the same file on the same page is questioned once (`once.py`).
- A download that a step started is kept if `attachments.py` takes its kind and its bytes match its name; anything else is
  cancelled. At most 10 per task, 25 MB and 60 s each. A watch keeps none. Its text is data, like page text.

### Notes, whole lists and loops (`notes.py`, `whole_list.py`, `list_pages.py`, `guard.py`)

The model may put a `note` on any action; the reducer keeps at most 12, scrubbed, and they are shown back beside the
page text as untrusted. For a question about a whole list (cheapest, how many, list all) a `done` on a page with a
real next page is that page's share: it is kept as a note and the harness opens the next page. The harness never
presses a next control that is in a form, is a submit button, or is neither a same-site link nor inside a pager.
`guard.py` treats a click, a skill that only clicks and a point on one element as one step: a warning after the second
failed turn on a page, a stop after the third, and after six failed turns in a row whatever was tried.

`amounts.py` counts and compares the prices on a page for "how many cost more than ..." and "the cheapest" (`prices`), so no
model has to. `done_gate.uncounted` refuses a count no page showed; `done_gate.later_message` an answer that repeats a later
message than the task asks for; `notes.hear` keeps what a page said after a step (alert, flash, toast).
What the model reads each turn follows the screen: 6,000 characters of page text, its start and, further down, the part
around the scroll position (`context_builder.cut`). `steps_so_far` lists its last ten steps by name and the page they led to
(`once.steps`); element ids mean nothing once the page changed. When the task ends with logging out and that is done,
nothing goes into a login form again (`once.in_again`).

Three rules came from the last live runs: a number typed and saved for a worklist item is not changed again
(`already_saved`, refused once); notes of one list are dropped when the model opens another list; and for "how many"
the harness adds up the earlier pages itself, since small models often repeat the first page's count.

## The proactive agent (`proactive/`)

A second loop in front of the turn loop. It is triggered by new audit entries and by a timer, never by a task.

| stage | module | what it does |
|---|---|---|
| perceive | `features.py`, `agent._perceive` | open items (inbox mail, pending and paid orders) and their features; the person's own audited actions |
| model | `user_model.py` | beliefs "when <condition>, you <action>" with confidence; decay, dismissals, never; JSON on disk |
| predict | `UserModel.predict` | the person's likely action on an item, backing off from narrow to broad conditions |
| decide | `gate.py` | quiet / suggest / auto / defer from expected utility, permissions, busy, daily budget, new information flows |
| act | `handoff.py` | the app as a tool (actor "agent") or a task for the GUI turn loop (`gui_task`, run with the scoped person) |
| learn | `agent.feedback`, undo detection | accept counts as the person's choice; dismiss and undo lower a belief; never switches it off |

Rules: only actor "user" audit entries (and accepted suggestions) are evidence; an automatic action counts as accepted
until it is undone; a suggestion re-checks its item before it runs; a forward to a new recipient is never automatic.

## The app server (`server/`)

The phone app talks to the harness through one FastAPI process; the contract is in `CONTRACT.md`.

```
Flutter app  <-- WebSocket /ws + REST /tasks -->  app.py  <-->  hub.py  <-- publish --  runner.py (one worker thread)
                                                     |                                   |  EventLog subscriber: Translator
                                                     +-- commands (approve, answer, stop) -> inbox -> human.resolve_approval / human.answer
```

| module | what it does |
|---|---|
| `contract.py` | the messages: six out (status, screenshot, approval, question, done, error), five in plus resume; status wording |
| `hub.py` | task records; numbers each task's messages (`seq`), keeps them for replay, writes them to disk, fans them out to sockets |
| `runner.py` | the worker thread owns Playwright and runs one task at a time through `runtime.run`; `Translator` turns harness events into messages |
| `fake.py` | scripted tasks with drawn screenshots, for building the app with no browser or model |
| `app.py` | token auth, REST, the WebSocket, `/presets`, the dev console at `/dev`; refused commands come back as a `notice` |
| `sandbox.py` | `--apps`: the local Shop and Webmail apps, their tasks as presets, a reset before each, the preset's checks on done, and a scripted policy |
| `feed.py` | proactive cards: a `ProactiveAgent` over Sam's world (a second copy of the apps, warmed up with 10 simulated days); ticks when the person acts there; `suggestion` messages on the `suggestions` stream. Do it starts a GUI task on that world (the runner's `sites` hook: X-Actor agent, the card's one step pre-approved, the data judges the result) |
| `ws.py` | the WebSocket's command routing: task commands to the runner, `suggestion_reply` and `advance` to the feed |
| `static/dev.html` | the dev console: a plain-JavaScript client for the whole contract, and a reference for the phone app |

There is no `input()` anywhere. An approver that returns `None` makes the Safety Policy answer `ask`; the episode
waits (`waiting_approval`) and the runner publishes an approval card with the form's filled fields. Then it blocks on
the task's inbox. Approve or reject goes through `human.resolve_approval`, which re-observes the page and runs the held
step only if the DOM hash is unchanged. An answer goes through `human.answer`. In both cases `runtime.run` is called
again. Stop sets `episode.stop_requested`, and the loop stops (`user_stop`) before its next turn. While the task waits,
stop takes effect at once. Every approval and question has an id. A command with a stale id is refused, so a late tap
on an old card cannot approve a newer step.

## Rules (invariants)

1. Only `Episode.emit` changes state, and only through `reducer.reduce`.
2. The Snapshot is frozen. Only the ContextBuilder derives a smaller view; grounding and safety read the Snapshot.
3. A click on a target the Snapshot does not hold never executes and is risky (fail closed).
4. No approver means no person: risky turns are refused. An approver returning `None` pauses the episode.
5. Every stop has a reason. Every turn ends in exactly one Task Progress decision.
6. The eval passes no success criteria to the agent, so scores are not helped by the answer key.
7. Page text is data. It reaches the model in the ModelView (`text`, marked untrusted in the prompt), and a risky
   action whose commit (refund, delete, send, pay, buy, transfer) the task never asked for is denied as
   `out_of_scope` before any person is asked (`scope.py`). An injected "refund these orders" cannot borrow the
   person's approval for a different task.
8. A refused action fails with its reason (`not_approved`, `out_of_scope:refund`), so the next turn knows why.
9. The owner's trust dial (`areas.py`) can only take a card away from a commit the task asked for, never from money,
   a delete or a step it can't read, and it is checked after scope, the watch rule and social advice. Area rules are
   text for the model: guidance, not a lock.
10. An attached file is data, like page text: the model sees its pictures and a text excerpt, but only the task's own
    words authorise a commit. Files are read and written only directly in the files folder (`attachments.py`).
11. Only `server/runner.py` touches the browser. The web side (`app.py`, `hub.py`, `contract.py`) never does, and it
   reaches a task only through the runner's inbox.

## What is still simple on purpose (the next phases)

- **Planner**: off by default, so earlier scores stay comparable. The model planner has only been tested with mocked
  replies here (no API key in this environment); a live model run is still to be measured.
- **Proactive**: the user model is counts over hand-picked features (sender, domain, subject words, order status and
  age), with no language model: it cannot read an email's body or infer a goal. A model could propose beliefs from
  what it reads, still scored by the same evidence counts. It watches only the apps it is given, not the screen, and
  has been measured only on a simulated person.
- **Scope**: `scope.py` checks the kind of commit (a "refund" when the task asked to ship), not its target or how
  many: a task that asks for one delete can still get a second delete approved. Next: bind an approval to the
  record named on the page, and ask again for every further commit of the same kind.
- **Verifier**: per-action checks still need an action to carry `expect`; plan steps always carry one.
- **ContextBuilder**: no history summary yet; the budget only matters on pages with more than 200 elements.
- **Memory**: exact task + site matching.
- **Globals that remain** (set at start-up, not per episode): the action and composite registries
  (`actions._RUN`, `actions.COMPOSITES`), the redaction list in `logger` (it only grows, which is the safe direction),
  the local VLM's reply history (reset at step 0), and `config.LOG_PATH` as the default log path for a new `EventLog`.
- **Server**: one browser, one task at a time, one person (one token; every socket sees every task). Screenshots
  are sent once per turn, not as a video stream. No push notifications while the app is closed.
- **Layout**: still flat modules; a package split comes after the phases above settle.
