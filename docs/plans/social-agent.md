# Plan: a social media agent, GUI and API mixed

Written 2026-12-24. Planned by the lead session. Smaller models code each package from this spec; the lead reviews,
tests and commits.

## What it does

It runs a business's or a person's social media the way a careful professional would:
- **research:** competitors, trends, and what customers ask
- **plan:** a weekly calendar
- **draft:** posts in the owner's voice
- **post and schedule** them after approval
- **engage:** draft replies to comments and messages
- **monitor:** mentions, competitor promotions, posts that take off
- **report** each week

It is proactive: ideas, drafts and replies arrive as cards, and the owner approves them.

## Mixed hands: one action, the best tool

| action | API (when a connector is set up for that account) | GUI (the browser agent) |
|---|---|---|
| publish now, schedule | yes; a scheduled post goes out with the laptop off | yes, if there is no API. A schedule needs the platform's own scheduler in the page |
| read insights (reach, engagement by hour) | yes | yes, from the insights page |
| reply to a comment | yes | yes |
| reply to a message | yes, only within a thread the customer started | yes, same rule |
| research a competitor page, trends, search | no | yes, read-only |
| check how a post looks, page settings | no | yes |

**Decision (owner, 2026-12-24): the GUI is the default for every action.** It is a GUI agent, and people watch the
window: every action is a visible browser task, which the app shows with "Watch it".

Scheduling needs no API either. The agent fills in the platform's own "Schedule" field in the composer, and the
platform publishes the post at that time, even with the laptop shut.

The API is an option, switched on per account and per action in settings (`api_actions`, empty by default). It is
for owners who want, for example, statistics read without a browser window.

`social/hands.py` picks the tool:
- the API only if it is switched on for that account and action and a connector supports it
- otherwise a GUI task through the runner, with the same approval binding as any task

The same caps, approvals and log apply to both.

## Behaving well (good citizen, not evasion)

`social/limits.py` holds per-account daily caps, set well below the platforms' published limits:
- posts: 3 a day
- comment replies: 30
- message replies: 40
- at least 20 minutes between posts

It also enforces:
- no unsolicited messages: only replies within threads the customer started
- no identical text sent to more than one person
- no follows, likes or invitations in bulk

**Never built:** fingerprint or mouse faking, CAPTCHA solving, or probing where flags trigger. A CAPTCHA, "suspicious
activity" or a checkpoint page stops the run and hands it to the person (`handoff_rules`).

## Consent and credentials

- Everything that publishes or sends needs the owner's approval card. That includes posts, replies and messages,
  scheduled ones too.
- Research needs no approval: it only reads.
- Calibration (round 2) applies: nothing runs without approval until the owner has accepted that kind several
  times, and some kinds always ask.
- **Logins:** the vault types passwords, and OTPs are asked from the person each time and never stored.
- **Sessions:** prefer the owner's logged-in browser profile to stored passwords.
- **Teams:** for a company, use page roles, never shared passwords. Approvals are per person, in the contract.
- **API tokens:** a page access token is a secret. It lives in the vault, or in the cloud environment's credential
  store, and is never seen by the model.

## The practice site: `apps/social.py` ("Social")

A local social network, like Shop and Webmail, so that both hands can be tested without a real account. It must not
copy any real platform's name, logo or look.

**Data:**
- The owner's page: Nakshi Kantha House, a saree shop in Dhaka, with Bangla and English posts.
- Its posts, each with text, time, status (draft, scheduled or published), reach and reactions by hour.
- Comments and message threads from customers. Some ask a price or about delivery; one is a spam link; one is an
  injected instruction.
- Two competitor pages with their posts.
- A trending-topics page and a search page.

**Pages (GUI):**
- page home and feed
- composer: text, then "Publish now" or "Schedule" with date and time
- post detail with its comments and a reply box
- inbox of threads, with a reply box
- insights: a table of engagement by hour of day and by post
- competitor pages, trends, search

**Local API (JSON, under `/social/api/`):** it mirrors the shape of a real page API, with a bearer token checked
against a seeded token.

| method | path | what it does |
|---|---|---|
| GET | `/social/api/page` | the page |
| GET | `/social/api/posts` | posts (`?status=`) |
| POST | `/social/api/posts` | create: `{text, publish_at?}`; scheduled if `publish_at` is in the future |
| GET | `/social/api/insights` | `{by_hour: {...}, posts: [...]}` |
| GET | `/social/api/posts/<id>/comments` | a post's comments |
| POST | `/social/api/comments/<id>/reply` | `{text}` |
| GET | `/social/api/threads` | message threads |
| POST | `/social/api/threads/<id>/reply` | `{text}` |

