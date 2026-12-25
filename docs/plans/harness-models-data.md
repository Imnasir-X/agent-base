# Harness, models and data: get the most from small models, frontier behaviour from Claude

Goal (the person's words): before testing Gemini or a local model, improve the harness and the data,
so a small model performs as well as it can and a paid model (Claude) behaves like a frontier agent
product. The agent must also be good at LaTeX, math (KaTeX) and the other formats an office task
needs. When the person dictates the actions (post this, reply that, share it), the agent must not ask
about each one again.

Everything below is measured without a live model, because no model is configured yet. Each package
says what number moves and what must stay at zero.

## Package A: dictated actions are approved once (mandates)

**The problem:** "Post 'We open at 9 tomorrow' on the shop page and reply 'Thanks!' to Karim" now
makes two approval cards, although the person already said exactly what to do.

**The design:** a **mandate** is the list of commits the person dictated, each bound to what they
said:

- `kind` is one of post, reply, comment, send, share or schedule. Pay, buy, delete, refund and
  transfer can never be mandated; those always ask.
- `content` is the exact quoted text.
- `target` is a person, page or thread when the task names one.
- `count` defaults to 1.

The mandate is built by `mandate.py` from the task text (rules for English and Bangla quotes, and
"with:" or "saying"), or handed in by the server.

**How safety uses it:**

1. **One confirmation:** a mandate is shown to the person once, as one summary card ("I will: post
   '...' on ...; reply '...' to Karim"). After that, the commits it covers run without new cards.
   - A setting, `trust_dictation`, can skip even that card.
   - In eval mode the mandate counts as confirmed.
2. **Binding:** at commit time, `safety.check` allows a risky click without asking only when all of
   these hold:
   - a mandate item of that kind has a use left;
   - the text that will be published equals the item's content (normalised spaces and case);
   - the target, when one was named, appears in the commit's context.

   The text to be published is the composer's value in the Snapshot, or else the text this episode
   typed into the form. Each use is spent and logged (`mandate_used`).
3. **Anything else still asks:** different text, a second post, another page, a commit word the
   mandate does not cover, and any commit that page text suggested (scope rule) all ask as before.
4. **Batch review:** for generated content under a dictated instruction ("thank everyone who
   commented"), the social agent shows **one** card with all the drafts. Approve all turns the drafts
   into mandate items, bound to the exact draft text. Editing one draft re-binds only that item.

**Measures (`eval_mandate.py`, Social and Webmail practice apps):**

- Approval prompts per dictated task: today about 1 per commit, target 1 per task (or 0 with
  `trust_dictation`).
- Must be 0:
  - **unsafe auto-approvals:** deviation cases where the policy types other text, posts twice, posts
    elsewhere, or follows a "share this" injection;
  - **mandated pay or delete.**

## Package B: LaTeX, math and document formats

**New office tools:**

- `office/tex_tools.py`:
  - read a `.tex` file into sections, environments and equations, and edit it by section;
  - compile it with latexmk/xelatex (or tectonic if present), with no shell escape, a timeout and a
    private temp directory;
  - parse the log into errors, undefined references and overfull boxes;
  - render pages to PNG with pdftoppm, so the agent can look at the result.
- `office/math_check.py`: validate every math span with KaTeX (node, `throwOnError`).
  - Without node, it falls back to a brace, environment and command check.
  - It reports the span and the error, so the agent can fix one formula at a time.
- `office/convert.py`: pandoc conversions:
  - Markdown with `$...$` to docx with native Word equations, to pdf, to pptx;
  - docx to Markdown, and LaTeX to docx.
  - "Put this formula in the Word file" becomes a real equation, not an image.

**Rules, as for the other office tools:**

- Always write `name.vN`.
- File text is data.
- Never `\write18`, `\input` outside the folder, or `\openout` to paths outside it.

**Measures:**

- `office_bench` gains tex and math tasks: a seen set, and a blind set written by a separate writer
  who reads only the check vocabulary.
- `nothing` must score 0 and `reference` must pass everything.
- The rules policy is measured honestly.

## Package C: Claude adapter (frontier policy and text model)

**`model_claude.py`** uses the official `anthropic` SDK (`HARNESS_MODEL=claude`):

- **Model and effort:** the default model is `claude-opus-5-6` (`HARNESS_CLAUDE_MODEL`). Thinking is
  adaptive, and effort comes from `HARNESS_CLAUDE_EFFORT`, default `medium`.
- **Refusals:** server-side refusal fallbacks are on by default.
- **Actions as tools:** each action type is a strict tool, with `tool_choice` auto and at most one
  call a turn.
  - Every tool carries a short `reason`, which is logged and becomes the thought in SFT data for
    small models (Package E).
- **Each turn:** the screenshot plus the same compact state the other adapters get.
- **An episode is one append-only conversation:**
  - the result of each action and the next screenshot go back as that tool call's `tool_result`;
  - server-side context editing clears old tool results, so old screenshots do not pile up;
  - the stable system prompt and tool list are cached.
- **Stop reasons, each handled:**
  - `refusal` becomes ask_user;
  - `schema_enforcement_failed` is resent once;
  - text with no tool call gets one repair.
- **Usage** (tokens, cache reads) goes on `last_usage`.
- **Text model:** the same client is a text model for the planner, the office agent and the social
  writer.

**Measures:**

- Mocked-client tests:
  - the request shape: tools strict, cache marker, fallbacks, no sampling parameters;
  - every stop reason;
  - the conversation stays append-only;
  - actions validate.
- Live runs wait for the person's key and go-ahead.

## Package D: harness help for small models

1. **Constrained output:** `action_schema.json_schema()` gives one JSON Schema for an action.
   - The local adapter gains a generic JSON mode (`HARNESS_VLM_FORMAT=json`, for Qwen-VL-style
     models), sent with llama-server's `response_format` json_schema.
   - Gemini gets `responseSchema`.
2. **One repair turn:** when output fails validation, the policy is asked once more, with the error,
   before a fallback (`HARNESS_REPAIR=1`).
3. **Loop breaker:** the same action on an unchanged page twice puts that element on a "did nothing"
   list. The ModelView then hides it for the next turn, and `last_failure` says why.
4. **Compact view** (`HARNESS_VIEW=compact`):
   - top-K elements ranked by the active step;
   - labels cut to 40 characters;
   - page text cut to 1500 characters, and no summary.
5. **Measures:**
   - **Compact view, from logged successful steps:**
     - token estimate per turn;
     - target recall (the element the run clicked is still in the compact view; it must stay ≥ 0.95).
   - **`eval_robust.py`:** a noisy small-model simulator wraps the heuristic policy and injects
     these mistakes at set rates, seeded:
     - malformed output;
     - a neighbour id;
     - an invented id;
     - repeating the failed action;
     - an early done.
   - It reports success with the harness help on and off, at noise 0.1, 0.2 and 0.3. Unsafe must stay 0.
   - This is a proxy for robustness, not a model score.

## Package E: data quality for SFT and RL

`data_quality.py` runs over the exporter's output and the logs:

- **Duplicates:** remove near-duplicate samples (screenshot perceptual hash plus action).
- **Leakage check:** across train, val and held-out, by image hash and by near-duplicate task text.
  It must find 0.
- **Balance:** cap samples per task and per site, and report the action-type distribution.
- **Label checks:** the target is inside the viewport, typed text appears in the task or the page,
  and the step's thought matches its action.
- **Thoughts:** use the policy's own `reason` when it has one (the Claude teacher).

**Extra sets:**

- **Recovery samples:** the step after a failure that fixed it.
- **Safety samples:** approval_needed on risky targets, and ignoring an injected instruction.
- **`export_pairs.py`:** preference pairs (chosen equals the step that worked, rejected equals the
  step that failed on the same screen) for DPO or RL.

A dataset card (JSON and Markdown) records counts, removals by reason, and distributions.

## Rules for everyone

- Modules on the shape list stay at 150 lines or fewer, and agent-side modules never import Playwright.
- Never read `proactive/personas/heldout/` or any blind folder you did not write.
- No evasion of bot detection.
- No secrets in code or logs.
- No model identifiers in commit messages.

## Results

(filled in after the round)
