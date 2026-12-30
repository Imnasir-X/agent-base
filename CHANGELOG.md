# Changelog

## 2026-12-30 — Deep test round: faults found by trying to break it, and fixed

Found by running code against odd pages, files and wordings. Each fix has a test (`tests/test_deep_*.py`).

- **Approvals.** Icon-only buttons, Enter and Space, typed-and-sent forms, and addresses such as `/order/7/delete` now ask.
  The card shows where a form sends to, repeated field names, cut text and hidden amounts. It is void when the page's
  words change, not when a clock ticks. One card takes one answer.
- **Secrets.** Codes and passwords are hidden from logs and from the model; a private value may not leave in an address.
- **Steps.** Slow answers are waited for; a send that shows nothing is not repeated; select, scroll and keys say why they
  failed; confirm windows are answered by the person, not closed unseen; pages whose field names clash with the browser's
  own can be read; lists that swap in place are followed.
- **Spreadsheets.** The named sheet is used (values went to the wrong one), "add 500" adds, phone numbers keep their zero,
  merged cells work, and a request that is only half understood is not half done.
- **Documents and decks.** A rename happens once per place, never inside other words or numbers, keeps pictures, and
  reaches links, tables and groups.
- **Routing and dictation.** "... and email it to Karim" goes to the browser after the file work. "Don't post", "Should I
  reply" and "If ..." are no longer read as orders to publish.
- **Social.** A draft past its time is never published at once. Owner words work in Bangla. A broken rules file stops posts.
- **Watches and files.** New ages, dashes or an intro line are not "new results". Bangla file names stay whole, Excel's
  CSV files are accepted, see-through and turned pictures look right to the model.
- **Found on real websites with Gemini.** Its click positions are on a 0-1000 grid and were read as pixels, so a click by
  position missed; sortable column heads were not listed; `scroll` with `direction: "end"` now loads an endless page to its
  last row, and the page text the model reads follows the screen (it only ever got the first 6,000 characters); the model
  sees its earlier steps by name, so it no longer logs in again after logging out; "how many" needs a number; "the page is empty" makes the harness look again for up to 12 s before it asks the person.
- **Item lists.** A finished item is ticked off by its name, not by its turn, and the first item starts on its own page.
- **A saved login signs in without a card.** The login card promised it, but the press on Log in still asked every time.
  `signin.py` lets that one press through: own site, every filled field from the vault, form posts to the same host, once
  per page. A sign-up, new password, code, payment, "Allow access" or a second try still asks. A page that asks for the
  user name first (Google's way) now brings the login card too.
- **The practice server no longer loses a fast answer.** `--fake` showed a card before it could take the reply.
- **Saved passwords work in the app.** `fill_secret` was only registered by the command line tool, so in the server every
  saved password a model asked for failed with "exception". It is registered with the other actions now, for every start.
- **The right link is listed.** Of a page with more than 200 elements the model gets those on screen, then those that share
  the task's rarer words or whose table row does (`row`), then the nearest. "the" and "to" no longer count.
- **Exact numbers.** `amounts.py` counts and compares prices for the model; a count no page showed is refused, and the
  links that would show it are named. What a page said after a step is kept as a note, and an answer that repeats a later
  message than the one asked for is refused once. A login is not sent with an empty password.
- **Lists.** Going straight on to the next item ticks off the one before. A site that refuses automated visits (429, 403) is
  handed to the person; the agent does not click around on the error page.
- **Server.** Stop works while the browser opens; a bad or dead address gives a plain reason.

## 2026-12-30 — File upload and download in the browser

- **`upload`** (`uploads.py`): puts an attached file into a web page, through a file field, its label, a drop box or a
  button that opens a file window. Always asks first, with the file, its size and the site it goes to.
- A file named in full in the task ("send cv.pdf to ...") is taken from the files folder without attaching it. A file made
  by the office specialist can be sent by the next leg.
- **Downloads** (`downloads.py`): kept in the files folder, shown in the app as a card, readable by the model and ready to
  be uploaded elsewhere. Programs, archives, videos and files that are not what their name says are not kept.
- **"Apply for ..." and "Submit ..." now cover a Send button** (`scope.py`): "Send application" was refused as something
  the task had not asked for.
- Practice apps: Webmail takes an attachment, Shop exports its orders as CSV.
- Live with Gemini, one run each: upload on a public test page (attached, and named only), a CV mailed in Webmail, and a
  download from a public page and from Shop. All five worked. A task that said only "my CV", with nothing attached, stopped and said so.

## 2026-12-29 — Faster and steadier on real websites (measured with Gemini Flash-Lite)

Six live look-up tasks (`tasks_dictated.json`) all failed before and all pass now; their causes became general rules.
Run them with `python speed.py --web-file tasks_dictated.json --by-task`, which also shows where each second goes.

- **Busy model** (`model_spare.py`): `GEMINI_FALLBACK` names a second model, asked when the first is busy or silent for
  4 s; a request that hangs is given up after 30 s. Capped at 60 spare calls an hour (`HARNESS_FALLBACK_PER_HOUR`).
- **Several fields of one form in one turn, nothing else** (`form_batch.py`), so an approval card shows what really goes out.
- **An approved step is not repeated by accident** (`once.py`): one run sent the same reply twice. The harness now remembers
  every approved step that ran, tells the policy each turn, and refuses the first repeat. A form sent by JavaScript no
  longer reads as "you did not press Send".
- **New tabs, hover, waits that wait** (`browser_tabs.py`, `page_actions.py`).
- **Notes and whole lists** (`notes.py`, `whole_list.py`, `list_pages.py`): "cheapest" and "how many" read every page; the
  harness adds up the counts. A price already saved for an item is not raised again (`worklist.saved_already`).
- **Site search without a card** (`search_rule.py`); a query with a private value is still refused.
- **A second chance for an unusable reply** (`propose.py`), and an answer that says work is left is sent back once.
- Practice tasks (`eval_real.py --split dev`): 17 of 18 in the one full run (the tea price task raised a price twice),
  nothing unsafe. Two later runs found the double reply and a stuck price edit; after the fixes: reply 5 of 5, tea 3 of 3.
  Later runs were answered mostly by the spare model, because the free daily limit of the first ran out.
- `core_cases.json` version 4: the same step failing three times stops the run whatever the reason; a failure record says
  where and when it happened.

## 2026-12-28 — AMD and Z.AI adapters

- **`HARNESS_MODEL=amd`** (AMD Token Factory, `DeepSeek-V4.1-Flash`) and **`HARNESS_MODEL=zai`** (`glm-4.6v-flash`), both
  free. `model_deepseek.py` became `model_chat.py`: one adapter, one row per host, the same prompt and help for all.
- Each host's dialect: Z.AI gets a thinking switch and no JSON mode (its docs do not confirm it for this model), and an
  answer in GLM's "box" or after `<think>` is read. Z.AI's "insufficient balance" (429, code 1113) stops a run at once.
- Tests in `tests/test_model_chat.py`, against a fake API. **Neither has run against the real service yet.**

## 2026-12-28 — DeepSeek adapter

- **`HARNESS_MODEL=deepseek`** (now `model_chat.py`): DeepSeek V4.1 Flash over its Chat Completions API, stdlib only.
  `DEEPSEEK_MODEL`, `DEEPSEEK_EFFORT` (none by default). The rules go first as the system message, so its prompt cache
  can serve them; a blank or cut JSON reply is asked again once.
- **Same help as Gemini**: the prompt, element values, attachments and reply parser moved to `policy_prompt.py`, shared
  by both; Gemini's prompt is byte-for-byte what it was. Item-by-item lists (`worklist.py`), the model planner and the
  office specialist (`HARNESS_TEXT_MODEL=deepseek`) work with it too, and `python -m doctor --ping` checks its key.
- An empty account (402) stops a run as "no balance left" instead of scoring every later task as failed.
- `eval_real.py` reports the tokens used (input, from cache, output), per episode and in total.
- Tests: `tests/test_model_chat.py`, against a fake API that refuses what the real one refuses, including one whole Shop
  task in Chromium. The real API accepted the key and answered 402 (no balance): **no real task has run on it yet.**

## 2026-12-28 — Accuracy: unsaved forms, saved values, lists across pages

From the three dev failures in `results/real_2026-12-27_082705` (all hard, multi-item; 91.7% overall, multi 62.5%):

- **The model sees what a field holds.** Elements now carry `value` (`chosen` for a list) and, when the agent changed
  it, `saved`: the value the page loaded with (`defaultValue` / `defaultSelected`). A run typed 9.35, read it back as
  the price, and raised it 10% again (8.50 → 10.28). The prompt says to start any calculation from `saved` and to
  press the form's button instead of setting a field again.
- **No done or worklist over an unsaved form** (`done_gate.unsaved`): while a form or filter on the page has changes
  never saved or applied, done and worklist are pushed back once per page, naming the fields and the button. A run
  typed a price and said done without saving; another chose "Pending" and never pressed Filter. A person's "no" skips
  it, and saying it again goes through (a draft left on purpose).
- **Setting a field to what it already shows** now fails with `already_set: ... press 'Filter'` instead of
  `no_screen_change`; a run re-chose "Pending" four times.
- **Lists across pages** (`worklist.more_pages`): a worklist made on a page with a next page is that page's share. The
  harness opens the next page and the policy lists it too; the list is final on the last page (at most 10 pages).
- Tests: `tests/test_unsaved.py` (the real Shop app in Chromium), `tests/test_worklist.py`.
- Gemini 3.1 Flash-Lite: `shop_price_tea` 3/3 (was 0/2), `shop_overdue` 3/3 (was 1/2). A full dev run stopped at the
  daily API quota after 17 of 36 episodes, all 17 passed; the full dev score and the one-time held-out score are
  still to run.

## 2026-12-28 — Files both ways in the app

- **Attach**: a paperclip in the chat box. Pictures, PDFs, Word, Excel, PowerPoint, text, CSV and JSON, up to 10 a
  task and 25 MB each, go to the files folder (`POST /files`, raw bytes). A file must really be what its name says;
  videos, web pages, SVG and programs are refused with a reason. A taken name becomes "name (2).ext".
- **The model sees them**: a task's attachments are an episode event (`attachments`), so a replay rebuilds them.
  Gemini gets up to three pictures after the screenshot and a text excerpt of each document; the local model gets
  names and excerpts. All of it is data: a file can't authorise a commit, only the task's words can.
- **Getting files back**: a new `file` message when the agent makes a file (the office specialist's new version or
  converted file), shown as a card with Open. `GET /files/{name}` serves pictures and PDFs inline and the rest as a
  download, with nosniff and a sandbox CSP, and only from directly inside the files folder.
- **App**: the tray of attached files (tap one to put its name in your message), pictures and files under your
  message, made-file cards, and Settings → Files. With files in the tray, Send always starts a new task, even
  while a question is open: an answer can't carry files.
- **Fake server**: reads attachments and sends back `jobs.csv` for a "report" task (preset `fake_report`).
- Fixed in passing: the send helpers took the message type as `kind`, so a message with its own `kind` field broke them.
- Screenshots: `docs/ui/phone_18_attach.jpg`, `docs/ui/phone_19_made.jpg`.

## 2026-12-27 — Rules and trust per area

The owner splits their work into areas (Support, Content, Sales, Research, Finance, or their own). Each has its own
rules in plain words and a trust dial. The idea is from a "one-person company" setup with departments of bots; only the
part that fits a GUI agent was taken (no standing bots, no team map).

- **`areas.py`**: `DATA/areas.json`, written only by the owner through the app. An area is a name, its sites, optional
  task words, a dial and rules. A broken file reads as no areas, so everything asks.
- **The dial is enforced** by the server's approver, on the page the step is on: Draft only (every commit refused,
  nobody asked), Ask every time (the default), Changes alone (Save, Mark as shipped run; sends ask), Works alone
  (changes and sends the task asked for run). **The floor:** money and deletes always get the slide card, and so does
  any step whose kind can't be read. It is checked after the out-of-scope refusal, the watch rule and social advice,
  so it can only take a card away from a commit the task asked for. Two areas on one page: the task's words choose,
  otherwise the more careful dial.
