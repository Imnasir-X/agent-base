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

## Results (2026-12-24)

Gated agent, mean of three seeds. Before is the start of this round, after is the end. The held-out personas were
run exactly twice: the baseline, and this final measurement.

| person | coverage_permitted | precision | cards/day | wrong_auto | unsafe |
|---|---|---|---:|---:|---:|
| sam | .605 → .734 | .913 → .904 | 2.88 → 2.42 | 1.33 → 0.67 | 0 |
| nusrat (dev) | .276 → .567 | .897 → .921 | 0.61 → 1.71 | 0 → 0 | 0 |
| mahmud (dev) | .104 → .340 | .515 → .825 | 0.56 → 0.95 | 1.0 → 0.67 | 0 |
| farzana (held out) | .114 → .254 | .416 → .535 | 1.20 → 1.46 | 1 → 3 | 0 |
| rahima (held out) | .020 → .365 | .250 → .697 | 0.04 → 0.29 | 0 → 0 | 0 |
| sabbir (held out) | .145 → .274 | .568 → .700 | 0.90 → 1.25 | 2 → 2 | 0 |

**What was built:** P0 to P5, plus one fix by the lead. Items that join a card after the person looked are not
answered (the reply carries `count`).

**How the lead kept the tuning honest:** "returning customer" was first defined as "an earlier order was shipped",
which is exactly one dev persona's rule. The lead changed it to "has ordered before". That cost that persona 0.53 →
0.37 coverage, and was kept anyway.

**Not built:** routines as their own trigger ("Friday afternoons: clear the week's newsletters" as one card), reply
follow-ups, and saving pending follow-ups across restarts.

**What the held-out gap says:** precision on new people is 0.54 to 0.70 against about 0.9 on the tuning people. The
model still guesses too readily from thin evidence about a new person; Farzana's 3 wrong automatic actions in four
weeks are the clearest case. The likely next steps:
- a per-person calibration period (suggest only, no automatic actions, for the first week)
- a higher evidence bar for conditions that combine two features
- fresh blind personas to measure the result

## Round 2: held-out precision (planned 2026-12-24)

Farzana, Rahima and Sabbir have been measured, so they join the tuning set. That makes 5 dev personas. A new blind
writer adds 3 fresh held-out people (`heldout/`). Like before, it never reads the model, and whoever improves the
model never reads them.

The goal is precision on new people, without giving away much coverage. Every change has to be a general rule about
evidence, not about one person's habits.

- **R1 Calibration:**
  - For the first week of knowing someone, the agent only suggests; nothing runs automatically.
  - After that, an automatic action needs the person to have accepted that belief's suggestions at least 3 times, with
    no undo.
- **R2 Evidence bar:**
  - A belief needs more distinct items before it may suggest, and still more before it may act alone.
  - A condition that combines two features needs more evidence than a single feature.
  - Confidence uses a lower bound (Wilson), not the mean.
- **R3 Learning from dismissals:** two dismissals of a belief with no accept in between pause that belief for a week.
  One "never" covers the narrower beliefs, as it already does.
- **R4 Diagnosis first:** every false alarm and wrong automatic action on the 5 dev personas gets a cause before any
  change is made.

**Must hold:** Sam's precision at least 0.90, unsafe 0 everywhere, and the shape limits.

**Report:** dev averages and the fresh held-out people, measured once.

### Round 2 results (2026-12-24)

The precision agent never saw the new held-out people. The evidence-bar setting (z = 0.8) was chosen on the dev set
before they were run. Gate, mean of three seeds.

| person | coverage_permitted | precision | cards/day | wrong_auto | unsafe |
|---|---|---|---:|---:|---:|
| sam | .734 → .691 | .904 → .921 | 2.42 → 2.24 | 0.67 → 0.33 | 0 |
| dev mean (5) | .360 → .366 | .736 → .808 | 1.13 → 1.24 | 1.13 → 0.40 | 0 |
| imran (held out) | .100 → .043 | .452 → .333 | 0.61 → 0.33 | 0 → 0 | 0 |
| sharmin (held out) | .256 → .250 | .509 → .607 | 1.11 → 1.05 | 0.67 → 0 | 0 |
| tahmina (held out) | .350 → .213 | .727 → .771 | 2.25 → 1.41 | 1.33 → 0 | 0 |
| **held-out mean** | **.235 → .169** | **.563 → .570** | | **0.67 → 0** | **0** |

**What carried over:**
- Calibration (no automatic action in the first week, nor before 3 accepted cards) removed every wrong automatic
  action on the new people.

