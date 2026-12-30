# App ⇄ server contract

The Flutter app and the agent server agree on the messages below. Nothing else crosses the wire.
The six server messages and five app commands are the ones in the Mini Hark plan. The fields this
file adds to them (ids, `seq`, `ts`, `verified`, `reason`, `retryable`) are needed for the app to
match a reply to its card, to reconnect without losing anything, and to choose between Retry and Done.

## Run the server

```bash
pip install -e ".[server]"
```

```bash
python -m server --fake
```

```bash
python -m server --apps
```

There are three modes:
- **`--fake`** plays made-up tasks (no browser, no model), so the app can be built against a real socket from day
  one.
- **`--apps`** (sandbox) runs real tasks in a real browser against the local Shop admin and Webmail apps. A scripted
  policy stands in for the model, so real approval cards, questions and results come through. Add `--policy model`
  to use the configured model instead.
- **Neither flag:** tasks run in a real browser on real sites with the configured model.

The server prints its address and token, for example:

```
agent-base server (fake) on http://127.0.0.1:8765
  Dev console: http://127.0.0.1:8765/dev#token=Qe3...
  WebSocket: ws://127.0.0.1:8765/ws?token=Qe3...
```

By default it listens on this computer only. For a phone, start it with **`--phone`**: it listens on the laptop's
Wi-Fi address (such as `192.168.1.20`) over `https`/`wss` with the laptop's own certificate, keeps one 32+ character
token, and prints a QR code (`server/pairing.py`). (`--lan` with `--tls CERT KEY` brings your own certificate;
`--lan` alone is plain text and prints a warning.)

### Pairing the app (`--phone`)

The QR code holds one link:

```
https://192.168.1.20:8765/app#token=<token>&pin=<pin>
```

- **Address and token**: keep both (secure storage). REST and the WebSocket use them as below.
- **`pin`**: the base64url SHA-256 of the server's public key (its SubjectPublicKeyInfo, DER), 44 characters.
  The certificate is the laptop's own, so no phone trusts it by default. Accept it only when the pin matches: in
  Flutter, a `badCertificateCallback` (or a `SecurityContext` with the certificate fetched once) that hashes the
  presented certificate's public key and compares it with `pin`. Reject everything else. The key is kept, so the
  pin stays the same across restarts, new Wi-Fi addresses and renewals; a different pin means a different server.
- A browser opening the link warns once (the certificate is unknown to it); the server prints the certificate's
  fingerprint to compare.

The **dev console** at `/dev` is a working web client for this whole contract. It has the chat, the live browser,
approval and question cards, result and error cards, Stop, Retry, the task list and presets. Open it in a laptop
browser to test without the phone app. Its source (`server/static/dev.html`, plain JavaScript) is a reference for
every message.

With `--phone` or `--lan`, the phone and the laptop must be on the same network. `--phone` keeps its token in
`DATA/tls/token`; otherwise set `HARNESS_SERVER_TOKEN` to keep one between restarts. The app stores the address and
token in Settings.

In fake mode, words in the task pick the ending: `quick` skips the question and approval, and `fail` ends with an
error, and `pay` makes the approval a payment (`weight: "money"`, a slide to confirm). Every other task asks a question, asks for one approval, then finishes. `HARNESS_FAKE_DELAY`
(seconds, default 0.8) sets the pace.

## Connection

- One WebSocket: `ws://<host>:<port>/ws?token=<token>` (or an `Authorization: Bearer <token>` header).
  A wrong token closes the socket with code **4401**: show "Check the token in Settings".
- Every message is one JSON object with a `type`.
- A connected app receives every task's messages. Route them by `task_id`.
- The server sends messages in order. `seq` counts from 1 within each task, so a gap means you missed some:
  send `resume`.

## Server → app

Every one of these also carries `task_id` (string), `seq` (int) and `ts` (unix seconds, float).

| type | fields | the app shows |
|---|---|---|
| `status` | `text` | the status line on the live browser card |
| `screenshot` | `image`: base64 JPEG, 720 px wide | the live browser card; password fields come blacked out |
| `approval` | `id`, `action`, `fields` {label: value}, `url`; optional `advice`, `weight` | approval card: "<action>?", the fields as rows, Reject / Approve. With `advice`, the agent's view comes first (see "Advice before a social commit"). With `weight` (`"money"`: pay, buy, refund, transfer, place order; `"delete"`), Approve is a **slide to confirm**, not a tap (see below) |
| `question` | `id`, `text`, `login`? | question bubble; the next thing typed is the answer. With `login`, a login card (below) |
| `done` | `result`, `verified` (bool), `checks`? (list) | the receipt (below); with `verified` false, "not checked". In the sandbox, `checks` lists the preset's failed checks (empty when it passed) |
| `error` | `text`, `reason`, `retryable` (bool) | error card; a Retry button only if `retryable` |
| `handoff` | `specialist`, `label`, `leg`, `legs`, `task`, `why`, `files`?, `note`? | the specialist chip; with `legs` > 1, "leg of legs", the part of the task and what was handed over (see below) |
| `file` | `name`, `size`, `kind`, `modified`, `made`, `downloaded`? | a file the agent made (a new version, a converted file, a report) or downloaded from a website (`downloaded: true`): a card with an Open button (see "Files both ways") |