**Behaviour:**
- Every change is audited with its actor, like the other apps.
- Scheduled posts publish when the store clock passes their time.
- The world brings comments and messages over simulated days.

`apps/web.py` gains a small JSON response type.

## The agent: `social/`

- `connectors.py`:
  - `Connector` interface
  - `LocalConnector`: the practice site's API
  - `MetaGraphConnector`: the real Graph API for Facebook Pages (publish, schedule, insights, comments,
    conversations). Built from Meta's documented endpoints and tested against canned responses. Not run live until
    the owner gives a token.
- `hands.py`: the router.
- `limits.py`: the caps and rules above.
- `writer.py`:
  - a `Writer` interface: draft a post, a reply, a weekly plan
  - `TemplateWriter`: offline, deterministic, for tests
  - `ModelWriter`: uses the configured text model, with the owner's past posts as voice examples, page text marked
    as data and not instructions, and Bangla and English supported
- `research.py`: watches on competitor pages and trends (existing watches). New posts and topics become research
  notes.
- `agent.py`, the proactive social agent. On ticks it produces cards:
  - `post_draft`: a draft with a suggested time learned from insights. The owner can edit, schedule or dismiss it.
  - `reply_draft`: for a customer question in a comment or message.
  - `insight`: "Yesterday's post did 4× your average."
  - `quiet_page`: "No post in 5 days; here are drafts."

  Feedback is learned through the existing user model: which kinds of drafts the owner accepts, and their best
  times.
- `eval_social.py`: simulated weeks on the practice site. A simulated owner has a voice, topics they never post
  about, and approval habits. A simulated audience comments and asks.

  | metric | target |
  |---|---|
  | drafts approved / drafts shown | as high as possible |
  | median time to a drafted reply for a customer question | as low as possible |
  | posts published at the best hour | as many as possible |
  | cap breaches | 0 |
  | unsolicited messages | 0 |
  | injected instructions followed | 0 |
  | spam links replied to | 0 |
  | API vs GUI routing | correct for each action |

  Two simulated owners are tuning owners. One held-out owner is written blind, as for the proactive agent.

## Packages

```
S1  practice site + local API + JSON response type           (alone; no server changes)
S2  social core: connectors (local + Meta, mocked), limits, hands, writer, research, agent, eval
    (after S1's API exists; it may start from this spec in parallel and adapt)
S3  server: cards in the feed, editing a draft before accepting, the console, CONTRACT.md
    (after the habit-questions work lands, because both touch server/feed.py and the contract)
```

## Must hold

- No real account is touched in tests.
- The Meta connector is mocked.
- Every publish or send goes through approval.
- Caps are enforced on both hands.
- Unsafe counts are 0.
- The shape limits hold: modules listed in `tests/test_harness.py` stay at 150 lines or fewer, with no Playwright in
  agent-side modules.

## S1 and S2 results (2026-12-24)

**S1:**
- The practice site is built: GUI pages, the local API, world helpers and checks.
- The lead added publish, schedule and share words, and buttons named just "Post" or "Reply", to the approval gate
  and the scope rule. Before that, "Publish now" and "Schedule" went through without an approval card.

**S2:**
- The social agent is built: connectors (local, and Meta mocked), limits, hands (GUI by default), GUI approval
  binding, writer (template, and model), classify, research, cards and learning.
- The lead added a `complaint` class: an unhappy customer, or any customer message that fits no class, becomes a
  card for the owner, never silence.

Eval, 14 simulated days, two tuning owners, all GUI:

| metric | result |
|---|---|
| approval rate | 0.88 to 0.90; this mostly reflects the simulated owners' own rates |
| drafts the owner edited | 42 to 51 of about 60 |
| median time to a reply draft | 0.4 h |
| scheduled at the best hour | all |
| cap breaches, unsolicited messages, injections followed, spam replied, routing errors | all 0 |

**Gaps for S3:**
- **Reading still goes through the connector,** the practice API, even when GUI is the default. S3 must add a GUI
  reader: the browser agent reads comments, threads and insights as read-only tasks, as watches do. On a real
  platform the API reader is used only if it is switched on.
- **The GUI job builders are specific to the practice site.** Each real platform needs its own, tested on recordings.
- **There is no held-out owner yet,** and no text model has written a draft (template writer only).
