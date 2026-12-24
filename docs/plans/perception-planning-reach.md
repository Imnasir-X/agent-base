# Plan: perception, planning and real-world reach

Written 2026-12-24. Planned by the lead session; each work package is coded by a smaller model from the spec below,
then reviewed, tested and committed by the lead.

Rule for every package: **measure first, then improve.** Each area gets a benchmark that needs no VLM. The baseline
is recorded before the fix, and the same benchmark shows the gain.

## Scores now and target

| Area | Now | Why it is low | Target | How we will know |
|---|---|---|---|---|
| Perception | 6 | a fixed tag list: misses clickable divs, custom widgets, shadow DOM, iframes; no occlusion; 20,000-char raw text | 8 | perception benchmark: target recall, name match, blocked detection, page states |
| Planning | 6.5 | the rules planner only splits on "then"; the model planner was never measured; plans are made blind; weak step checks | 8 | plan benchmark on the 144 generated tasks, against their proven solutions |
| Real-world reach | 4 | browser only, local apps only, no login or CAPTCHA handoff, no real-site tasks | 6.5 now, 7.5 once sites are allowed | real-site pack, replayable from recordings; handoff tests |

## Order and dependencies

```
Phase 1 (in parallel, separate files)   A1 perception benchmark   B2 real-site pack + record/replay   C1 plan benchmark
Phase 2                                  A2 perception fixes (needs A1 for its baseline)
Phase 3                                  B1 login/CAPTCHA handoff (needs A2's page states)    C2 site notes + recipes (needs C1)
Phase 4                                  C3 planning after looking and replanning with evidence
Last                                     record real sites live (needs the user to allow the hosts)
```

## A1 — Perception benchmark

- Files: `perception_bench/*.html` (about 24 pages), `perception_bench/targets.json`, `perception_bench.py`,
  `tests/test_perception_bench.py`.
- The pages copy patterns from real sites:
  - clickable divs, custom dropdowns, comboboxes, switches, ARIA checkboxes, tabs, menus
  - icon-only buttons (aria-label, title, svg title, img alt), aria-labelledby, placeholder-only inputs
  - a web component with a shadow-DOM button, a same-origin iframe login form
  - a cookie banner and a modal over the page, a sticky header covering content, below-the-fold items
  - disabled and hidden decoys, a date-picker grid of divs, row actions in tables, contenteditable
  - a loading spinner, a toast, a CAPTCHA box, a login wall
- Each target says what a person wants to click, and is marked in the page with `data-target="<name>"`.
  `targets.json` lists for each page: target name, words its name must contain, whether it is covered, and the
  page states that are present.
- Scores: recall (the target was given an id), name (its text contains the words), blocked (a covered target is
  flagged), false targets (decoys given an id), page states (cookie banner, modal, login, CAPTCHA, loading).
- `python perception_bench.py [--save]`. The baseline is recorded before A2.

## A2 — Perception fixes

- Move the page scripts into `perception_js.py` (`perception.py` stays at most 150 lines).
- **Find more:**
  - roles: checkbox, radio, switch, combobox, option, menuitem, tab, textbox, searchbox, slider, treeitem
  - `[contenteditable]`, `[tabindex]` >= 0, `[onclick]`, `summary`
  - `cursor: pointer` elements, unless an interactive ancestor already covers them
- **Look deeper:** open shadow roots, and same-origin iframes (coordinates offset by the frame). Every place that
  finds an element by id must search frames too, through one helper `actions.locate(page, eid)`.
- **Better names:** aria-labelledby, aria-label, title, alt of an inner img, svg `<title>`, label, text, placeholder.
- New element fields: `role`, `blocked` (the browser's element at the centre is not this element or its
  descendant), `in_view`, `frame` (0 for the main page). Every existing field keeps its meaning.
- `Observation.state`: `{cookie_banner, modal, login, captcha, loading, toast}`. `Observation.summary`: headings,
  main text and tables, at most 4,000 characters. `text` stays as it is, for the checks.
- Must hold:
  - every existing test passes
  - the old eval stays at core 0.8 and traps 0.0 over 3 runs (any change is reported, not hidden)
  - the perception benchmark rises from its baseline

## B2 — Real-site pack with record and replay

- Files: `tasks_web.json` (about 20 read-only tasks on real sites, no login, no purchases), `eval_web.py`,
  `tests/test_eval_web.py`.
- `eval_web.py --record` runs live and saves each task's network traffic as a HAR file in
  `web_recordings/<task>.har` (Playwright `route_from_har(update=True)`).
- `--replay` (the default) serves only from those files and aborts any other request, so runs repeat exactly.
- Checks: answer patterns and URL parts, as in `apps/checks.py`. The allow-list comes from each task's hosts.
- Tested here against a local stand-in site: record once, then replay with the site switched off.

## B1 — Login and CAPTCHA handoff

- When the page state shows a CAPTCHA, or a login wall with no stored secret for the host, the harness itself pauses
  with a question to the person ("Please log in in the browser window, then answer done"). This works with any model.
- On the phone it arrives as an ordinary question card. The session is saved after the person logs in.

## C1 — Plan benchmark

- Files: `plan_bench.py`, `tests/test_plan_bench.py`.
- For each generated task, build the start page's element list without a browser (from the app's HTML), run the
  planner (rules or model, with a fake model call in tests), and score the plan against the task's proven solution:
  - key words covered: the buttons, pages and values the solution needs
  - risky steps marked: refund, send, delete
  - step count
- Report train and held-out templates separately.

## C2 — Site notes and recipes

- `site_notes.json`: short facts per app ("orders list shows 10 per page: search by number"; "reply: open the email,
  Reply, type the message, Send").
- The rules planner gains recipes: task patterns turned into checked steps (open the order page via search, click
  "Mark as paid", expect the status text).
- The model planner gets the notes in its prompt. No recipe may read a task's checks.
- The plan benchmark reports how many templates the recipes cover. Held-out templates are scored but get no recipe
  written for them.

## C3 — Planning after looking, replanning with evidence

- The model planner's prompt gets the page summary and its state, not only element labels.
- A replan gets the failed step's page summary and what changed.

## What stays out of scope

- Desktop and Android control.
- MCP and API tools (next round).
- Training.
- The Flutter app.

## Results (2026-12-24)

| Area | Benchmark | Before | After | Blind set |
|---|---|---|---|---|
| Perception | 23 pages | recall 0.57, blocked 0/3, decoys 4/6, no states or summary | 1.00 on every measure | 15 pages: recall 0.81 to 0.97, blocked 0/6 to 6/6, decoys 6/24 to 3/24 |
| Planning | 144 generated tasks | pass 0.10 | pass 1.00 (built against them) | 60 requests: 6 to 24 passed |
| Real sites | 23 tasks, 7 sites | none | the pack, record and replay, handoff | not recorded yet: the hosts are not allowed here |

Still open:
- Perception: toggles built from a hidden checkbox and a styled slider; content clipped by `overflow: hidden`.
- Planning: the rest of the blind gap needs a language model planner.
- Real sites: record the pack once the hosts are allowed, then fix what the first live run shows.