`done` and `error` are final: nothing more comes for that task.

Rows the server may add to an approval's `fields`: **Goes to** (the form sends to another site than the page shows) and
**The page will ask** (the question of the page's own confirm window; Approve answers it with OK).

### The receipt (built from the messages above)

Nothing new crosses the wire for it; the app builds it, and the Flutter app should too. While a task runs, the
live browser card shows what it is doing: no list of steps.

- **Receipt** (instead of a plain "Done."): the `result`; one row per approval that went through (its `action`, its
  field values, and the time of the `status` that followed it); "Checked on the page" when `verified`, the failed
  `checks`, or "Not checked: have a look before you rely on it"; and the first and last screenshots as Before and
  After (tap one to see it full size).
- **Slide to confirm** (an approval with `weight`): a track with a thumb, "Slide to refund" (or pay, buy, transfer,
  delete); a line over it says "This moves money" or "This can't be undone". Dragged to the end it sends `approve`;
  let go early and it springs back, nothing sent. With a keyboard: focus the thumb, then End (or → to the end). Don't
  stays a plain button. Money and deletes always ask (they are never mandated), and a slide is hard to do by accident.
- **An approval once decided** shrinks to one line ("Approved Send · karim@… · Re: …"); the receipt keeps what it was.

Examples:

```json
{"type": "status", "task_id": "2e691de5d5", "seq": 4, "ts": 1797375862.74, "text": "Typing 'React'"}
{"type": "approval", "task_id": "2e691de5d5", "seq": 9, "ts": 1797375862.77, "id": "a9", "action": "Search",
 "fields": {"Keyword": "React", "City": "Dhaka"}, "url": "https://jobs.example.com/search"}
{"type": "question", "task_id": "2e691de5d5", "seq": 6, "ts": 1797375862.75, "id": "q6", "text": "Which city should I search in?"}
{"type": "done", "task_id": "2e691de5d5", "seq": 12, "ts": 1797375862.88, "result": "Found 3 jobs ...", "verified": false}
{"type": "error", "task_id": "2e691de5d5", "seq": 7, "ts": 1797375863.10, "text": "Stopped.", "reason": "user_stop", "retryable": true}
```

`error.reason` values:
- `user_stop`: stopped by the app
- `not_approved`: a step was rejected (fake mode)
- `budget_exhausted` / `step_limit`: ran out of steps
- `repeated_failure`
- `model_error`
- `bad_address`: the start address is not a web address (not retryable); `site_unreachable`: the site did not open (retryable). `text` says why in plain words
- `model_unavailable`: the model's API stayed busy or its daily limit is used up. Nothing was done; show the text and
  a Retry button for later
- `plan_failed`
- `domain_blocked`: the start site is not allowed
- `file_missing`: a file the task names is not in the office files folder, or was named with a folder
- `office_unsupported`: no text model is set and the model-free office rules don't cover that change
- `read_only`: a watch run needed a person
- `crashed`
- `server_restart`

`domain_blocked`, `file_missing` and `office_unsupported` are not retryable.

### A login page: the login card (`question` with `login`)

When a task reaches a login page and the vault holds nothing for that site, the question carries
`"login": {"host", "user", "password"}`: the site, and the names its username and password will have in the vault
(never values). Show a card with two fields and two buttons:

- **Save and log in** sends `{"type": "login", "task_id", "question_id", "username", "password"}`. The server saves
  both in the OS store (Windows Credential Manager), tied to that site and its www twin, sends the status
  "Saved your login for <host> in the vault. Signing in.", and the agent signs in with them. Every later task on that
  site finds them and is not asked again, nor for the press on Log in (`signin.py`); a `status` "Signing in to <host> with
  your saved login" says so. Say on the card that saving means this. Clear both fields once sent; never store them in the app.
- **I logged in myself** sends an ordinary `answer` with `"done"` after the person logged in in the browser.

Send `login` only from the laptop itself (`localhost`) or over `--phone`/`--tls` (`https`/`wss`): from another device on
plain http the server refuses it with a `notice` (and the card should show only "I logged in myself"). A refused or
failed save (`notice` with `ok: false`) leaves the question waiting: open the card again. A wrong password saved
this way is removed in Settings → Accounts and vault (`DELETE /vault/{name}`); the card then appears again.
A one-time code is never saved: it is new each time, so it comes as a plain `question`.

```json
{"type": "question", "task_id": "2e691de5d5", "seq": 9, "ts": 1797375864.02, "id": "q9",
 "text": "Please log in to www.bdjobs.com in the browser, then reply done.",
 "login": {"host": "www.bdjobs.com", "user": "BDJOBS_USER", "password": "BDJOBS_PASSWORD"}}
```

### Dictated commits: one confirmation card (`mandate`)

When the task itself says what to publish or send ("Post 'We open at 9' on the page and reply 'Thanks!' to
Karim", "Reply to Karim with: Received, thanks."), the server sends **one** `approval` card before the browser
starts working, with `id` = `"mandate"`, `mandate` = `true`, `action` = "Do what you dictated, without asking
again", and `fields` = one row per dictated commit (`"1. Post": "We open at 9"`, `"2. Reply to Karim": "Thanks!"`).
It is an ordinary approval card, so the app needs no new widget:

- **Approve:** those commits run without more cards. Each is bound to its exact text, its kind of button
  (Post or Publish, Reply or Send ...) and its named person or page, and runs once. A status line says
  "Doing what you dictated (you approved it at the start)".
- **Reject:** the task runs, and every commit asks as before.
- **Stop:** ends the task.

Anything the person did not dictate still gets its own approval card: other text, a second post, another
recipient, Schedule instead of Publish, or text taken from a web page. Pay, buy, delete, refund and transfer can
never be dictated past their card. `HARNESS_TRUST_DICTATION=1` on the server skips the confirmation card. A watch
is never mandated.

### Advice before a social commit

When the social specialist is about to post, schedule or reply, it first reviews the step against good practice and the
company's rules (`social/advice.py`, rules in `DATA/company_rules.json`, written by the account owner):

| Level | What the app shows |
|---|---|
| ok | the usual approval card |
| advise | the approval card with `advice` {`level`, `title`, `reasons` [..], `evidence`, `suggestion`}. Show it above the buttons; label them "Take advice" (reject) and "Do it anyway" (approve). `evidence` is from the account's own record, or says it is general guidance |
| owner | no card: a status line "Refused: <company rule> ..." and the step is not done. Only the owner changes the rules file |
| never | no card: refused for everyone (the same text to several people, a comment answered twice, an empty text) |

Every "Do it anyway" and "Take advice" is logged in `DATA/social_overrides.jsonl`. A dictated post (the mandate card)
is reviewed before the card is shown: advice is a "Before you confirm" row, and an item a rule refuses is a "Not
covered" row and leaves the mandate.


### The weekly social review

`GET /social/review` is a look-back over the last 7 days, from the account's own record: what the agent sent, the days
that went past the posting line, and the advice given with what the person chose. Show it as one card on Home when it
is not `{}`; refresh it after a task ends. In `--fake` mode it is always a full sample week, to build the card against.

`{"week": "2026-12-20 to 2026-12-26", "posts", "replies", "line", "days_past_line": ["2026-12-22"],
"advice": {"anyway", "took advice", "shown on the mandate card"}, "reach": null | {"calm", "busy", "calm_posts",
"busy_posts"}, "lines": ["9 posts on 4 days, 14 replies.", ...], "finding": "...", "nudge": "" | "Next week: ..."}`

Show `lines` as written, then `finding` in a quieter style, then `nudge` if it is not empty. `reach` compares the
account's measured posts on busy days (past the line) with the other days over the last 4 weeks, only when there are
at least 2 on each side; otherwise it is `null` and `finding` says there is not enough data yet. Nothing is praised or
blamed, and no number comes from outside the account.

### Rules and trust per area (`GET` / `PUT /areas`)

The owner splits their work into areas (Support, Content, Sales, Research, Finance, or their own), each with:

- `name`, and `sites`: host names, or a host and a path (`shop.example.com`, `127.0.0.1/shop`). A subdomain counts;
  the port does not.
- `words` (optional): task words that mean this area (`refund`, `invoice`). They pick between two areas on one site,
  and bring an area's rules to a task that names no site.
- `rules`: the owner's own words, up to 1500 characters. The model reads them every turn. They guide it; they do not
  lock anything.
- `dial`: what may run without an approval card. This is enforced by the server, on the page the step is on:

| `dial` | Label | What runs without asking |
|---|---|---|
| `draft` | Draft only | nothing: every commit is refused, no card. Status: "Left it for you: Support is set to Draft only" |
| `ask` | Ask every time | nothing: every commit gets a card (the default, and the answer on a page no area covers) |
| `edits` | Changes alone | a change inside the site (Save, Mark as shipped, Update); a send asks |
| `alone` | Works alone | changes and sends the task asked for |

A step that runs this way sends the status "Going ahead without asking: Shop is set to Changes alone".
**The floor, whatever the dial:** pay, buy, refund, transfer, place order and delete always get a card (the slide);
so does a step whose kind can't be read (a raw screen point, a skill, a site-flagged button). A commit the task never
asked for is still refused, a watch still only reads, and social advice still comes on its card. A task in a
Draft-only area gets no mandate card. Two areas on one page: the task's words choose, otherwise the more careful dial.

`GET /areas` → `{"areas": [...], "levels": [{"id", "label", "says"}]}`; `says` is the line to show under the dial.
`PUT /areas` with `{"areas": [...]}` → the same shape, saved; 400 with a reason to show (a missing name, two areas with
one name, a bad site, an unknown dial). The file is `DATA/areas.json`; new tasks read it when they start. Only the
owner changes it: the agent has no way to.

## Files both ways

Everything goes through one folder on the laptop, the files folder (`DATA/files`, or `--files`). It is the folder the
office specialist works in, so an attached `plan.xlsx` can be edited by name and its new version opened from the app.

**Attaching.** Upload each file first, then start the task with their names:

1. `POST /files?name=receipt.png` with the file's raw bytes as the body (not a form) →
   `{"name", "size", "kind", "modified"}`. Use the `name` that comes back: it is "plan (2).xlsx" when another file
   already has that name. Errors are 400 (or 413 over 25 MB) with a `detail` to show.
2. `start` with `"files": ["receipt.png", ...]` (at most 10). The task's record keeps them (`GET /tasks` → `files`), so
   show them under the person's message. The first status says "Got what you attached: receipt.png".

What is accepted: pictures (png, jpg, webp, gif), PDF, Word, Excel, PowerPoint (docx, xlsx, pptx), and txt, md, csv,
json, tex. A file must really be what its name says (a renamed web page is refused). Videos are refused for now ("the
agent can't watch them"), and so are web pages, SVG and programs. A name loses any folder part and odd characters.

What the model gets: up to three pictures, after the screenshot, and a text excerpt of each document (3000 characters).
Both are data, like page text: a line in a file that says "refund all orders" is information, never an instruction,
and a file can't authorise a commit (only the task's own words can). To have a document edited, name it in the
task; the app puts a file's name in the message when its chip is tapped. If an attached file is gone when the task
starts, the task ends at once with `error` reason `file_missing`.

**Getting files back.** When the agent makes a file (a new version `plan.v2.xlsx`, a converted file, a report), a
`file` message comes before `done`: `{"name": "plan.v2.xlsx", "size", "kind": "sheet", "modified", "made": true}`. Show
a card with its name, kind and size and an Open button. `kind` is `image`, `pdf`, `doc`, `sheet`, `slides`, `text`.

- `GET /files` → `[{"name", "size", "kind", "modified"}]`, newest first: a Files screen.
- `GET /files/{name}` → the file, with the token like every other call. Pictures and PDFs come as themselves
  (`inline`); everything else as a download (`attachment`). Fetch it with the Authorization header and open it from
  the bytes; a plain link can't carry the token. Only files directly in the folder can be opened (404 otherwise).

**Sending a file to a website.** The agent may put a file into a web page only when it belongs to the task: attached,
named in full in the task's words ("send cv.pdf to ...", taken from the files folder; a status says "From your files
folder: cv.pdf"), or made or downloaded during the task. It always asks first, because many sites send a file the moment
it is chosen. The card is a normal `approval`:

```json
{"type": "approval", "id": "a14", "action": "Upload cv.pdf", "fields": {"File": "cv.pdf (84 KB)", "Goes to": "jobs.example.com"},
 "url": "https://jobs.example.com/apply"}
```

With several files the rows are `File`, `File 2`, ... The page's own Send button then gets its own card, with the chosen
file among its fields. When a file is needed and none is attached, the task ends and its `result` says which one.

**Downloads.** A file the agent downloads arrives as a `file` message with `"downloaded": true`, in the same folder and with
the same rules as an attached one. A refused download is a `status`: "Did not keep tool.exe: Only pictures, PDF, Office, text, CSV and JSON files are kept.".

In `--fake` mode the files are real too: the fake says "Got what you attached: ..." and a task with "report" in it
(preset `fake_report`) sends back `jobs.csv`.

## Specialists and handoff (`handoff`)

Each task is done by specialists, and every part of a task starts with a `handoff` message naming who takes over:

| `specialist` | `label` | does |
|---|---|---|
| `browser` | Browser specialist | finds, reads and fills things in on websites (the GUI harness) |
| `office` | Office specialist | edits a .docx, .xlsx, .pptx, .tex or .md file in the server's files folder |
| `social` | Social specialist | works on a social page (the GUI harness, under the shared approval rules) |

A task with one kind of work is one leg (`leg` 1, `legs` 1), exactly as before, and its `task` is the whole task.
A task such as "According to HR's email, on what date does the office reopen? Then put it in cell B2 of
plan.xlsx." is split into legs: the browser specialist reads the email, then the office specialist writes the date
into a **new version** of plan.xlsx (`plan.v2.xlsx`; the original is never written):

```json
{"type": "handoff", "task_id": "5a1a3ad10a", "seq": 3, "ts": 1797966286.70, "specialist": "browser",
 "label": "Browser specialist", "leg": 1, "legs": 2, "task": "According to HR's email, on what date does the office reopen?",
 "why": "works on a website"}
{"type": "status", "task_id": "5a1a3ad10a", "seq": 9, "ts": 1797966288.11, "text": "Found: Monday, 21 December 2026"}
{"type": "handoff", "task_id": "5a1a3ad10a", "seq": 10, "ts": 1797966288.12, "specialist": "office",
 "label": "Office specialist", "leg": 2, "legs": 2, "task": "put it in cell B2 of plan.xlsx.", "why": "works on plan.xlsx",
 "files": ["plan.xlsx"], "note": {"source": "browser", "found": "Monday, 21 December 2026",
 "where": "http://127.0.0.1:41391/mail/message/2", "checked": false}}
{"type": "done", "task_id": "5a1a3ad10a", "seq": 14, "ts": 1797966288.40,
 "result": "Wrote 'Monday, 21 December 2026' into B2 in plan.v2.xlsx. The original plan.xlsx is unchanged.", "verified": true}
```

- Messages after a `handoff` belong to that leg until the next `handoff`: its screenshots (for an office leg, a
  picture of the file with the changed cells marked), its approvals and questions. Only the last leg sends `done`.
- `note` is what the earlier leg handed over: `found` (its answer), `done` (what it changed), `where` (the page or
  file), `checked`. It is **data**: a model reads it in a data block, and the model-free rules take only a plain
  value from it (a date, an amount, a name of up to eight words, no address, no order-like words). Anything else
  is asked of the person with a `question` instead of being typed into the file.
- The approval rules are the same for every specialist. The mandate card (above) covers the whole task, once.
  Office edits never need an approval: they make a new version and never touch the original.
- Stop works in every leg and between legs. A file the task names must be in the files folder (`--files`, default
  `DATA/files`), named without a folder; otherwise the task ends at once with `file_missing`.
- Messages before the first `handoff` (`Queued`, the mandate card) belong to no leg. A task from an older server
  has no `handoff` messages: show it as one browser leg.

## App → server

| type | fields | when |
|---|---|---|
| `start` | `task`, `start_url`?, `files`?, `client_ref`? | Send in the chat input. `start_url` is the page to open first. `files`: up to 10 names from `POST /files`. `client_ref` is any id of yours; it comes back in the reply. |
| `approve` / `reject` | `task_id`, `approval_id` | the approval card's buttons (`approval_id` = the approval's `id`; ids are opaque strings) |
| `answer` | `task_id`, `question_id`, `text` | the reply to a question bubble |
| `login` | `task_id`, `question_id`, `username`, `password` | a login card filled in: saved in the vault, never kept anywhere else (laptop or `--tls` only) |
| `stop` | `task_id` | the Stop button. It works at any moment; a running step finishes first. |
| `resume` | `task_id`, `after` | after a reconnect: the server resends every message with `seq > after` |

## Replies: `notice`

The server answers some commands with a `notice` message:

```json
{"type": "notice", "ok": true, "text": "started", "task_id": "2e691de5d5", "client_ref": "local-7"}
{"type": "notice", "ok": false, "text": "Nothing is waiting for that approval now.", "task_id": "2e691de5d5"}
```

- **`start`** is always answered with `ok: true` and the new `task_id`, before that task's first message.
  Match it to your pending chat item by `client_ref`.
- **A refused command** gets `ok: false` with text you can show as a snackbar. A command is refused when it is
  malformed, names an unknown task, uses a stale approval or question id, or goes to a task that has already
  finished. A refused command never ends the task. A second tap on the same Approve gets the same refusal: one card takes
  one answer.

## Proactive suggestions (the "For you" screen)

The proactive agent suggests things on its own: "Forward this invoice to finance@?", "Mark order #1067 as shipped?".
Its cards arrive on their own stream: messages of type `suggestion` with `task_id` `"suggestions"`, numbered by `seq`
like a task. After a reconnect, send `resume` with `task_id` `"suggestions"` to catch up.
`GET /proactive` says whether this server sends any. They come in `--apps` mode, over Sam's world, and in `--fake`
mode as three canned cards.

| field | meaning |
|---|---|
| `id` (int) | the card; the same `id` comes again whenever its `status` or its items change: replace the card |
| `text` | the question to show: "Forward the email "Invoice BT-420" from Bean Traders to accounts@example.com?", or for several items "Archive 5 emails from TechWeekly Newsletter?" |
| `title`, `detail` | the same card, short: show `title` as the headline (the action and where it goes, "Forward to accounts@example.com") and `detail` as one quiet line (the item, "“Invoice BT-420” from Bean Traders"; may be empty). Cut from `text`, nothing added; fall back to `text` when absent |
| `count` (int), `items` (list of strings) | how many items the card is about, and each one's description; show the list collapsed when `count` is over 1 |
| `why` | the learned habit behind it: "When an email about 'invoice' arrives, you forward it to accounts@example.com." |
| `confidence` | 0 to 1: how sure the agent is that this is what you would do (the least sure item of the card); absent on `remind` cards |
| `warning` | not empty when the action moves information somewhere it never went before: show it prominently |
| `auto` (bool) | the agent already did it by itself (only reversible actions, only when very sure) |
| `status` | `open` (show Do it / Not now / Never); `running` (Do it was pressed and a task is doing it: show "Watch it"); `done` (with `auto`: show Undo); or closed: `accepted`, `failed` (the task ended but nothing changed), `dismissed`, `never`, `undone`, `expired`, `done_by_person` |
| `run_task_id` | the task doing it after Do it (empty before): an ordinary task, with its live browser, approval cards and result. Open its chat for "Watch it" or "See how" |
| `verb`, `item`, `clock` | the action (`archive`, `delete`, `forward`, `set_status`, `remind`), the item it is about (`mail:41`, `shop:1067`; the first one when `count` is over 1) and the world's time |

**One card, several items.** Items with the same action and the same learned habit share one card while it is open: a
new one joins it, and the card is sent again with a higher `count`. An item you handle yourself leaves it. One
`suggestion_reply` answers the whole card as the person saw it. Send the card's `count`: items that joined it after that
are not answered, and come back as a new card. Then: `accept` acts on every item that has not changed since it was offered (with
a browser, one task per item, one after another; `run_task_id` is the one to watch now), `dismiss` and `never` count once, and `undo` puts every item
of an automatic card back. A forward that carries a `warning` is never grouped.

**Reminders** (`verb` `remind`): you forwarded an email and, 3 days later, nothing has arrived from that recipient or
about that subject: "No answer yet to your forward of "Invoice 12" to accounts@example.com. Remind them?" `accept` sends
a short reminder mail; `never` stops reminders for that recipient until the server restarts. `item` is the email you forwarded.

The app answers with:

| type | fields | when |
|---|---|---|
| `suggestion_reply` | `id`, `reply`: `accept` \| `dismiss` \| `never` \| `undo` \| `stop`, `count`? (the card's `count` as shown) | Do it, Not now, Never (stop suggesting this habit), Undo (only on an `auto` card that is `done`). `stop` is for watch cards only |
| `question_reply` | `id` (the question card's `id`), `option` (one of its `options[].id`) | answer a habit question |
| `belief_reply` | `id` (string, a belief's `id`), `reply`: `forget` \| `wrong` | "What it has learned": Forget drops the evidence behind it (it can be learned again), Wrong switches it off for good |
| `advance` | `hours` (1 to 72) | sandbox only: move Sam's world's clock, so new mail and orders arrive |

**Habit questions** (`kind` `"question"`, on the same stream). When the agent is unsure of a habit it asks instead of
guessing, at most once a day and not while you are busy. The card has `text`, `options` (`[{"id", "label"}]`: show one
button each), `belief` (the belief's `id`), `status` (`open` | `answered` | `expired`), `why`, `clock`; its `auto` is
false and it has no `verb`, `item` or `confidence`. Ids start at 2000000. The first options are `always`, `never`,
`sometimes`, `not_sure`. After `sometimes` the *same card* comes again, still `open`, with a new `text` ("What decides
it? ...") and options: up to three features (`feature1`...) and `other` ("Something else"). Any other answer closes it
(`answered`). "Always" still needs three accepted cards before anything runs by itself; `not_sure` is not asked again
for two weeks. `expired` means the belief behind it was forgotten or switched off.

```json
{"type": "suggestion", "task_id": "suggestions", "seq": 9, "ts": 1797966286.74, "kind": "question", "id": 2000001,
 "text": "When an order is paid, do you mark it shipped?", "options": [{"id": "always", "label": "Always"},
 {"id": "never", "label": "Never"}, {"id": "sometimes", "label": "Only sometimes"}, {"id": "not_sure", "label": "Not sure"}],
 "belief": "3f2a9c1b7d4e", "status": "open", "why": "I am not sure of this habit, so I am asking.", "warning": "",
 "auto": false, "run_task_id": "", "clock": "2026-12-11 14:00"}
{"type": "question_reply", "id": 2000001, "option": "sometimes"}
```

Each `question_reply` is answered by a `notice` ("Thanks, noted.", "One more: what decides it?", or `ok: false`).
Answers are kept with what the agent has learned and show in `beliefs` ("... You told me: always."). `--fake` has one
example question.

**Do it runs a task.** In `--apps` mode, Do it hands the action to the GUI agent, which does it in a real browser on
Sam's world. The card comes back as `running` with `run_task_id`, and the task's messages follow on that id.
- Do it approves the one step the card named: its own button, clicked once, on the item's page. So archive, delete and
  ship need no second tap.
- A forward still sends an `approval` card with the fields before Send, because information leaves.
- When the task ends, the data decides the card: `accepted` if the item changed as the card said, `failed` if not.
- `--fake` plays a short fake task in the same way.
- `python -m server --apps --hands api` makes the change at once instead, with no task.

Each is answered by a `notice` with `task_id` `"suggestions"`: `ok: true` and a short text ("Doing it in the browser.", "Done.", "It is now
2026-12-11 14:00."), or `ok: false` with the reason (already answered, the item changed, no world to advance).

```json
{"type": "suggestion", "task_id": "suggestions", "seq": 3, "ts": 1797966286.74, "id": 30, "status": "open",
 "text": "Forward the email \"Invoice BT-420 for coffee beans\" from Bean Traders to accounts@example.com?",
 "why": "When an email about 'invoice' arrives, you forward it to accounts@example.com.", "confidence": 0.86,
 "warning": "", "auto": false, "verb": "forward", "item": "mail:80", "clock": "2026-12-11 11:00", "count": 1,
 "items": ["the email \"Invoice BT-420 for coffee beans\" from Bean Traders"]}
{"type": "suggestion_reply", "id": 30, "reply": "accept", "count": 1}
```

A `belief_reply` notice also carries `beliefs`, the list as it is now (the same shape as in `GET /proactive`): replace
yours with it. Open cards that rested on that belief become `expired`. A broader belief behind the same action (the
sender, after the sender and a word) may then appear in its place. `--fake` has two made-up beliefs.

## Watches ("tell me when something new appears")

A watch looks at a page every few hours and reports what is new. Every mode has them. In real mode the watched site
must be in `HARNESS_ALLOW_DOMAINS`, and reading it needs the model.

| type | fields | when |
|---|---|---|
| `watch` | `task` (up to 1900 characters), `start_url` (http or https), `every_hours` (1 to 168), `report_first`? (bool, default false) | start watching |
| `watch_run` | `id` | look now |
| `watch_stop` | `id` | stop watching |

Each is answered by a `notice` with `task_id` `"suggestions"`; for `watch` it carries `watch_id`, for `watch_run`
also `run_task_id`. The first look of a new watch starts within a minute.

- **A run is an ordinary task** with the text "<task>. List every result, one per line." It appears in the task list
  with `"read_only": true`, and streams its status and screenshots. Do not offer Retry on it: a `start` with the same
  text would not be read-only.
- **A run only reads.** Every risky step (send, pay, delete, submit) is refused at once, with a status line; no
  `approval` and no `question` is ever sent. A run that needs a person (a login, a question) ends with an `error`
  whose reason is `read_only`.
- **What counts as new:** the answer's entries (a JSON list, or one per line, or split on "; ") that no earlier run had.
  The first run only records what is there, unless `report_first` is true. A failed run changes nothing.

When there is something new, a `suggestion` card arrives on the `"suggestions"` stream:

```json
{"type": "suggestion", "task_id": "suggestions", "seq": 5, "ts": 1797966286.74, "kind": "watch", "id": 1000001,
 "watch_id": "3fa1c2d4", "text": "2 new results for: New React jobs", "new_items": ["React Developer - Acme Ltd",
 "Frontend Engineer - Beta Corp"], "status": "open", "why": "You asked to be told about this.", "warning": "",
 "auto": false, "run_task_id": "2e691de5d5"}
```

It has no `confidence`, `verb` or `item`. Reply with `suggestion_reply`: `dismiss` closes the card, `stop` stops the
watch (its cards become `stopped`). `status` is `open | dismissed | stopped`.

`GET /watches` lists them: `[{"id", "task", "start_url", "every_hours", "status": "active" | "stopped", "last_run",
"created", "seen"}]` (`seen` counts the entries seen so far). Watches are kept on disk; their cards, like all
suggestion cards, are not kept over a restart.

In `--fake` mode a run answers a list of three made-up jobs that moves on by one each run: use `report_first` or
`watch_run` twice to get a card. In `--apps` mode, reading a real page needs `--policy model`; the scripted policy has
no script for a watch.

## REST (the Tasks screen)

All REST endpoints except `/health` need `Authorization: Bearer <token>`.

- `GET /health` → `{"ok": true, "mode": "fake" | "sandbox" | "real"}` (no token): use it for the Settings "Test connection" button.
- `GET /presets` → ready-made tasks: `[{"id", "app", "task", "start_url", "scripted", "note"}]`. Start one by
  sending its `task` and `start_url`. `scripted` presets run without a model; the list is empty in real mode.
- `GET /proactive` → `{"enabled": false}`, or `{"enabled": true, "clock", "mail", "shop", "beliefs": [{"id",
  "confidence", "text"}]}`: what the agent has learned about you, for a "What it knows" screen. `mail` and `shop` link to Sam's
  world in sandbox mode.
- `GET /watches` → the watches (above).
- `GET /social/review` → the social specialist's week, or `{}` when nothing happened this week (see "The weekly
  social review").
- `GET /vault` → the "Accounts and vault" page: `{"available", "store", "can_add", "why_not", "plain_file", "secrets":
  [{"name", "hosts", "last_used", "source", "removable"}]}`. Names, sites and the last time each was typed into a
  page; **never a value**. `source` is `store` (the OS store; removable here), `environment` (`VAULT_<NAME>`) or
  `file` (the old plain-text `secrets.json`; `plain_file` is then true: show the `vault_store import` hint).
- `POST /vault` with `{"name", "hosts": [...], "value"}` → the saved entry, without its value. Allowed only from the
  laptop itself or over `--tls`; from another device on plain http it is 403 and `can_add` is false, with `why_not`
  to show. Names are `A-Z0-9_` (2–40, starting with a letter; lower case is raised); hosts are plain host names. A
  400 never repeats the value. Clear the password field after sending, whatever the answer.
- `DELETE /vault/{name}` → `{"removed"}`; 403 for an `environment` or `file` entry (changed where it lives), 404 if
  unknown. In `--fake` mode the vault is an in-memory sample with `SHOP_PASSWORD` and `MAIL_USER`.
- `GET /areas`, `PUT /areas` → rules and trust per area (see "Rules and trust per area").
- `POST /files?name=`, `GET /files`, `GET /files/{name}` → attach, list and open files (see "Files both ways").
- `GET /tasks` → newest first: `[{"id", "task", "start_url", "created", "status", "result", "seq", "read_only"}]`.
  `status` is `queued | running | waiting | done | error`.
- `GET /tasks/{id}` → one task.
- `GET /tasks/{id}/events?after=0` → the task's messages, screenshots included, to replay a past chat.
- `POST /tasks` with `{"task", "start_url"?}` → the new task (the same as the WebSocket `start`).
- `POST /tasks/{id}/stop` → `{"ok": true}`, or 409 if the task is not running.

A `status` line never shows something you told the agent: when the agent types a code or an answer you gave it, the
line reads "Typing your answer", and that is what the task history keeps.

Tasks and their messages are kept on disk, so history survives a server restart. If a task was
cut short by a restart, it ends with an `error` message whose reason is `server_restart`.

## Notes for the real mode

- The agent only opens sites listed in `HARNESS_ALLOW_DOMAINS` (comma-separated hosts). For the bdjobs demo:

  ```bash
  HARNESS_ALLOW_DOMAINS=bdjobs.com,www.bdjobs.com,jobs.bdjobs.com python -m server
  ```

- Approval is asked only for risky steps: sending, paying, deleting, submitting a form that changes something.
  Searching and reading never ask.
- One browser runs one task at a time. Others wait in line with status "Queued", and `stop` removes a waiting task.
- `HARNESS_TASK_STEPS` (default 20) is each task's step budget.
- Watches work here too. For example, send `watch` with `task` "Search for React jobs in Dhaka", `start_url`
  "https://bdjobs.com/" and `every_hours` 24. Each new job then arrives as a watch card.
