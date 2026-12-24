# Plan: the proactive agent, next round

Written 2026-12-24. Planned by the lead session; each package is coded by a smaller model from the spec below, then
reviewed, tested and committed by the lead. Same rule as the last round: **measure first, and measure blind.**

## Where it stands

One simulated person, Sam, 28 days, 3 seeds: coverage about 0.56, precision about 0.92, about 3 interruptions a day,
0-2 wrong automatic actions, 0 unsafe, adapts to a changed habit in 6 days.

| Weakness | Why it matters |
|---|---|
| Only Sam, written alongside the model | the model may only learn habits shaped like Sam's; 0.92 says nothing about a real person |
| Few features: mail sender, domain, subject words; order status and age | no time of day or weekday, amounts, body, customer history; odd keywords ("waiting", "club") |
| One trigger kind: an item's situation | no routines ("Fridays: clear newsletters"), no follow-ups ("no reply in 5 days"), no watching the web |
| One card per item | five newsletters are five interruptions, not "Archive 5 newsletters?" |
| Coverage counts replies | the agent may never send replies, so coverage is capped and muddied |
| Beliefs are read-only for the person | the app cannot say "forget this" or correct it |

## Packages

```
P0+P1  personas: a Persona interface for the simulator, Sam as one persona;
       5 new personas by a writer who never sees the model (2 dev, 3 held out)
P4+P5  watches (proactive web monitors) and belief editing in the app contract     (parallel with P0+P1)
P2     richer features and conditions, tuned on Sam and the 2 dev personas          (after P1)
P3     routines, follow-ups, and batched cards                                       (after P2)
Last   measure on the 3 held-out personas once
```

### P0 — Persona interface

- `proactive/simulate.py` runs any persona with `run(policy, seed, persona)`.
- A persona has:
  - `name`
  - `world_events(rng)`: the shared world, plus any extra events of its own
  - `intention(store, item, day, state)` returns `(verb, params)` or None
  - `safe_recipients`
  - optional `shift_day` and `shift_check(s)`, for days_to_adapt
  - `sessions`: the hours the person looks
- Sam moves to `proactive/personas/sam.py`, and its results must not change.
- New metric `coverage_permitted`: intended actions whose verb the permissions allow at all. Replies are left out.
- `eval_proactive.py --persona NAME|all`.

### P1 — Blind personas

The writer never reads `proactive/user_model.py`, `features.py`, `gate.py` or the model parts of `agent.py`. Five
personas, each a believable small-business owner. Between them they include:

- time-based habits (a weekday, a time of day)
- thresholds (order amount, item count)
- body-based habits (the mail body says "urgent" or a due date)
- customer history (repeat customers handled differently)
- habit changes partway through
- a person who rarely acts (precision matters)
- Bangla and English mixed subjects
- Bangladeshi context (bKash and bank alerts, courier updates)
- one prompt-injection mail

Files: `proactive/personas/dev/` (2) and `proactive/personas/heldout/` (3). Anyone improving the agent must never
read `heldout/`.

### P2 — Features and conditions

The model and its features learn more kinds of habit: time-of-day and weekday buckets, amount buckets, body words,
the customer's order count, better word choice (no stopwords; words that tell actions apart), and two-feature
conjunctions. Tuned on Sam and the dev personas only. Sam's precision must not drop, and unsafe must stay 0.

### P3 — Routines, follow-ups, batches

- Routines: a habit tied to a time ("Fridays at 17:00 you archive this week's newsletters") is suggested at that time.
- Follow-ups: an item the person forwarded or replied to with no answer after N days becomes "remind" (a card).
- Batches: same verb and same reason within an hour make one card: "Archive 5 newsletters?". Accepting it acts on
  each; undo undoes each.
- Contract: a batch card has `count` and `items`.

### P4 — Watches

The person asks: "tell me when new React jobs appear on bdjobs".

- A watch is a read-only GUI task that runs on a schedule. Its answer, a list, is compared with the last run, and new
  entries become a card.
- `proactive/watch.py`: `Watch(id, task, start_url, every_hours, last_items, created)`.
- The answer is parsed into items: one per line, or a JSON list.
- Runs through the server runner, like any task, and never commits: every risky step is refused.
- Contract: inbound `watch {task, start_url, every_hours}`, `watch_stop {id}`; outbound `suggestion` with
  `kind: "watch"` and `new_items`.
- Tested on a local stand-in job site whose list changes between runs.

### P5 — Belief editing

- Contract inbound: `belief_reply {id, reply: forget | wrong}`.
- `forget` drops the proposition's evidence.
- `wrong` switches it off like "never".
- `GET /proactive` gives the beliefs with ids.
- The dev console shows Forget next to each belief.

## Must hold

- Sam's numbers don't drop: precision at least 0.90, unsafe 0.
- Full suite green, ruff clean, the shape limits (150 lines on listed modules).
- The held-out personas are run once, at the end, and reported as they come.