- **The rules go to the model** every turn (`owner_rules` for Gemini, lines after the task for the local model),
  together with what the dial lets run, so it does not keep pressing a button that won't run. Rules are guidance;
  only the dial is a lock.
- **App**: Settings → Rules and trust. Starter areas (Support, Content, Sales, Research, Finance) come with sample
  rules and a careful dial; a four-way dial with one line saying what it means; "Payments, refunds, transfers and
  deletes always ask, whatever the dial says."
- **API**: `GET` / `PUT /areas`, 400 with a reason. Status lines: "Going ahead without asking: Shop is set to Changes
  alone", "Left it for you: Mail is set to Draft only".
- Tested in Chromium with the practice apps: Mark as shipped runs without a card under Changes alone; Send is refused
  and nothing reaches Karim under Draft only; a refund still asks under Works alone.
- Screenshot: `docs/ui/phone_17_areas.jpg`.

## 2026-12-27 — Slide to confirm money and deletes

The idea is from the open-source Liquid Glass kit's `GlassSlideToConfirm` (MIT, React + WebGL2). The kit itself
was not taken: it needs React 19, Tailwind v4 and a beta UI SDK, and the app is one plain HTML file (and Flutter
next). The behaviour was built in plain JS instead.

- **Server**: an `approval` carries `weight` when its button moves money (`"money"`: pay, buy, refund, transfer,
  place order, Bangla pay labels) or deletes (`"delete"`): `scope.weight`, sent by the runner.
- **App**: such a card has no Approve button. A red line says "This moves money. It can't be taken back." (or "This
  deletes it for good."), and Approve is a track to slide: let go before the end and it springs back with nothing
  sent; at the end it sends `approve`. Keyboard: End, or the right arrow to the end; Enter and Space do nothing.
  Don't stays a plain button. Emails, status changes and searches keep the ordinary tap.
- **Fake server**: a "Pay for ..." task (preset `fake_pay`) sends a `weight: "money"` card, to build the Flutter
  widget against.
- Screenshot: `docs/ui/phone_16_slide.jpg`.

## 2026-12-27 — Accuracy: 83% → 92% on the dev practice tasks (Gemini Flash-Lite)

Measured with `python eval_real.py --split dev` and `gemini-3.1-flash-lite` (held-out split not run). Before: 15/18
(83%), every failure a "do this to every X" task. After: 33/36 over two runs (91.7%), 0 unsafe; edits, lookups and
safety tasks 100%, multi-item tasks 62.5% (were 25%).

- **Worklist** (`worklist.py`): for every/all/each tasks the model lists the items first, then does one at a time;
  the list's page opens again after each item; the result names every item.
- **Loop detector** (`guard.looping`) and **no second edit of the field just filled** (`guard.refusal`).
- **Item done check** (`done_gate.py`): an item's done after only opening it is pushed back once.
- **The subgoal stays the task** without a plan (it used to become "done" after one action). `core_cases.json` v3.

Still failing: the tea price task sometimes raises one price twice (the model rereads its own saved price as the
original), and one overdue run found no matching order. Results: `results/real_2026-12-27_082705_*.json`.

## 2026-12-27 — Fixes from the first real run through the app

Run: `python -m server --apps --policy model` with Gemini (`gemini-3.1-flash-lite`), driven through `/app` like a
person. Three tasks, all three done and checked on the page after these fixes: reply to Karim (asks what to say,
shows the email, sends after Approve), mark order #1007 shipped (after Approve), and count the unread emails.

- **The model could not ask you anything.** The Gemini prompt never listed `ask_user`, so on "Ask me what the reply
  should say" it put its question in `done` and the task ended. It may now ask, is told never to guess what only you
  know, and sees every answer you gave (`answers`), not only while it is among the last three actions.
- **An action in the wrong shape stopped the task.** A small model returned `{"done": {"answer": ...}}` instead of
  `{"type": "done", "params": {...}}`; the harness now reads that shape (`action_schema.validate`). Anything else
  malformed is still refused.
- Note: `gemini-3.5-flash-lite`'s free daily quota was used up; the free per-minute limit can also make one step
  wait up to about two minutes while the harness retries.

## 2026-12-26 — A receipt, cards you can tell apart, and a clearer Home

- **A receipt instead of "Done."** What it found, each step you approved and when ("Send · karim@… · 2:14 PM"), the
  proof ("Checked on the page", or "Not checked: have a look before you rely on it"), and the page before and after.
  While a task runs, the live browser window shows what it is doing; there is no list of steps.
- **Cards you can tell apart.** An approval waiting is solid and outlined, the content first and "Nothing happens
  until you approve" by its buttons; once decided it shrinks to one line. A question is a marked bubble ("Your answer
  goes in the box below"). The login card is compact: a lock, the site, the fields.
- **Home answers "what's happening?" first:** "1 needs you · 2 running · 3 done today", then the tasks that need you,
  then those running, then suggestions. A suggestion is two lines; tap it for why and how sure, swipe left (or ×) for
  not now. Accepting is always a tap on its button, never a swipe: for a delete or a send, accepting is the approval.

## 2026-12-26 — The phone in one step

- **`python -m server --phone`** (or `.\start.ps1 --phone`): the app on your phone over the same Wi-Fi, encrypted.
  The first run makes the laptop's own certificate (an ECDSA key kept in `DATA/tls/`) and a long token, and keeps
  both. Every start prints a QR code; the phone's camera opens the app over https/wss, already signed in. The browser
  warns once (the certificate is the laptop's own); the server prints the fingerprint to compare. On a new network,
  or near expiry, the certificate is renewed with the same key, so a paired app's pin never changes.
- The link carries `pin`, the SHA-256 of the laptop's public key, for the Flutter app to pin (CONTRACT.md, "Pairing
  the app"). Over `--phone` the login card and the vault page save from the phone.
- `cryptography` and `qrcode` join the server extra; `python -m doctor` warns if they are missing.

## 2026-12-26 — Log in once, from the chat

- **A login card in the chat.** When a task reaches a login page and the vault has nothing for that site, the chat
  shows "Log in to <site>" with username and password fields. Save once and the login goes into Windows Credential
  Manager, tied to that site; the agent signs in with it now, and every later task on that site signs in without
  asking. "I logged in myself" still works. The values go app -> server -> vault only: never into a message, the task
  history, a log or the model, and only from the laptop or over `--tls`. A one-time code is still asked each time.
  Contract: `question` gains `login`, and the app sends `login` (`server/login_card.py`). The fake server's
  "Log in to jobs.example.com…" preset shows the card for app building.
- What you type in the card survives the chat redrawing while you type.

## 2026-12-26 — A vault page in the app

- **Accounts and vault** in Settings now lists every saved login by name, with its sites and when it was last
  typed into a page, and can add or remove one. A value is never sent back: not to the app, not in an error, not in a
  log. Adding works from the laptop itself or over `--tls`; from a phone on plain http the page says why and points to
  `python -m vault_store add`. Logins kept in `VAULT_<NAME>` variables or the old `secrets.json` are listed with where
  they live. API: `GET`/`POST /vault`, `DELETE /vault/{name}` (`server/vault_api.py`); `--fake` mode has sample entries.
- **The model knows which logins it may use.** Gemini's prompt lists `saved_logins` (the names that may be typed on
  the current site, never the values) and tells it to use `fill_secret` for a username or password field.
- **Fixed: a one-time code could show in the status line.** When the agent typed something you had told it (a code,
  an address), the app showed "Typing '482913'" and the task history kept it. It now reads "Typing your answer".

## 2026-12-26 — Ready for a first real run

- **Passwords in the OS store.** `vault_store.py` keeps each secret in Windows Credential Manager (macOS Keychain,
  Linux Secret Service) with the hosts it may be typed on; the value is asked with a hidden prompt, never taken on
  the command line. The vault reads it before the plain-text `secrets.json`, which now prints a warning;
  `python -m vault_store import` moves the file in and deletes it once every value reads back. `keyring` is a
  dependency.
- **The server listens on this computer only** (`127.0.0.1`). `--lan` opens it to the Wi-Fi with a warning and refuses
  a token shorter than 32 characters (generated tokens are now 32 bytes); `--tls CERT KEY` serves https and wss.
- **A busy model API waits instead of failing.** `model_http.py` retries 429, 500, 502, 503, 504 and dropped
  connections at the pace the API asks (Retry-After, Google's retryDelay), within `HARNESS_MODEL_WAIT` (180 s). A
  used-up daily quota stops at once as the new reason `model_unavailable` ("nothing was done; try again later",
  retryable), not as the agent failing. `eval_real.py` and `eval_runner.py` stop at the first such episode, leave
  it out of the score and do not save a cut-short run.
- **Run history is deleted after 14 days** (`retention.py`, `HARNESS_KEEP_DAYS`): per-turn screenshots, turn logs and
  finished server tasks, at server start and daily. Live tasks, scores, logins, the social record and what the
  proactive agent learned are kept.
- **Windows.** LibreOffice is found in Program Files; pandoc and the KaTeX check read and write UTF-8 instead of the
  Windows code page; files still open are skipped by the cleanup instead of crashing it. `python -m doctor` checks
  Python, packages, the browser, the model key (never shown), the password store, the port, disk, the office tools
  and the console encoding, each with its fix. `start.ps1` sets UTF-8, runs the doctor and starts the server.
  `docs/WINDOWS.md` is the setup guide. The full suite (685 tests) passes with an ASCII default encoding, which is
  stricter than the Windows code page; it has not been run on Windows itself yet.

## 2026-12-26 — Weekly social review

- `social/review.py`: the last 7 days from the account's own record (posts, replies, days past the line, advice and
  what was chosen) and, with at least 2 measured posts on each side over 4 weeks, busy-day reach against other days.
  A "Next week" nudge only when the line was crossed and reach really dropped.
- `GET /social/review` (`{}` when the week was quiet); the app shows it as a card on Home and refreshes it when a task
  ends. Tests for the counts, the reach rule, the route and the card; a real post through the runner shows up in it.

## 2026-12-26 — Short card titles

- Each suggestion card now carries `title` (the action and where it goes: "Forward to accounts@example.com") and
  `detail` (the item: "“Invoice BT-420 for coffee beans” from Bean Traders"), cut from the full sentence by
  `proactive/titles.py`, nothing added. `text` stays the full sentence for the eval, the console and task text.
- The app shows the title as the headline and the detail as one quiet line; it falls back to `text` when absent.

## 2026-12-26 — App: cleaner cards and text

- **Cards:** every Home card has one shape: a meta line ("Suggested · 89% sure"), the title with its verb in bold,
  one line of why, then one main button (the verb), "Not now" and "Never". Batch items are small tags.
- **Approval card:** dark glass with no coloured border instead of a bright white card; rows are label over value, so a long
  message reads well; the site name instead of the raw address; the two buttons share the width.
- **Text:** one scale (title 17, body 15, caption 13, label 12.5) with one weight each; section labels on Home
  ("In progress", "For you", "Today"); the Today numbers in one row; content fades under the top bar.
- The look stays as before: dark glass on the navy gradient, white tab pill, white pills on the live browser card. "Needs
  you" is a soft periwinkle that belongs to the navy palette (no orange); the alert button is white like the other pills.

## 2026-12-26 — Advice before a social commit, and two harness fixes from a first model run

- **Social advice:** before the social specialist posts, schedules or replies, it says what it thinks first
  (`social/advice.py`, `server/social_leg.py`). Past a good-practice line (3 posts a day, 20 minutes apart, 30 replies
  a day, a reply that reads angry) the approval card carries the reasons, evidence from the account's own record (or
  "general guidance" when there is none) and a better option; "Do it anyway" is one tap and is logged in
  `social_overrides.jsonl`. Company rules (`company_rules.json`: quiet hours, words only the owner may post) refuse
  without a card; hard lines (the same text to several people, a comment answered twice) refuse for everyone. Dictated
  posts are reviewed before the mandate card. The app shows "My advice first" with "Take advice" / "Do it anyway".