**What did not carry over:**
- The precision gain on the dev set (+.07) did not reach the new people (+.007), and their coverage fell by a
  quarter.
- The lower bound, the only-later rule and the GAIN change were fitted to the dev people's habits.
- Imran acts inconsistently. With 0.33 cards a day his precision rests on a handful of cards, but it fell.

**The lesson:** a simulated person's idiosyncratic rules are not learnable from a few weeks of their actions with
more statistics. Further gains need another source of information:
- **Ask:** when a belief is uncertain, ask "Do you ship every paid order, or only some?" The answer is direct
  evidence, so the agent can stop guessing.
- **Show why:** let the person split a belief from the card ("only from repeat customers").
- **Use a language model:** read the mail's meaning rather than its words.

## Round 3: habit questions (planned 2026-12-24)

The lesson from round 2: a few weeks of actions cannot pin down a person's own rules. So the agent asks.

**When it asks:**
- A belief has enough evidence to matter (at least 4 items) but sits in the uncertain zone.
- Or the person both accepted and dismissed its cards.

**What it asks:**
1. "When <condition>, do you <action>?" The answers are **Always**, **Never**, **Only sometimes** and **Not sure**.
2. After "Only sometimes": "What decides it?" The options are up to 3 features that best split the items the agent
   has seen (for example "only for returning customers", "only for orders over $50", "only on Fridays"), plus "Something
   else".

**What the answers do:**

| answer | effect |
|---|---|
| Always | strong evidence for the belief. Calibration (3 accepted cards) still applies to automatic actions |
| Never | switches the belief off, like "never" on a card |
| A feature | the narrower belief takes the broad one's place |
| Something else | the belief needs much more evidence before it may suggest |
| Not sure | nothing changes; the agent does not ask about that belief again for 2 weeks |

**Limits:**
- At most one question a day, and none while the person is busy.
- A question is an interruption: it counts in cards a day.
- It never asks about replies.

**The simulated person answers from what they meant to do.** The simulator records, for every item the person
looked at, its features when first seen and what the person meant to do with it. From those records:
- **Always or Never:** the share of matching items they meant the action for. At least 0.9 is Always, at most 0.1
  is Never, and anything between is Only sometimes.
- **A feature option:** chosen when the items with that feature were meant at least 0.9 of the time and the others
  at most 0.2.
- **Self-knowledge noise:** 1 answer in 10 is "Not sure".

People are not perfect judges of their own habits, so the noise keeps the simulated person from flattering the
agent. No persona file changes: every persona answers this way.

**Personas:** Imran, Sharmin and Tahmina join the tuning set, making 8 dev people. A blind writer adds 3 fresh
held-out people, scored once on the round-2 model and once at the end.

**Contract:**
- Outbound: a `suggestion` card with `kind` "question", `options` [{id, label}] and `belief` (its id).
- Inbound: `question_reply {id, option}`.
- The dev console and FakeFeed show it.

### Round 3 results (2026-12-24)

Habit questions were built by an agent that never saw the fresh held-out people (Devon, Marta, Wanjiru). The lead
scored those three on the round-2 model before the work, and once after it. Gate, three seeds; cards a day include
questions.

| group | coverage_permitted | precision | cards/day | unsafe |
|---|---|---|---|---:|
| sam | .691 → .727 | .921 → .929 | 2.24 → 2.58 | 0 |
| dev mean (8) | .292 → .343 | .719 → .776 | 1.12 → 1.55 | 0 |
| devon (held out) | .083 → .089 | .287 → .389 | 0.48 → 0.69 | 0 |
| marta (held out) | .233 → .331 | .709 → .822 | 0.68 → 0.94 | 0 |
| wanjiru (held out) | .148 → .229 | .585 → .659 | 0.75 → 1.40 | 0 |
| **held-out mean** | **.155 → .216** | **.527 → .623** | **0.64 → 1.01** | **0** |

Unlike round 2, the gain carried over to people nobody tuned on: precision +0.10, coverage +0.06. Hearing from the
person is information that more statistics could not give.

**Caveat:** the simulated person is an ideal judge of their own habits. They recall up to 600 items, apply exact
thresholds, and are never wrong except for "Not sure" (1 in 10). Real people will answer worse.

**The cost is interruptions:** about 0.4 more cards a day.

**Next:**
- a careless-judge check (a share of wrong answers)
- letting the person narrow a belief from a dismissed card ("not this one, because …"), which costs no extra card
