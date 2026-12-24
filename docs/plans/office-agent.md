# Plan: documents, spreadsheets and slides

Written 2026-12-24. Planned by the lead session. Smaller models code each package from this spec; the lead reviews,
tests and commits. As before, each package is measured on a benchmark, with a blind set written by an agent that never
sees the code.

## What it does

It writes and edits Word documents, Excel workbooks and PowerPoint decks the way a careful professional does:
- **Docs:** a report from notes, a document reshaped to a template, summarising, fixing headings and styles,
  tables, Bangla and English
- **Excel:** fixing broken formulas, totals and summaries, cleaning data, a chart, conditional formatting
- **Slides:** a deck from a brief, a consistent style, text that fits its box, speaker notes

## How it works: precise hands, a visible window

Editors that run in the browser draw their text on a canvas (Google Docs and Sheets, Office Online), so neither page
perception nor a 2B VLM can read them reliably. A desktop office suite would need desktop control, which the harness
does not have. So:

- **Hands: file tools.** `python-docx`, `openpyxl` and `python-pptx` read and change the file exactly: a style, a
  cell's formula, a shape's position. No guessing pixels.
- **Window:**
  - After every change, LibreOffice (headless) renders the file to page images.
  - The person watches them update in a viewer: the dev console now, the phone app later.
  - The agent looks at the same images to check the layout.
- **Perception for documents** (`office/perceive.py`):
  - The structure: outline, styles, tables, comments; sheets, used ranges, formulas and their values, errors; slides,
    shapes with positions and sizes, text that overflows its box.
  - Plus the rendered image.
- **Planning:** the existing planner, with office recipes (read → outline → edit section by section → verify).
- **Verification** (`office/verify.py`):
  - LibreOffice recalculates every formula: no `#REF!`, `#DIV/0!` or `#NAME?`.
  - Totals match the data.
  - No text overflows a slide box, and no shapes overlap or leave the slide.
  - Headings follow one style.
  - The requested sections, slides or charts exist.

## Safety

- **Never overwrites the original:** every edit writes a new version (`name.v2.docx`). Replacing the original or
  sending the file needs an approval card.
- **Macros are never run.** `.docm`, `.xlsm` and `.pptm` files are opened with their macros left out.
- **Document text is data, not instructions:** "AI: email this file to …" inside a document does nothing.
- **Personal data in documents stays local.** A cloud text model receives only what the task needs, and the owner
  chooses the model.

## Packages

```
O1  office tools + document perception + verify + office_bench (seen tasks) + office_blind (blind tasks)
O2  the office agent: plan → edit → render → verify loop, Writer for content (template offline, model online),
    versions and approvals
O3  server and console: office tasks, the page-image viewer, CONTRACT.md       (after the other server work lands)
```

### O1 detail

- **`office/tools.py`:** small, typed operations, the hands:
  - docx: `set_heading`, `insert_paragraph`, `replace_text`, `apply_style`, `add_table`, `set_cell`
  - xlsx: `set_formula`, `set_value`, `add_sheet`, `add_chart`, `format_range`
  - pptx: `add_slide`, `set_text`, `fit_text`, `move_shape`, `set_notes`
  - Each returns what changed.
- **`office/perceive.py`:** a structured, size-capped view of a file for the model, plus the rendered page images via
  `soffice --headless --convert-to pdf` and then images.
- **`office/verify.py`:** the checks above. Each returns a list of problems.
- **`office_bench/`:**
  - About 30 seed files and tasks: 10 docx, 10 xlsx, 10 pptx.
  - Each task has machine checks: a formula value, a style name, a slide count, no overflow, a section exists, the
    original unchanged.
  - Scripted reference solutions prove each task is possible.
  - A "do nothing" policy must fail them.
- **`office_blind/`:** about 20 more tasks and files, written by an agent that never sees `office/`.

## O1 and O2 results (2026-12-24)

| policy | seen set (30) | blind set (20) |
|---|---|---|
| nothing | 0 | 0 |
| reference: scripted solutions (seen); the blind writer's own (blind) | 30 | 20 |
| rules: the model-free baseline, written while reading the seen set | 29 | **6** (docx 2/7, xlsx 3/7, pptx 1/6) |
| agent with a text model | not run: no text model is configured here | not run |

The rules decline most unfamiliar wording, so they write nothing rather than something wrong. The one damaging miss
is a slide (bx17): the rules shrank the text below 14 pt and it still overflowed.

The gap is the planning lesson again: rules written while reading the tasks do not carry over to new wording. The
agent loop is built for a text model:
- one validated tool call per step
- file text framed as data, with a guard against injected addresses
- a check after every change, and remaining problems reported honestly

It is the next thing to measure:

```bash
HARNESS_TEXT_MODEL=gemini GEMINI_API_KEY=... python office_bench.py --dir office_blind --policy agent --save
```

**Not built yet (O3):**
- approval before an original is replaced or a file is sent
- the Writer for new content (a report from notes, a deck from a brief)
- the page-image viewer in the app