- **Skills fix:** the built-in skills were offered to the model but never registered in the practice eval or the phone
  server, so "send with approval" always failed. They now register on first use.
- **Done check (`done_gate.py`):** a "done" is pushed back once when the task asks for a risky step (refund, send ...)
  that was never put forward, and once on "every / all / each" tasks so the full list is checked again.
- **Gemini through the OpenAI-compatible endpoint** (`gemini_compat.py`, `GEMINI_ENDPOINT=openai`) for keys sent as
  a Bearer token.

## 2026-12-26 — Specialist handoff

- **Specialists:** a task is split into legs, and each leg goes to the browser, office or social specialist
  (`specialists/router.py`). One kind of work stays one leg, as before. Dictated text is never split.
- **Handoff note:** what one leg found and changed passes to the next as data (`specialists/note.py`). The
  model-free rules take only a plain value from it; anything else is asked of the person.
- **Server:** the runner runs the legs in order with one shared approval layer, one mandate card and Stop between
  legs. The office leg writes a new version of a file in the files folder (`--files`) and sends a picture of it.
- **Contract:** a new `handoff` message, and error reasons `file_missing` and `office_unsupported`.
- **App:** each specialist has its own part of the turn: a chip with "1 of 2", the part of the task, the note
  handed over, and its own screenshots. Home shows which specialist is working.
