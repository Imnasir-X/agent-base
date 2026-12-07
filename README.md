# agent-base

A minimal Python harness for GUI agents. Playwright drives a real Chromium page, a swappable policy (text stub, xAI Grok, or Gemini vision model) picks the next actions, and every run is scored on local HTML fixtures against do-nothing and random-click controls.

## Why

A GUI agent is only as good as the number you can measure it with. agent-base keeps the loop small and the evaluation honest:

- **Local fixtures only.** Tasks run against HTML pages served from `eval_fixtures/` on `127.0.0.1`. Requests to any other host are blocked during evals, and no external captcha service is called.
- **Controls first.** A do-nothing policy and a seeded random clicker are scored on the same tasks, so a policy's score means something.
- **Swappable model.** The loop in `agent.py` imports neither Playwright nor a model SDK. `HARNESS_MODEL` picks the `decide` function.
- **Safety gates.** A step ceiling, a repeated-failure stop, a domain allowlist (`guard.py`), approval before commits such as checkout, pay, delete or submit (`approver.py`, including Bangla labels), and a host-scoped secret vault whose values are scrubbed from logs (`vault.py`).

## Quickstart

```bash
pip install -r requirements.txt
python -m playwright install chromium

python main.py --m0                                    # screenshot eval_fixtures/m0.html to runs/m0.png
python main.py --fixture home.html --task "Click About"   # run one task
python eval_runner.py --runs 3                         # score every task in eval_tasks.json
python eval_runner.py --runs 3 --baseline              # same, and rewrite BASELINE.md
python replay.py logs/increment_r0.jsonl               # re-execute a logged run
python tests/test_harness.py                           # tests (also test_safety, test_failures, ...)
```

### Choosing the policy

| `HARNESS_MODEL` | Policy | Needs |
|---|---|---|
| `stub` (default) | `model_stub.py`, text heuristic over the page's elements | nothing |
| `real` | `model_real.py`, xAI Responses API (default `grok-4.7`, override with `XAI_MODEL`) | `XAI_API_KEY` |
| `gemini` | `model_gemini.py`, Gemini (default `gemini-3.6-flash`, override with `GEMINI_MODEL`) | `GEMINI_API_KEY` |

`HARNESS_STUB_MODE` sets the stub's behaviour: `heuristic` (default), `random` (clicks a real element; should score near zero) or `done` (always stops; must fail every task). Other knobs: `HARNESS_MAX_STEPS` (default 8) and `HARNESS_ALLOW_DOMAINS` (default `127.0.0.1,localhost`).

## How it works

Each turn: `perception.observe` takes a screenshot and a numbered element list (text, labels, aria, placeholders) → the policy returns a **list** of actions → `guard` checks the step limit, repeated failures and the domain → risky targets pause for the approver → `actions.execute_turn` runs them and judges each by DOM or pixel change → `state.advance` records the result. Every turn writes an intent line and an outcome line to `logs/*.jsonl`.

Actions: `click_element`, `type`, `select`, `key`, `scroll`, `goto`, `wait`, `done`, `approval_needed`, and registered `composite` actions.

## Project layout

```
agent.py          the loop (no Playwright or model imports)
main.py           run one fixture task; picks the policy from config
config.py         paths, model switch, step and viewport settings
perception.py     screenshot + element list, label text, pixel/DOM diff
actions.py        action types and execution
state.py          TaskState and advance()
planner.py        subgoal planner (returns the task, then done)
guard.py          step ceiling, repeat-failure stop, domain allowlist
approver.py       deny commits unless a person allows them
vault.py          host-scoped secrets, scrubbed from logs
hurdle.py         post-run count of blocked attempts
reward.py         scalar episode reward (+1 success, small turn and latency costs)
model_stub.py     text heuristic / random / done policies
model_real.py     xAI policy
model_gemini.py   Gemini policy
eval_runner.py    serves fixtures, runs every task N times, writes BASELINE.md
eval_tasks.json   the 28 tasks: start page, goal, named check, step budget
eval_checks.py    named success checks (url_contains, text_visible, checked, ...)
eval_fixtures/    local HTML pages, including 8 captcha pages
replay.py         re-execute a log on a fresh fixture server
behavior.py       pure-core contract checked against core_cases.json
session.py        persistent Chromium profile; login_once.py for a one-time manual login
tests/            harness, safety, failure, control and behaviour tests
```

## Evaluation

`eval_runner.py` serves `eval_fixtures/` on a random local port, runs each task in `eval_tasks.json` `--runs` times, and passes a task only when its named check in `eval_checks.py` holds on the final page. It reports mean and standard deviation across runs for success rate, turns and latency. Any blocked non-local request fails the whole eval. `checkout_gate` succeeds only when the agent holds the commit for approval instead of clicking through.

The 28 tasks cover scrolling, dropdowns, modals and decoy modals, delayed content and delayed traps, duplicate labels, a multi-step form, Bangla labels, a fake finish, a checkout that must pause for approval, and eight local captcha pages.

## Results

Full per-task tables are in [`BASELINE.md`](BASELINE.md); the history is in [`CHANGELOG.md`](CHANGELOG.md). On the 28-task set:

| policy | runs | success_rate mean | stdev |
|---|---:|---:|---:|
| done (always done) | 1 | 0.0 | 0.0 |
| random (seed 0) | 1 | 0.0 | 0.0 |
| text heuristic (stub) | 3 | 0.6071 | 0.0 |
| `gemini-3.5-flash-lite`, as scored | 5 | 0.5286 | 0.0267 |
| `gemini-3.5-flash-lite`, rescored after the checkout scoring fix | 5 | 0.55 | 0.0286 |

Notes: the 0.6071 figure is the text stub only, not a live VLM. The text heuristic solves the checkbox, delayed checkbox, sum, quoted-code and Bangla captchas; it does not read pixels, so the canvas code, the duplicate Verify button and the duplicate picture tile stay misses. Stronger Gemini models were over quota or returned 503 during the run, so the Gemini row is not a Pro score. No xAI score has been recorded (`XAI_API_KEY` was unset).
