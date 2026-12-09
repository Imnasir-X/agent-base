# Changelog

## 2026-12-09 — Require approval for bare confirmation labels

- Bare `Confirm` labels now require approval even without risky dialog context, including email-confirmation buttons.
- The long-task browser test supplies an explicit approval only for the exact deactivation confirmation and target included in its task.
- Plan failure handling defaults missing retry counters to zero for legacy contract states.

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

## 2026-11-26 — Plan once, then one subgoal at a time

Tasks with no plan are unchanged: the subgoal is the whole task, and the first success still means done. The 28-task list does not include `users.html`. No model was called to write or run a plan.

When `state.plan` is set, the cursor walks the subgoals. A deterministic subgoal runs its `action` and does not call `decide`. Any other subgoal gets one `decide` call. A commit subgoal spends a read-only turn first: clicks on that turn are not executed, and the `review` check plus the precondition have to pass before the commit turn. The approver still sees the commit itself.

A failed check retries that same subgoal once and passes `last_failure` in. The page is not reloaded. A second failure ends the episode. `notes` receives a field only after `value_equals` or `input_value` passes. `{row.field}` is the spreadsheet value bound at the start. `{notes.field}` does not resolve before that.

`text_visible` reads text on the page, not an input's value, so the pre-save checks use `value_equals`. The hand-written template is `plans/create_user.json`. `planner_prompt.py` holds the prompt that would ask a model for a plan in that shape. The loop does not send it.

`core_cases.json` is version 3. The new cases lock that one successful action does not finish a plan, that a commit without a review is rejected, and that the second failed check stops the episode. `measure` reports per-subgoal pass rate, fixture pass rate, and fixture stdev. A subgoal a run never reached counts as a miss.

The Save button on `users.html` stayed disabled because the page used `var name` for the name field. In a browser that assigns `window.name`, so the element was stringified and the refresh always saw a missing value. `select` is not the cause: Playwright's `select_option` fires `input` and then `change`, and a page that listens for those events enables its button. The fixture now names the elements `nameBox`, `emailBox`, `roleBox`, and `saveButton`.

A value check does not copy a password, a `data-agent-secret` field, a code/otp/pin id, or a vault value into `notes`. Whatever is stored is then passed through the same scrubber as the JSONL. An invalid plan, or one with an unbound `{row.*}` or `{base}`, is refused by `try_attach` and the task stays on the unplanned loop. No model is asked to write a plan yet.

`plan_stability.run_episode` is the adapter for the external stability harness. With the plan-following stub, baseline was 30/30, stdev 0. `code_submit` was 10/10 and never left the page. `duplicate_save` and `late_save` were 0/10: every episode reached Save and missed it, with 20 decoy hits each, because the one replan clicked again inside the same failure. Flash-Lite has not run this plan.

## 2026-11-27 — Busy Save, duplicate labels, eval submit grant

`enabled` now means the control is not disabled, not `aria-disabled="true"`, and not `aria-busy="true"`. A retry waits up to 3 seconds and checks that precondition again. A control that is still busy fails as `precondition: busy`. The plan-following stub still clicks the first exact Save, and a test locks that `duplicate_save` miss. Duplicate labels gain `under`, `in`, and `pos` on the element list the model sees. `HARNESS_CONTEXT=0` leaves those fields out.

Of the 28 tasks, only `multistep_form` needs a submit to land. Its check stays "Submitted". Eval writes an `eval_grant` line and allows that benign submit. Pay, delete, checkout, and order stay denied, and `checkout_gate` still expects the commit to be held. `type_submit` and `query_enter` are in the retired 20-task table, not in the 28, so they are not 0.107 of this score. One task is 0.0357. The approver itself is unchanged.

`late_save` with the plan-following stub, 10 episodes × 3 rounds, on 2026-11-27: pass 1.00, stdev 0.000, streak 30, per-subgoal 1.00 1.00 1.00 1.00 1.00. Gate passed. Each episode still recorded one `early_save`, because an earlier input's timer can clear `aria-busy` while the click hold is still running. The retry then saved the user.

The first Flash-Lite smoke typed "Row 3 Name" because the prompt never included the row. A planned turn now puts the bound `value_equals` fields into `state.fields` and may return every action that subgoal needs. Code-like ids are omitted and the dict is scrubbed. An unplanned turn still asks for exactly one action, so the 28-task prompt is unchanged.

The local brain is `Qwen/Qwen3-VL-2B-Instruct`. The 4 GB checkpoint is in `models/Qwen3-VL-2B-Instruct` and is not committed. This machine has no GPU, so `HARNESS_MODEL=qwen` does not load that checkpoint. It posts the SoM image to a llama-server at `QWEN_URL` (default `http://127.0.0.1:8088`). The server used on 2026-12-05 was llama.cpp b12977, CPU only, with `Qwen3VL-2B-Instruct-Q4_K_M.gguf` and `mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf`.

One create-user episode that day, plan `plans/create_user.json`, row Ada / ada@example.com / Admin. It did not finish. Open Users passed. The model then clicked the Name field (`no_screen_change`) and, on the one allowed retry, clicked Save (Playwright `timeout`). It never typed the row. The episode stopped before the role, review, and save checks. This is not a 28-task score. Log: `logs/stability_9003.jsonl`.