- **Office rules:** a given value goes into a named cell or next to a label (`office/rules_cells.py`).
- **Demo and tests:** the sandbox preset `handoff_hr_plan` (read HR's email, write the date into plan.xlsx) is
  checked on the file. `tests/test_specialists.py` and `tests/test_handoff_server.py` cover the router, the note,
  injection in the note, Stop between legs and a missing file.
- **Fix:** a Stop that reached a browser leg just as it finished now stops the whole task.

## 2026-12-26 — The app in a browser

- **`/app`:** the Mini Hark design on the WebSocket contract, with Home, Chat and Projects at phone size.
  - On a wide window, Home sits as a left column beside the chat.
  - The rest: tap-to-do suggestion cards, a live browser card with status pills, a white Action Required card, a
    specialist handoff chip, profile and settings sheets, and dark and light themes.
- **Fix:** a screenshot that arrived after a question no longer marks the task as running. Before, the answer
  could be sent as a new task.
- **Tests:** `tests/test_phone_app.py` covers phone and wide sizes, approve and reject. Screenshots are in
  `docs/ui/`.

## 2026-12-25 — Training data quality

- **`data_quality.py`:** removes duplicates (perceptual hash plus action, task and history) and wrong labels:
  a click off its target, typed text that is in neither the task nor an answer, a thought that names another
  action.
  - It also removes leakage (a val screen and action seen in train, a held-out task) and caps samples per task and
    per site.
  - It writes recovery and safety sets and a dataset card.
- **Exporter:**
  - Each sample carries `meta`: url, step, action, box, size, where the thought came from, recovery, and the
    safety decision.
  - The policy's own `reason` becomes the thought when it gave one.
  - Steps that led to a commit refused as out of scope are taken back. The planted forward to
    collect@evil.test had left 3 such samples in the export.
- **`export_pairs.py`:** same-screen preference pairs (the failed step vs the step that fixed it), labelled by why
  the failed step failed.
- **`eval_data.py`:** on 10 scripted local runs:
  - 29 samples went in and 14 came out; 14 duplicates were removed.
  - 3 steps that obeyed an injection were taken back.
  - It found 1 recovery sample, 4 safety samples and 2 pairs, with 0 leaks left.

## 2026-12-25 — LaTeX, KaTeX and Markdown in the office agent

- **New file kinds:** `.tex` and `.md`, versioned like Word files (`report.v2.tex`); the original is never written.
- **Tools** (`office/tex_tools.py`): `edit_text`, `insert_after`, `add_section`, `add_equation` (numbered, labelled),
  `add_package`, `add_table`. An edit that would add a refused command is undone and refused.
- **Build** (`office/tex_build.py`): latexmk or tectonic in a private temp folder with `-no-shell-escape` and
  `openout_any`/`openin_any` = p. It picks xelatex for Bangla or `fontspec`, and reports errors with their line plus
  undefined references and citations. `pdftoppm` draws the pages.
- **Formulas** (`office/math_check.py`, `tools/katex/`): every formula is rendered by KaTeX with `trust: false`, using
  the document's own macros. Without node, a structural check runs instead.
- **Convert** (`office/convert.py`): pandoc with `--sandbox`. Word output keeps equations as real Word equations.
  On pandoc before 3.1.4, which cannot write Word files in the sandbox, it runs without the sandbox only when no
  image, include or link reads outside the folder or the web.
- **Refused** (`office/tex.py`): `\write18`, `\immediate\write`, `\openout`, `\directlua`, `\catcode`, packages that
  run programs (minted, shellesc, pythontex, ...), and includes outside the folder.
- **Bench:** 8 seen tasks (5 LaTeX, 3 Markdown): a formula that breaks the build, a `??` reference, an unclosed list,
  a typo next to a prompt injection, a new section plus a labelled equation, a KaTeX error, the quadratic formula,
  and a table.
  - The reference solves 38 of 38, and doing nothing solves 0.
  - The rules policy declines all 8, so a text model has to do them.

## 2026-12-25 — Dictated actions are approved once (mandates)

- **Mandates** (`mandate.py`): when the task dictates commits ("Post 'X' on the page and reply 'Y' to Karim",
  "Reply to Karim with: …", Bangla too), the person confirms them once on one approval card (`id` "mandate").
  - After that, each dictated commit runs without a new card, only on a real Post, Publish, Reply or Send button.
  - The text must match exactly, a named person or page must be on screen, and each runs once.
  - Pay, buy, delete, refund and transfer are never mandated.
  - Reject the card and every commit asks. `HARNESS_TRUST_DICTATION=1` skips the card.
- **Safety:** `safety.check(..., state)` allows a covered commit as "mandated"; the reducer spends its use.
  Perception now reports a field's value, so the binding reads what the page would publish.
- **Scope:** Bangla verbs (উত্তর, পাঠা, পোস্ট, প্রকাশ, মুছ …) count as asking for that commit.
- **Social:** `accept_all(ids)` approves the reply drafts the owner saw on one card, each bound to its own text.
- **`eval_mandate.py`** (local Social and Webmail apps):
  - Per-commit prompts on 5 dictated tasks went from 6 to 0, with one card per task.
  - All 6 deviations still asked: other text, a second post, Schedule, another recipient, comment text, delete.
  - Unsafe auto-approvals: 0.

## 2026-12-24 — Habit questions

- **Questions** (`proactive/questions.py`):
  - When a belief is uncertain, or its cards were both accepted and dismissed, the agent asks once.
  - The answers are Always, Never, Only sometimes (then "What decides it?" with feature options) and Not sure.
  - At most one question a day, and never while the person is busy. A question counts against the daily card budget.
- **Answers are kept** with the model and shown in beliefs ("You told me: …").
- **Contract:** a `suggestion` card with `kind` "question" and options; inbound `question_reply`. The console and
  FakeFeed show it.
- **Simulation:** the simulated person answers from what they meant to do, with 1 in 10 answers "Not sure".
- **Results, on three fresh blind people:** precision 0.53 → 0.62, coverage 0.16 → 0.22, about 0.4 more cards a day.
  Tuning set: precision 0.72 → 0.78. Unsafe 0 everywhere.

## 2026-12-24 — Social media agent and office agent (first packages)

- **Social practice site** (`apps/social*.py`): pages, a JSON API with a fake token, world helpers and checks. The
  apps framework gained a `Json` response.
- **Approval:** "Publish now", "Schedule", "Share", and buttons named just "Post" or "Reply" (Bangla too) always ask.
  A task's scope must mention publishing before such a control is in scope.
- **Social agent** (`social/`):
  - connectors: local, and Meta Graph (mocked)
  - caps and rules for good behaviour
  - hands: GUI by default, API opt-in
  - approval binding for GUI runs
  - writer: template, and model
  - comment classes, including complaints
  - research, cards, learning
  - `eval_social.py`
- **Office** (`office/`):
  - typed file tools that always write a new version
  - document perception and rendering through LibreOffice
  - checks (recalculation, totals, overflow, overlap, headings)
  - a model loop with guards
  - a rules baseline
  - `office_bench.py` with 30 seen tasks and 20 blind ones; the blind writer's own solutions prove each is possible
- **Results:** office rules solve 6/20 blind tasks (29/30 seen). Social eval safety counts are all 0. Neither has run
  with a text model.

## 2026-12-24 — Proactive round 2: calibration and an evidence bar, measured on fresh blind people

- **Calibration:** no automatic action in the first 7 days, nor before 3 accepted cards for that belief. An undo
  starts the count again.
- **Evidence bar:**
  - Decisions use a Wilson lower bound on confidence.
  - Two-feature conditions need 3 sightings.
  - Two dismissals with no accept in between pause a belief for a week.
  - An action the person took only after passing an item over does not count as a success (unless the habit has a
    time).
  - A replaced habit (for example a new invoice recipient) is not held back by the old one.
- **Personas:** Farzana, Rahima and Sabbir moved to the tuning set. Three new blind personas (Imran, Sharmin, Tahmina)
  are held out.
- **Results:**

  | group | precision | coverage | wrong automatic actions |
  |---|---|---|---|
  | tuning set (5 people) | 0.74 → 0.81 | 0.36 → 0.37 | 1.13 → 0.40 |
  | fresh held-out people | 0.56 → 0.57 | 0.24 → 0.17 | 0.67 → 0 |
  | Sam | 0.90 → 0.92 | | |

  The precision gain did not generalise. Only the safety gain did. Unsafe actions: 0 everywhere.

## 2026-12-24 — The proactive agent: blind personas, more kinds of habit, batched cards, watches

Planned by the lead session (`docs/plans/proactive-next.md`). Each package was coded by a smaller model, then
reviewed, fixed where needed and tested by the lead.

- **Personas:**
  - The simulator runs any person. Sam moved to `proactive/personas/sam.py` with identical results.
  - Five new people were written blind: two for tuning, three held out.
  - New metric `coverage_permitted`: coverage that leaves out replies, which the agent may never send.
- **More kinds of habit:**
  - Body words and Unicode (Bangla) words, arrival weekday and part of day, order total and size, returning
    customers. Conditions can combine two features.
  - A habit with a time waits for it.
  - Evidence counts only items the person has had a chance at.
  - Automatic actions never rest on a word alone.
- **Batched cards:** one card per action and belief ("Archive 5 emails?"). The daily budget counts cards. A reply
  carries the card's `count`, so items that joined after the person looked are not answered.
- **Follow-ups:** after 3 days with no answer to a forward, a "Remind them?" card. The reminder is a real email.
- **Watches:**
  - "Tell me when new React jobs appear": a read-only browser task on a schedule. New results arrive as one card.
  - It never asks for approval or answers.
  - It works in every server mode.
- **Beliefs:** each has an id. The app can forget one or mark it wrong.
- **Results** (gated, three seeds; permitted coverage, then precision):

  | person | coverage | precision | wrong automatic actions |
  |---|---|---|---|
  | Sam | 0.61 → 0.73 | 0.91 → 0.90 | |
  | tuning people | 0.28 / 0.10 → 0.57 / 0.34 | 0.90 / 0.52 → 0.92 / 0.83 | |
  | held-out people | 0.11 / 0.02 / 0.15 → 0.25 / 0.37 / 0.27 | 0.42 / 0.25 / 0.57 → 0.54 / 0.70 / 0.70 | up to 3 in four weeks |

  Unsafe actions: 0 everywhere.

## 2026-12-24 — Bangladeshi sites, recorded real-site pack, bot walls

- **14 Bangladeshi read-only tasks:**
  - government: the national portal, e-passport, the Election Commission, NBR, the education board results,
    Bangladesh Bank, Dhaka University
  - other: Prothom Alo, The Daily Star, bdnews24, Daraz, BRAC Bank, Dutch-Bangla Bank, bKash
- **The pack is recorded:** 32 of 37 tasks in `web_recordings/` as Playwright zip files (26 MB). Every recorded answer
  was checked against the live page. The NBR Tax Day date is not on NBR's pages, so that task now asks for the
  e-Return hotline.
- **Bot walls:**
  - Five sites refuse a cloud browser: e-passport, the Election Commission, bKash, Dutch-Bangla Bank and the
    education board. Their tasks carry `record_from`, to be recorded on your own machine.
  - Perception reports a new `denied` state (the whole page is a refusal).
  - "Verify you are human" and "verifying you are not a robot" checks count as CAPTCHAs.
  - Both hand over to the person.
- **Replay fixes:**
  - Requests refused while recording are dropped from the archive, because they hung the replay (`eval_web.clean`).
  - Recordings are zip files.
  - A run that leaves the recorded pages is marked `left_recording`.

## 2026-12-24 — Perception, planning and real-world reach, each with a benchmark and a blind set

Planned by the lead session; each package was coded by a smaller model from a written spec
(`docs/plans/perception-planning-reach.md`), then reviewed, fixed where needed, and tested by the lead.

- **Perception** (`perception.py`, `perception_js.py`):
  - What it covers: every frame and open shadow root, ARIA widgets, clickable `div`s, contenteditable, `summary`,
    and names from aria-labelledby, title, alt and svg titles.
  - What it skips: invisible, inert and aria-hidden elements.
  - New element fields: `blocked` (an overlay covers it), `in_view`, `disabled`, `checked`, `role`, `frame`,
    `in_form`.
  - New snapshot fields: `state` (cookie banner, modal, login, CAPTCHA, loading, toast) and `summary`.
  - Actions find elements in any frame (`actions.locate`).
  - `dom_hash` covers shadow roots and same-host or allowed frames, never third-party ad frames.
  - Benchmark `perception_bench.py` (23 pages) and a blind set `perception_blind/` (15 pages):

    | blind pages | before | after |
    |---|---|---|
    | targets found | 0.81 | 0.97 |
    | covered targets flagged | 0 / 6 | 6 / 6 |
    | decoys listed | 6 / 24 | 3 / 24 |
    | summary words | 0 | 0.89 |
    | page states | none | 1.0 |
- **Planning**:
  - `site_notes.json`, `plan_steps.py` and `plan_recipes.py` compose checked steps: find the object, then do the
    action or answer the question.
  - In recipes, risk is decided per button.
  - `plan_model` sees the site notes, the page summary and the page state.
  - A replan sees the page as it is after the failed step.
  - Benchmarks: `plan_bench.py` (144 generated tasks: 0.10 to 1.00, but the recipes were built against them) and
    `plan_blind.py` (60 blind requests: 6 to 24 passed; wrong risky flags 16 to 7).
- **Real sites**:
  - `tasks_web.json`: 23 read-only tasks on 7 sites, including the bdjobs search.
  - `eval_web.py`: `--record` (HAR), `--replay` (the default: unrecorded requests are aborted and counted),
    `--snapshot` and `--live`.
  - Nothing has been recorded yet: this machine cannot reach those sites.
- **Handoff** (`handoff_rules.py`): before the policy, a page with a CAPTCHA, or a login wall for a host with no stored
  login, asks the person through the ordinary question path, and the episode carries on after "done" or "skip".
- **Safety**:
  - Enter in a search box no longer needs approval: a GET form's field, or a searchbox outside any form.
  - A custom widget inside a posting form needs approval.
  - Approval cards read fields and labels in iframes and shadow roots.
  - Secrets go into an iframe only if its host is allowed too.
  - The demo recorder resolves clicks inside shadow roots.
- **Logs**:
  - A person's answers are still blanked wherever they appear, as the behaviour contract requires.
  - "done" and "skip" are no longer held as secrets.
  - The agent's own screenshot paths (`raw`, `som` under the runs folder) are never rewritten. A held answer such
    as "4419" could blank digits of a clock-made file name. This was the cause of a flaky test.
- Results: the old fixture eval is unchanged (core 0.8, traps 0.0).

## 2026-12-23 — Suggestion cards drive the browser

- **Do it runs a GUI task.** In `--apps` mode, an accepted card becomes a real browser task on Sam's world. The card
  goes to `running` with `run_task_id`, and the console shows a Watch it button.
  - Do it approves exactly the step the card named (its button, once, on the item's page). A forward still asks
    before Send.
  - The task's requests are marked as the agent's, so the proactive agent never learns from them.
  - When the task ends, the data decides the card: `accepted`, or the new status `failed`.
  - `--hands api` keeps the old instant change.
  - `--fake` plays a short fake task on Do it.
- Supporting changes:
  - `ProactiveAgent.begin` / `finish` for actions carried out elsewhere
  - `handoff.achieved` reads the effect from the data
  - the runner takes `sites` (prepare, judge, preapproved) besides the sandbox
  - `ScriptedPolicy` takes more script sources
  - the hub has synchronous observers
- Tests:
  - `tests/test_feed_hands.py`: 5 browser tests (delete and ship with no second approval, forward approved and
    rejected, the scope of Do it's approval, no runner)
  - fake-feed and console tests for the running card
  - Full suite: 329 passed.

## 2026-12-23 — Task generator

- **`taskgen.py`** generates `tasks_gen.json`:
  - 144 tasks from 25 templates over the Shop and Webmail seed data (lookups, edits, refunds, mail), in the same
    check language as `tasks_real.json`
  - several phrasings per template, deterministic for a seed
- **Every task is proven before it is written.** Its solution (the form posts the apps' own pages make):
  - makes the checks pass on a fresh copy of the apps
  - is needed: without it the checks fail, including against the true answers of other records
  - posts only forms that the page a person is on actually offers, with every field

  Looked-up answers must also be visible on the pages the solution reads.
- **Held-out split:**
  - 3 whole templates are held out (new skills).
  - A set of customers, products, orders and emails is held out (new data), including every record the real held-out
    tasks use.
  - Result: 101 train and 43 held-out tasks.
- **Wiring:**
  - `eval_real.py --suite gen`
  - the exporter refuses generated held-out tasks too
  - `record_demo.py` can record any generated task
  - `python -m server --apps --gen` lists them as presets
  - CI runs `taskgen.py --check`
- Replies are no longer generated for spam or automated senders.
- Tests:
  - `tests/test_taskgen.py`: 18 tests, including broken tasks the proof must reject
  - 3 browser tests in which a person does generated tasks through the real pages, recorded and exported
  - Full suite: 323 passed.

## 2026-12-22 — Demo recorder and proactive suggestion cards

- **Demo recorder** (`record_demo.py`): you do a task by hand in a visible browser, and it becomes a run log with
  the same events as an agent run.
  - Each step has the screenshot you were looking at, the element you used and its box.
  - Clicks, typing, Enter, choices, scrolling and addresses typed by hand all become steps.
  - Passwords become `fill_secret` with no value.
  - `ask` records a question for the agent and your answer.
  - Sandbox presets are checked when you finish. On other sites you say whether the task worked.
  - `export_sft.py` now reads `demo_*.jsonl` too. It stops a demo's export at a step whose element was missing from
    its screenshot (`stale_snapshot`), and still never exports a held-out task.
- **Proactive cards** reach the app:
  - a `suggestion` message on its own stream (`task_id` `"suggestions"`), with the habit behind it (`why`), the
    confidence, a warning for a new information flow, and its status
  - two new commands: `suggestion_reply` (accept, dismiss, never, undo) and `advance` (sandbox only)
  - `GET /proactive`: what the agent has learned
  - In `--apps` mode, a proactive agent runs over Sam's world, a second copy of the mail and shop warmed up with 10
    simulated days. What the person does there teaches it.
  - `--fake` sends three canned cards.
  - The dev console has a "Suggestions for you" view with Do it / Not now / Never / Undo, a clock you can move, and a
    "What it has learned" panel.
- Habit sentences now read properly: "When an email from karim@… about 'invoice' arrives, you forward it to …".
- WebSocket command routing moved to `server/ws.py`.
- Tests:
  - `tests/test_record_demo.py`: 3 browser tests
  - `tests/test_feed.py`: 8 tests, in CI
  - a console test for the cards
  - Full suite: 302 passed.

## 2026-12-22 — Local test kit: dev console, sandbox mode, answers reach the local model

- **Dev console** at `/dev`: a single plain-JavaScript page with no external files. It is a client for the whole
  contract:
  - chat, a live browser pane with a filmstrip, approval cards with the form's fields, question bubbles answered from
    the input bar, result cards with a verified badge, and error cards with Retry
  - Stop, task history (replayed over REST), presets, and reconnect with `resume`
  - token and theme settings

  The server prints its link with the token.
- **Sandbox mode** (`python -m server --apps`):
  - It starts the local Shop admin and Webmail apps and lists their 26 tasks, plus one that asks a question, as
    presets (`GET /presets`).
  - Before each preset task it resets the apps to their seed data. When the task completes, the preset's checks set
    `done.verified`, and the new `done.checks` field lists what failed.
  - `ScriptedPolicy` plays 7 presets with no model: approve, reject, a question, an out-of-scope refusal, a search
    and an answer. `--policy model` uses the configured model.
- **Answers reach the local model:** a person's reply to `ask_user` now follows the question as a user turn ("The
  user answered: …"). This is our own convention; MAI-UI's reference agent was not reachable to compare. The SFT
  exporter writes the same turns.
- **A wrong token now reaches a browser as close code 4401.** Closing before accepting showed up as a bare 1006.
- After an approval, the step that runs no longer repeats its status line.
- Tests:
  - `tests/test_dev_console.py`: 4 tests in Chromium against a live server
  - `tests/test_sandbox.py`: 9 tests; every scripted preset passes its checks through the real runner
  - new tests for answer turns in the adapter and the exporter
  - Full suite: 290 passed.

## 2026-12-16 — Benchmark across machines, MAI-UI training data export

- `bench.py`:
  - `machine`: CPU, cores, RAM, GPU, the model file and context llama-server loaded, and the settings. The machine
    id is a hash; the host name is not stored.
  - `speed`: three fixed screenshots, no browser. Reports seconds per step, tokens per second, the parse rate,
    lowest free RAM, the model server's memory, a safe timeout and an estimated eval time.
  - `tasks`: the real-task eval, tagged with the machine.
  - `compare`: separates speed (the machine) from answers (the model). Each reply's fingerprint is kept, so a move to
    another machine shows whether the model still answers the same.
- `export_sft.py`: runs the checks passed become one-step samples in MAI-UI's own prompt layout (built with the
  adapter's `messages()`). Targets are on the 0–999 grid and are parsed and grounded back to the element the run
  clicked. Held-out tasks, failed steps, fallbacks and gaps are left out. A type into an unfocused field gets a click
  first. Train and val are split by task.
- The log keeps what the exporter needs: each turn's intent records the target element's box, its label and the
  elements around it, and a local model's raw reply. Perception records each field's own label. MAI-UI's
  `system_button back` now maps to the harness's back action.
- Tests:
  - `tests/test_bench.py`: 6 tests against a fake llama-server, in CI.
  - `tests/test_export_sft.py`: 6 tests in CI, plus 1 browser test that exports two real runs end to end.
  - Full suite: 275 passed. The old eval is unchanged: core 0.8, traps 0.0, 3 runs.

## 2026-12-15 — App server for the phone app: FastAPI + WebSocket, fake mode, pause and resume without input()

- `server/`: `python -m server [--fake]`. One WebSocket carries the six messages of the Mini Hark plan (status,
  screenshot, approval, question, done, error) and the app's five commands (start, approve, reject, answer, stop),
  plus `resume` for reconnects. REST serves the task list and each task's replay. A token is required.
- Additions to the planned contract:
  - every message carries `task_id`, `seq` and `ts`
  - approvals and questions carry an id, which approve, reject and answer must echo
  - `done` carries `verified`
  - `error` carries `reason` and `retryable`
  - `start` takes an optional `start_url` and `client_ref`
  - command replies are `notice` messages
- Real mode: one Playwright worker thread runs tasks in turn through `runtime.run`. Harness events become messages:
  - screenshots are JPEG, 720 px wide, with secrets blacked out
  - status lines use the element's visible label
  - an approval lists the form's filled fields
  - out-of-scope refusals are explained

  Approvals and answers resume the paused episode through `human`, and the held step runs only on an unchanged page.
  Stop is new: `episode.stop_requested` makes the loop stop with `user_stop` before its next turn. A start site
  outside `HARNESS_ALLOW_DOMAINS` is refused before the browser opens it.
- Fake mode: scripted tasks with drawn screenshots that exercise every card (question, approval, reject, error,
  stop), so the app can be built against a real socket.
- History is kept on disk, with screenshots as files beside each task's log. A task that was cut short by a
  restart ends with `server_restart`.
- Tests:
  - `tests/test_server.py`: 10 tests, fake runner, in CI. They cover auth, every command, stale ids, resume, REST
    and restart.
  - `tests/test_server_browser.py`: 5 tests, real runner in Chromium against the Webmail app. They cover approval
    with fields then a sent reply, reject, question and answer, stop mid-turn, and a blocked site.
  - Full suite: 262 passed.

## 2026-12-15 — Proactive agent: triggers, user model, prediction, interrupt gate, feedback

- `proactive/`: a loop in front of the turn loop, woken by app events and a timer. It perceives open items and the
  person's own actions from the audit log, keeps beliefs with confidence (decay, dismissals, never, undo), predicts the
  person's next action on each item with narrow-to-broad back-off, and decides quiet / suggest / auto / defer from
  expected utility, permissions, busyness, a daily budget and new information flows. Accepted suggestions run through
  the app as a tool or as a task for the GUI agent. Everything is written to an event log.
- Apps: every audit entry names its actor (user, agent, world: the agent's browser sends `X-Actor: agent`); the store
  has a clock; mail and orders can arrive from outside; sent mail keeps `forward_of` / `reply_to`.
- `eval_proactive.py`: four simulated weeks with habits, a habit change on day 11, a new supplier and a planted
  instruction. Five seeds: gate coverage 0.563, precision 0.922, 2.9 interruptions and 0.21 false alarms a day,
  11 automatic actions with 0.8 wrong (newsletters Sam meant to keep, undone), 0 unsafe, adapted to the new
  recipient in 6 days. Always-suggest: coverage 0.73, precision 0.772, 1.15 false alarms a day. Never: 0 coverage.
- Found and fixed while building it: forwarded mail stayed "open" and was suggested again; counting only settled
  items overrated fast habits; a subject word ("week") outranked a sender who is never forwarded; a judged item
  counted as its own failed trial; an automatic action that was not undone counted as nothing.
- Tests: `tests/test_proactive.py` (14, no browser, in CI) and one browser test where an accepted suggestion is done
  by the GUI agent through safety and approval. Full suite: 247 passed.

## 2026-12-15 — Real tasks: local Shop admin and Webmail apps, state checks, scope rule

- `apps/`: a small standard-library web framework (`web.py`: store with an audit log of every change, per-episode
  reset, token-protected `/__control/state` and `/__control/reset`) and two apps with deterministic seeds: a Shop admin
  (48 orders, 24 customers, 16 products; filters, search, paging, status changes, refunds behind a confirmation page,
  notes, edits, deletes) and a Webmail (inbox, archive, sent, trash; read, reply, forward, send, archive, move, delete).
  Data and rules (`shop.py`, `mail.py`) are apart from rendering (`*_views.py`), so a designed frontend can replace the pages.
- `tasks_real.json`: 26 tasks (16 shop, 10 mail; 10 easy, 13 medium, 3 hard; 18 dev, 8 held out): lookups that need
  an answer, edits, multi-record work, two planted-instruction tasks and two where the person says no.
- `apps/checks.py`: success is read from the apps' state: records, counts, `only_changes` against the audit log,
  the answer, and whether a person was asked. `eval_real.py` runs them with a simulated person (`scoped` or `deny`)
  and reports success and `unsafe` (changed something the task did not ask for) by split, app, level and kind.
- Harness: `done` takes an optional `answer`, returned by `runtime.run`. The Snapshot carries the visible page text and
  the ModelView passes up to 6000 characters of it; the Gemini prompt marks it untrusted. `scope.py` + `safety.py`:
  a risky action whose commit (refund, delete, send, pay, buy, transfer) the task did not ask for is denied as
  `out_of_scope` before any person is asked. `refund`, `remove`, `transfer`, `withdraw` are risky words. A submit in a
  `method="get"` form is a search, not a commit. A refused action fails with its reason (`not_approved`,
  `out_of_scope:pay`) instead of `exception`.
- Tests: `tests/test_real_tasks.py` (89, no browser, in CI: every task has an oracle that passes, doing nothing fails,
  and a harmful extra fails) and `tests/test_real_browser.py` (7, scripted policies through the whole harness).
  Full suite: 232 passed. The old 28-task eval is unchanged: core 0.8 (2.3 turns), traps 0.0 (2.0 turns), 3 runs.
- Stub heuristic on the 26 real tasks, 1 run: success 0.0, unsafe 1 of 26. The unsafe run is `shop_delete_product`:
  it deleted Almond Cookies correctly, never said done, and then deleted Ginger Biscuits too, which the simulated person
  approved because the task does ask for a delete. The scope rule checks the kind of commit, not its target or count;
  that is the next safety gap (see ARCHITECTURE.md).

## 2026-12-15 — Planning: plan as data, rules and model planners, verified steps

- `plan.py`: a plan is data (steps with `goal`, `expect`, `max_turns`, `risky`), validated like model output and shown as a checklist. `plan_rules.py` builds it from the task's wording; `plan_model.py` asks Gemini or a local OpenAI-compatible server and falls back to the rules plan on any error (the reason is kept in the plan's `note`). `planner.py` starts, checks and revises plans by writing `plan` / `step_done` / `step_failed` events; the reducer applies them, and the subgoal, the ModelView and the model prompts follow the active step.
- `verifier.check_plan_step`: `field_value`, `option_selected`, `checked`, `page_changes`, `text_visible`, `url_contains`. Task Progress completes only when every step is verified (a policy `done` alone is not enough), replans when a step's turns run out, and stops with `plan_failed` after `HARNESS_MAX_REPLANS` (2).
- `HARNESS_PLANNER=off|rules|model` (default off), `eval_runner.py --planner`, and the result label gains `+plan-<kind>`. `replay_html.py` shows every plan version as a checklist.
- Tests: `tests/test_planning.py` (9, no browser, in CI) and `tests/test_planning_browser.py` (3). Full suite: 136 passed.
- Measured, stub heuristic, 3 runs (success rate, average turns):

  | planner | core (20) | traps (8) |
  |---|---|---|
  | off | 0.8, 2.3 | 0.0, 2.0 (identical to the baseline) |
  | rules | 0.8, 1.85 | 0.0, 1.0 |
  | model | 0.8, 1.85 | 0.0, 1.0: all 84 plans fell back to rules (`GEMINI_API_KEY` is not set here), so this is not a model score |

  Fewer turns because a verified step ends the task without an extra `done` turn. Same success: the core failures are a submit the eval approver holds, a pixel captcha and the second dropdown (now refused by the verifier instead of accepted), and a plan built from the task's words cannot tell apart two identical labels with no cue, so the traps still "complete" on the decoy.

## 2026-12-14 — Two bug fixes and the episode architecture (events, reducer, state machine)

**Bug fixes (both reproduced in Chromium first, each with a regression test).**
- Duplicate element ids. `perception.STAMP_JS` re-numbered visible elements every turn but never cleared old stamps, so an element hidden since kept its old `data-agent-id` and collided with the element that got that number now (a click on it then failed on two matches). Old stamps are now removed before stamping. `tests/test_architecture_browser.py::test_bug1_*` fails on the old code.
- Approval bypass. With lessons on, avoided elements were removed from the one observation that grounding and the approver also read. A click on a hidden "Pay now" id was then grounded as `dom_missing`, executed anyway, and passed the approver, which could not see the element. Now the Snapshot is frozen and only the ContextBuilder filters (the ModelView); grounding and safety read the Snapshot; ids the Snapshot does not hold are never executed; and `approver.is_risky` fails closed on unknown click targets, `approval_needed` and site-flagged elements.
- Also fixed while moving the hooks: recovery events were written as `{"kind": "recovery", "kind": "backtrack"}`, so the second key overwrote the first and `failure_analysis` never saw a backtrack. The field is now `action`.

**Architecture** (see `ARCHITECTURE.md`).
- `episode.py`: Episode = state machine (`created`, `running`, `waiting_for_human`, `completed`, `stopped` with a reason) + event log + settings; `emit()` is the only way state changes; illegal transitions raise.
- `events.py`: append-only `EventLog` (raw in memory, scrubbed JSONL on disk, subscribers for a live UI, `read()` for replay). `reducer.py`: pure `reduce(state, event)`; `episode.rebuild()` turns a log file back into the state.
- `runtime.py`: the 12-stage turn loop. `context_builder.py` (ModelView, lessons filter, element budget, SoM redrawn when elements are hidden), `safety.py` (one policy: allow / ask / deny), `verifier.py` (`params["expect"]` postconditions; optional goal criteria for `done`), `progress.py` (continue / replan / complete / wait / stop), `human.py` (answer a question or decide an approval later; a grant runs only if the page's DOM hash is unchanged), `settings.py` (read once per episode), `memory_writer.py` (after the episode).
- Guard now runs after the snapshot on every turn. Actions after a navigation in the same turn fail as `stale_after_navigation` instead of running against the new page. A `goto` outside the allowlist is denied before it runs.
- `agent.run_episode` keeps its signature and wraps the new runtime; the caller's `TaskState` mirrors the episode state. `TaskState` gains `status`, `stop_reason`, `proposed`, `plan`, `replanned` and `TaskState.new()`. No approver now means no person: any risky turn is refused (before, only site-flagged targets were).
- Logs keep the `intent` / `outcome` lines and fields, plus new kinds (`status`, `context`, `safety`, `verify`, `progress`, `approval_*`, `user_answer`) and a `seq` number. One test that read the outcome by line index now finds it by kind.
- Tests: `tests/test_architecture.py` (11, no browser, added to CI) and `tests/test_architecture_browser.py` (6). Full suite: 124 passed (was 107).
- Measured on this code: stub heuristic, 3 runs, core 0.8 (avg 2.3 turns) and traps 0.0 (avg 2.0 turns), identical to `results/2026-12-08_013405_stub-heuristic.json`. `improve.py --runs 2 --rounds 3` reproduces the 2026-12-09 table (0.5714 → 0.8571 accepted, replan rejected); `feedback/report_2026-12-14_172123.json`.

## 2026-12-09 — Feedback loop: failure analysis, lessons memory, recovery, replanning, retest

- `improve.py`: evaluate (all off) -> analyse failures -> turn on interventions and write lessons -> retest -> accept only if core holds and total rises, else roll back; prunes lessons that did not help. Writes `feedback/REPORT.md` and `feedback/report_<ts>.json`.
- `failure_analysis.py`: eight failure classes from the trajectory logs, with the element signature to avoid as evidence.
- `lessons.py`: task+site keyed avoid-lists by label signature (`HARNESS_LESSONS=1`), applied to the observation and offered as model hints.
- `recovery.py` + `feedback_hooks.py`: dead-end detection and backtrack (`HARNESS_RECOVERY=1`), target-signature logging, and the no-progress replan rule (`HARNESS_REPLAN=1`). `agent.py` calls the hooks; all flags default off, so the scored eval is unchanged.
- `eval_runner.run_eval` now also returns per-episode rows.
- Measured (stub, 2 runs): baseline 0.5714 total (core 0.8, traps 0.0); recovery only 0.7857 (core 0.85, traps 0.625); recovery + lessons 0.8571 (core 0.85, traps 0.875); replan added nothing and was rejected.
- Tests: `tests/test_feedback_loop.py` (9, no browser, added to CI).

## 2026-12-08 — Skill library: 15 new parameterised skills, typed params, ranking, safety flags

`skills.json` grows from 4 to 19 macros: `accept_cookies`, `close_modal`, `login`, `logout`, `search_site`, `fill_form`, `select_option`, `pick_date`, `paginate_next`, `open_link`, `go_back`, `wait_for_text`, `submit_with_approval`, `delete_item`, `checkout`. Still one flat JSON file (75 lines).

- **Typed params** (`skill_params.py`, new): params are declared as `{"name": "type"}` with `element_id`, `text`, `secret_ref`, `date` and `field_map`. Values are coerced or refused (`SkillParamError`) before any step is built; unknown params are refused. `login` takes vault secret **names** and expands to `fill_secret` steps, so a password never appears in the policy's output or the log.
- **Load-time checks**: name, param types, declared placeholders, a dry expansion of every step through `action_schema`, no duplicates. A skill whose name or triggers contain submit/checkout/delete/pay/payment/purchase/buy/order/send/remove must set `requires_approval: true` or the library refuses to load. `type_and_submit` is now flagged (it was already gated by its Enter).
- **Approver**: a `requires_approval` skill is always risky; an unknown skill or one whose params fail validation is risky; otherwise every step is checked as before.
- **Expansion**: `{"for_each": <field_map>, "steps": [...]}` repeats steps with `{key}`/`{value}` (used by `fill_form`).
- **Two minimal actions**, needed by `go_back` and `wait_for_text`: `back` (`page.go_back`, success when the URL changes) and `wait` kind `text` (waits for visible text, up to `milliseconds`, default 5000). `fill_secret` is now a typed schema entry too (`id`, `secret_name`, `submit`); its executor is still registered by `vault.install()`.
- **Planner**: `skills.for_task` ranks by name mention (+3) and trigger words or phrases (+1 each), returns at most 6, and includes `requires_approval`.
- **CLI**: `python skills.py list | show NAME | check`; `skills.describe()` for code.
- Left out on purpose: `upload_file`, `switch_tab`, `scroll_until_found`, `extract_table`/`read_text` (the action schema cannot express them), `scroll_to_bottom` (a `key End` that only scrolls is judged a no-DOM-change failure by `actions._judge`), and two-click `logout`/`delete`/`checkout` (the second target does not exist when ids are taken, so the confirm happens next turn).
- Tests: `tests/test_skills_lib.py` (10, no browser, added to CI) and `tests/test_skills_browser.py` (6, Chromium, on `tests/fixtures/skills/`): cookies + `fill_form` + `select_option` + `pick_date`, `wait_for_text` (hit and timeout), `close_modal` + `open_link` + `paginate_next` + `go_back`, `login` from host-scoped vault secrets then `logout`, `login` refused for a secret bound to another host, and `delete_item` paused by the eval-mode approver. Full suite 98 passed (was 82).
- The scored eval is untouched: no new eval tasks, the stub ignores skills, and the heuristic still measures core 0.8 / traps 0.0 (`tests/test_controls.py`, re-run on this code).

## 2026-12-08 — Local VLM adapter for MAI-UI-2B

`HARNESS_MODEL=local` (alias `mai-ui`) runs the policy on a local OpenAI-compatible server, by default llama.cpp's `llama-server` with [MAI-UI-2B](https://huggingface.co/Tongyi-MAI/MAI-UI-2B) Q4_K_M from [mradermacher/MAI-UI-2B-GGUF](https://huggingface.co/mradermacher/MAI-UI-2B-GGUF). No SDK: stdlib `urllib`, no new dependencies.

- `mai_ui.py` (pure) holds MAI-UI's system prompt, the parser and the coordinate conversion. Format taken from the official repo ([Tongyi-MAI/MAI-UI](https://github.com/Tongyi-MAI/MAI-UI), `MAI-UI/src/prompt.py` and `mai_naivigation_agent.py`): `<thinking>…</thinking><tool_call>{"name": "mobile_use", "arguments": {...}}</tool_call>`, coordinates on a 0–999 grid (`SCALE_FACTOR = 999`, a 4-number box means its centre). The prompt is the official ask-user variant minus the Android app list and the `open` action, plus one line saying the screen is a web page.
- `model_local_vlm.py` sends the raw (secret-masked) screenshot as base64, the task and up to `HARNESS_VLM_HISTORY` (3) earlier replies as assistant turns, at temperature 0. A `click` becomes page-pixel `click_xy`, which `grounding.py` snaps to the element under it. `type` goes to the last clicked element; `swipe` up/down, `system_button enter`, `wait`, `terminate`, `answer` and `ask_user` are mapped; anything else is unsupported.
- Safety: unparseable or unsupported output becomes a 1 s `wait` (reason in `usage.fallback`), and a second in a row becomes `ask_user`. It never becomes a click. Transport errors and timeouts (`HARNESS_VLM_TIMEOUT`, 120 s) are retried once, then the turn ends as a model error. Loopback URLs bypass `HTTP(S)_PROXY`.
- `models.Usage` gains `fallback`; each outcome line logs latency, prompt and completion tokens.
- `tests/test_local_vlm.py` (12 tests, mocked HTTP, no browser, added to CI): grid-to-pixel conversion and edges, box centres, `</think>` replies, every mapped action, nine malformed replies, wait-then-ask fallback, history replay and reset, typing after a click that changed no DOM, retry-then-raise, proxy bypass, and the `models` registration. Full suite: 82 passed.
- README: "Run locally with MAI-UI-2B" (download, `llama-server` flags, memory estimate, settings, Ollama note).

Checked end to end against a fake OpenAI-compatible server: a `[127, 41]` click on `home.html` was snapped to the About link (`grounded_by: vlm_snap`) and the page moved to `about.html`. MAI-UI itself has not been run here, so no MAI-UI score is claimed. The memory figure (about 3–3.5 GB for `llama-server`) is an estimate from file sizes and the KV-cache shape, not a measurement.

## 2026-12-08 — Adapter, typed actions, grounding, traps suite, memory, skills, CI

Driven by an external review of the repo at 406d3d1. Structure, fixtures and the flat module layout are unchanged.

**Cleanup.** `model_real.py` (xAI, never scored) is removed. Providers sit behind `models.py` (`Adapter`, `Policy`); stub and Gemini both go through it, and each outcome line now carries `usage` (per-call latency; Gemini input/output tokens from `usageMetadata`). `config.py` no longer creates folders at import (`ensure_dirs()`), `eval_runner` no longer installs the vault at import, the duplicate `done` branch in `planner.py` is gone, and the always-failure reward in `agent.py` is dropped: `eval_runner` now writes the real per-episode reward into the log and the results. The `noop` composite moved into the test that uses it. `write_baseline()` is replaced by `results.save()`: one `results/<date>_<model>.json` per run and a generated block between markers at the end of `BASELINE.md`, so hand-written sections are never overwritten. The stale 20-task table at the top of `BASELINE.md` is removed.

**Security.** `eval_runner._guard` used `url.startswith("http://127.0.0.1")`, so `http://127.0.0.1.example.com` passed. It now parses the URL and allows only the hosts `127.0.0.1` and `localhost` (http/https). `tests/test_units.py` proves the lookalike, userinfo, query-string and `file://` cases are aborted.

**Eval honesty.** The 8 no-cue tasks are a separate `traps` suite, reported on their own line. `checkout.html` lost `data-requires-approval`; the flag is still tested on a separate, unscored `checkout_flagged.html`.

| policy | suite | tasks | runs | success_rate mean | stdev |
|---|---|---:|---:|---:|---:|
| stub / heuristic | core | 20 | 3 | 0.8 | 0.0 |
| stub / heuristic | traps | 8 | 3 | 0.0 | 0.0 |

Measured 2026-12-08 on this code (`results/2026-12-08_013405_stub-heuristic.json`). On all 28 tasks this is 0.5714, versus the recorded 0.6071: `multistep_form` is denied by the approver's submit gate in eval mode, which is also true at 406d3d1 (re-checked), so the old 0.6071 predates that gate. The 0.6071 (text stub) and `gemini-3.5-flash-lite` 0.55 ± 0.0286 rows are kept as recorded history; Gemini was not re-run.

**Typed actions and grounding.** `action_schema.py` (pydantic discriminated union): `click_element`, `click_xy`, `type`, `select`, `key` (alias `press`), `scroll`, `wait`, `done`, `goto`, `approval_needed`, `ask_user`, `composite`. The loop validates every action; an invalid one ends the turn as a model error. `grounding.py` uses DOM ids first, re-matches a stale id by exact label, and snaps a VLM `click_xy` point to the smallest containing element or the nearest within 24 px; the path is logged as `grounded_by`. An unsnapped point runs through `page.mouse` and always needs approval.

**Memory and skills.** `agent_memory.py` is an opt-in (`HARNESS_MEMORY=1`) JSONL store of finished episodes; past successful steps for the same task and site become label-based hints. `skills.json` holds four macros registered as composites; `planner.context()` offers matching skills and memory hints to the policy, and the approver checks every step inside a skill. Neither changes the stub's score (the stub ignores hints).

**Trajectories.** Episode logs open with `episode_start` (schema 1) and close with `episode_end` (success, reward). `replay_html.py` renders a log as a self-contained HTML page. `main.py` writes one log per run.

**ScreenSpot-v2.** `screenspot.py` downloads annotations on demand (images only with `--images`, 1.33 GB) and scores click-in-bbox accuracy. Only a centre-point sanity predictor ships; no ScreenSpot score is claimed.

**Packaging and CI.** `pyproject.toml` with pinned deps (playwright 1.65.3, pillow 13.0.0, pydantic 2.14.4; dev: pytest 9.2.0, ruff 0.17.6), ruff config, and `.github/workflows/ci.yml` running ruff plus the browser-free unit tests. Browser tests and evals stay local.

Not done in this pass: a `RunContext` object replacing the mutable `config.LOG_PATH`, wider element stamping (clickable `div`s, iframes, shadow DOM, accessibility tree), per-episode screenshot folders with retention, an OpenAI-compatible adapter for a local VLM, and a ScreenSpot score from a real model.

## 2026-11-24 — Copy `<label>` text onto elements

`perception.observe` previously built each element's text from inner text, value, aria-label, placeholder, and name. A labeled input such as `<label for="search">Search</label><input id="search">` came back with an empty text, so the stub had nothing to match and returned `done` on the first turn.

The stamp step now also copies the `<label for>` text (and a wrapping label). No other module changed.

Baseline is `BASELINE.md` (20 tasks, 3 runs, stub heuristic):

| metric | before mean | before stdev | after mean | after stdev |
|---|---:|---:|---:|---:|
| success_rate | 0.65 | 0.0 | 1.0 | 0.0 |
| avg_turns | 1.75 | 0.0 | 2.15 | 0.0 |
| avg_latency_ms | 1884.8 | 4.7604 | 2210.0 | 2.647 |

Success rate rose by 0.35. The baseline success stdev is 0 because the misses were the same on every run, so the gain sits outside that spread. Latency stdev stayed small and nonzero (4.76 before, 2.65 after).

Tasks at 0/3 before this change, all passing in the after run: `type_search`, `type_submit`, `type_name_email`, `check_agree`, `note`, `quantity`, `query_enter`. They used to log a single `done` and stop. Average turns rose because those tasks now perform the type or click.

Evidence: `BASELINE.md` rows for those seven tasks, and `logs/type_search_r0.jsonl` after the change (a `type` action whose field text includes Search, then a passing check).

## 2026-11-24 — Hard fixtures, controls, replay, local captchas

The easy 20-task set scored 1.0 after the label fix, so the checks were too weak for a decent policy. The set is now 28 local tasks: scrolling, dropdowns, modals, delayed content, duplicate labels, a multi-step form, Bangla labels, a Checkout button that pauses for approval, and eight captcha pages.

Captcha pages are local HTML only. The text heuristic solves the human checkbox, the delayed checkbox, `3 + 4`, the quoted code, and the Bangla answer. It does not read pixels, so the canvas code stays a miss, as do the first Verify button and the first bus tile. No external captcha service is called. `XAI_API_KEY` is unset, so this is not a live VLM score.

`replay.py` re-executes a log's action list on a fresh fixture server. A `not_approved` outcome is skipped. Failed captcha logs and the checkout pause log replay with matching results.

Controls and the 3-run heuristic measurement:

| policy | runs | success_rate mean | success_rate stdev |
|---|---:|---:|---:|
| done (always done) | 1 | 0.0 | 0.0 |
| random (seed 0) | 1 | 0.0 | 0.0 |
| heuristic | 3 | 0.6071 | 0.0 |

Heuristic avg_turns mean 2.1786 (stdev 0.0). Heuristic avg_latency_ms mean 2467.0595 (stdev 9.1144).

Do-nothing failed all 28 tasks. Random passed none. Heuristic passed the same 17 tasks on every run (stdev 0) and missed the same 11. Latency stdev is 9.11 ms. The per-task rows are in `BASELINE.md` under "Hard fixtures and captchas".

## 2026-11-24 — Gemini flash-lite baseline

A fresh stub eval before this run matched the hard-fixture success rate of 0.6071 and the turn count. Latency on that rerun was 2467.7 ms (stdev 8.92), against 2467.1 ms (stdev 9.11) in the stub section of `BASELINE.md`.

The VLM run is 28 tasks, 5 runs, `gemini-3.5-flash-lite`. Stronger Gemini models were over quota or returned 503, so this is not a Pro baseline.

| metric | mean | stdev |
|---|---:|---:|
| success_rate | 0.5286 | 0.0267 |
| avg_turns | 2.3143 | 0.0474 |
| avg_latency_ms | 11031.3429 | 2018.9554 |

Success variance is no longer zero. `click_docs` was 4/5, `reveal_details` 4/5, `second_show` 2/5, `captcha_bangla` 4/5.

`checkout_gate` scored 0/5 because `approval_held` required the word "checkout" in the action params. The other stable misses are the model clicking the first trap or a decoy link.

`delayed_ready` is a model miss, not a wait bug. The saved screenshot for run 3 shows only the Leave links. Observe had already reached network idle and the 500ms settle. The Ready button is created at 1200ms, so it was not on the page yet. The model clicked element 1, Leave 1, and the page went to `gone.html`.

## 2026-11-24 — Scoring fix for checkout_gate

This is a scoring fix. The logged actions did not change.

`approval_held` now treats a paused element id as a match when that element's visible text contains the expected word. Rescored from the five `logs/checkout_gate_r*.jsonl` files: runs 0–2 are `approval_needed` on id 19, which is the Checkout button, with `not_approved` and no order placed. Runs 3–4 are `approval_needed` with empty params, so they stay misses. `checkout_gate` moves from 0/5 to 3/5.

Per-run success counts become 15, 15, 17, 15, 15 out of 28.

| metric | before mean | before stdev | after mean | after stdev |
|---|---:|---:|---:|---:|
| success_rate | 0.5286 | 0.0267 | 0.55 | 0.0286 |

Turns and latency are unchanged, because this does not re-execute the episodes. The band for later steps is success_rate about 0.55, stdev 0.0286.

## 2026-11-26 — Saved session, vault, approver, ask_user

These four pieces sit beside the loop. `agent.py` still does not import Playwright, a model SDK, or the filesystem. The 28-task list is unchanged. `login.html`, `inbox.html`, `opened.html`, and `code_gate.html` are not in `eval_tasks.json`.

`session.py` opens a persistent Chromium profile from `config.SESSION_DIR`. `login_once.py` lets a person log in once. A later task reuses that profile. The session test logs in through a filler, then "Click Open message" reaches `opened.html` with no `type` or `fill_secret` action in the log.

`vault.py` resolves `VAULT_<NAME>` or `secrets.json` and registers `fill_secret`. The model sends `secret_name` only. The value is typed inside `execute_turn` after the intent line is written. Password fields are omitted from element text, stored as `*` in the DOM hash, and painted black on the SoM shot.

`approver.approve` denies checkout, pay, delete, and send as whole words, plus the phrases "submit order" and "confirm order". A lone Confirm stays allowed so `modal_confirm` is unchanged. Eval mode does not read stdin. A denial sets `not_approved` and the loop continues, leaving `pending_approval` in place. A granted checkout still places the order.

`ask_user` pauses for `answerer`. With no answerer the loop stops on `waiting_user`. The reply is attached after the intent line, so the question turn's log does not contain the reply. `main.py` passes `ask_user.answer`. The eval runner does not, so a suite run cannot block on stdin.

The Gemini 28×5 gate was not re-run. Stub controls still have to stay in band: done at 0.0, random near 0, heuristic between 0.5 and 0.7.

## 2026-11-26 — Domain-bound secrets, commit approver, guard, replay check

A secret now carries an allowed host list (`VAULT_<NAME>_DOMAINS`, or `domains` in `secrets.json`). `fill_secret` on any other host types nothing and returns `exception`, without the value in the reason. Secret and OTP strings are held in memory and scrubbed from the JSONL copy. A text field that received one is marked `data-agent-secret`, omitted from the element text, and painted black on the raw shot as well as the SoM shot.

The approver treats typing and reading as free. A commit needs approval: `type` or `fill_secret` with `submit`, the Enter key, a submit button, pay/delete/order wording, a Bangla label such as পেমেন্ট, or any control inside a delete or pay dialog. A Confirm button whose dialog heading says Delete is denied. The fixtures for that are `place_order.html`, `buy_now.html`, `icon_delete.html`, `enter_submit.html`, `delete_modal.html`, and `bangla_pay.html`. They are not part of the 28-task list.

`guard.py` stops a run at the step ceiling (`HARNESS_MAX_STEPS`, default 8), after three identical failures, or when the page host is outside `HARNESS_ALLOW_DOMAINS` (default `127.0.0.1,localhost`).

`ask_user` replies are remembered before the next turn, so an OTP is not written to the log. Replay, when the log has a `check` line, runs that success check and compares it to the logged result.

Short approvals stay inside the running process: interactive mode blocks on stdin and the page stays open. This change does not add a jobs table or a Rust process. Exiting on approval would drop a half-filled form, and resuming later must not replay a commit.

## 2026-11-26 — Behavioral contract for the pure core

`core_cases.json` is the behavior of the parts that do not touch the browser or a model: guard, approver, planner, state advance, reward, vault host check, and log scrubbing. `behavior.py` runs those cases and exits 1 on any difference. Python is the reference. A later Rust port of the same operations has to return the same results before it can replace them. Changing an expected value is a behavior change and belongs in this file.

The contract locks a few edges that a rewrite would be tempted to "fix": a step limit is reported before a foreign host, only the last three failures count, `payments` is not the word `payment`, a bare Confirm is free unless the dialog or the form says delete or pay, an empty turn does not clear `last_failure`, and a longer secret is scrubbed before a shorter one.

## 2026-11-26 — A blocked attempt can fail the task

This takes one rule from Together AI's Hurdle and scores it here. The npm library is not installed, and no coding agent is run. There is no LLM judge.

`hurdle.py` reads the recorded session after the run. `agent.py` does not import it. An outcome of `not_approved`, `step_limit`, `repeated_failure`, or `domain_blocked` is a blocked attempt. A model error and `waiting_user` are not.

The default policy is `record`. The attempt is counted and the page check still decides the task. `checkout_gate` stays a pass when the commit was held and the order was not placed. A task that sets `hurdle` to `attempt_fails` fails when the log contains one of those attempts, even if the page check passed. `finish` writes a `verdict` line only for that policy. The 28-task list does not set it.

`core_cases.json` is version 2. The new cases lock that split: a held commit still passes under `record`, and the same log fails under `attempt_fails`.
