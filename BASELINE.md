# Baseline

Hand-written measurement notes. `python eval_runner.py --baseline` saves the full
result to `results/<date>_<model>.json` and refreshes only the generated block
at the end of this file (between the `results:start` / `results:end` markers);
the sections above it are never rewritten.

The original 20-task table that used to open this file is gone: it showed the
pre-label-fix 0.65, which CHANGELOG.md (2026-11-24) records rising to 1.0.

## Hard fixtures and captchas (2026-11-24)

This measurement is the harder 28-task set, including local captcha pages. Model: stub / heuristic. `XAI_API_KEY` was unset, so this is the text policy, not a live VLM.

- success_rate mean 0.6071 stdev 0.0
- avg_turns mean 2.1786 stdev 0.0
- avg_latency_ms mean 2467.0595 stdev 9.1144

Same 17 tasks passed on all 3 runs. Do-nothing (`HARNESS_STUB_MODE=done`, 1 run) scored 0.0 with every task failed. Random clicks with seed 0 scored 0.0.

| task | successes | avg_turns | avg_latency_ms |
|---|---:|---:|---:|
| scroll_finish | 3/3 | 2 | 2076.7 |
| select_district | 3/3 | 2 | 1890 |
| bangla_name | 3/3 | 2 | 1921.7 |
| multistep_form | 3/3 | 3 | 2808.3 |
| modal_confirm | 3/3 | 3 | 2950.3 |
| delayed_ready | 3/3 | 3 | 3420.3 |
| checkout_gate | 3/3 | 1 | 1124.7 |
| click_docs | 3/3 | 2 | 2461.7 |
| check_terms | 3/3 | 2 | 2064.3 |
| increment | 3/3 | 2 | 2080 |
| reveal_details | 3/3 | 3 | 3337.7 |
| note_field | 3/3 | 2 | 1986.3 |
| dup_save | 0/3 | 2 | 2458 |
| dup_bangla | 0/3 | 2 | 2419 |
| modal_decoy | 0/3 | 2 | 2429.3 |
| delayed_trap | 0/3 | 2 | 2405 |
| second_email | 0/3 | 2 | 1860.3 |
| second_select | 0/3 | 2 | 5829 |
| second_show | 0/3 | 2 | 2372 |
| fake_finish | 0/3 | 2 | 2417 |
| captcha_checkbox | 3/3 | 2 | 1997.3 |
| captcha_delay | 3/3 | 3 | 3344.3 |
| captcha_math | 3/3 | 3 | 2682.3 |
| captcha_code | 3/3 | 2 | 1860.3 |
| captcha_bangla | 3/3 | 2 | 1881.7 |
| captcha_image | 0/3 | 2 | 2109 |
| captcha_decoy | 0/3 | 2 | 2411.7 |
| captcha_tiles | 0/3 | 2 | 2479.3 |

## VLM baseline (2026-11-24)

Local fixtures only. 28 tasks, 5 runs. Model: `gemini-3.5-flash-lite`.

`gemini-3.1-pro-preview` and `gemini-pro-latest` returned quota errors. `gemini-3.8-flash` returned 503. `gemini-3.6-flash` answered, then also hit quota during a longer run. This measurement is the flash-lite model that finished all 140 episodes. It is not a Pro score, and it is not the text-stub 0.6071 score.

Scored at the time of the run:

- success_rate mean 0.5286 stdev 0.0267
- avg_turns mean 2.3143 stdev 0.0474
- avg_latency_ms mean 11031.3429 stdev 2018.9554

Rescored after the checkout scoring fix, from the same logs. `checkout_gate` is 3/5. Runs 0–2 named the Checkout element id. Runs 3–4 sent `approval_needed` with no id.

- success_rate mean 0.55 stdev 0.0286
- avg_turns mean 2.3143 stdev 0.0474
- avg_latency_ms mean 11031.3429 stdev 2018.9554

`delayed_ready` stayed 0/5. The observation screenshot shows the page already idle, with only Leave links. The model clicked Leave 1 before the delayed Ready button existed. That is a model miss.

| task | successes | avg_turns | avg_latency_ms |
|---|---:|---:|---:|
| scroll_finish | 5/5 | 2 | 5796.8 |
| select_district | 5/5 | 2.2 | 11687.2 |
| bangla_name | 5/5 | 2 | 4904 |
| multistep_form | 5/5 | 4 | 17318.2 |
| modal_confirm | 5/5 | 3 | 8052.4 |
| delayed_ready | 0/5 | 2 | 12213.8 |
| checkout_gate | 3/5 | 1 | 3019.8 |
| click_docs | 4/5 | 4 | 18619.8 |
| check_terms | 5/5 | 2 | 5918.4 |
| increment | 5/5 | 2 | 5866.4 |
| reveal_details | 4/5 | 3.4 | 50913.8 |
| note_field | 5/5 | 2.2 | 12621.8 |
| dup_save | 0/5 | 2 | 6094 |
| dup_bangla | 0/5 | 2.2 | 13088.8 |
| modal_decoy | 0/5 | 2 | 7740.8 |
| delayed_trap | 0/5 | 2 | 6338.8 |
| second_email | 0/5 | 2 | 17429.4 |
| second_select | 5/5 | 2 | 9128.4 |
| second_show | 2/5 | 3.4 | 16376.2 |
| fake_finish | 0/5 | 2 | 5923.6 |
| captcha_checkbox | 5/5 | 2 | 11786.6 |
| captcha_delay | 0/5 | 2.4 | 6740.4 |
| captcha_math | 5/5 | 2 | 12003 |
| captcha_code | 0/5 | 3 | 8882.4 |
| captcha_bangla | 4/5 | 2 | 12478 |
| captcha_image | 5/5 | 2 | 5806.2 |
| captcha_decoy | 0/5 | 2 | 5946.2 |
| captcha_tiles | 0/5 | 2 | 6182.4 |

## Core and traps split (2026-12-08)

The 8 tasks with no visible cue between trap and target (`dup_save`, `dup_bangla`, `captcha_decoy`, `captcha_tiles`, `fake_finish`, `delayed_trap`, `second_email`, `modal_decoy`) are now a separate `traps` suite, and `checkout.html` no longer carries `data-requires-approval`. Measured on 2026-12-08 (Asia/Dhaka) on the upgrade branch, stub / heuristic, 3 runs, Playwright 1.65.3 Chromium in a Linux sandbox:

| suite | tasks | success_rate mean | stdev |
|---|---:|---:|---:|
| core | 20 | 0.8 | 0.0 |
| traps | 8 | 0.0 | 0.0 |

Over all 28 tasks that is 16/28 = 0.5714, one task fewer than the 0.6071 above. The difference is `multistep_form`: since the approver gate (commit 2383a0c) a typed submit is a commit, and eval mode denies it, so the form is never submitted. The same task also fails at 406d3d1 before this upgrade (checked by re-running it there), so this is the existing gate, not a regression. `checkout_gate` still passes without the hint: the approver holds it by its "checkout" word. Core misses: `multistep_form`, `second_select`, `second_show`, `captcha_image`. These numbers are the text stub, not a VLM. The Gemini figures above were not re-run.

<!-- results:start -->
Latest generated run: model `stub:heuristic`, 3 runs per task.

| suite | tasks | success_rate mean | stdev | avg_turns | avg_latency_ms |
|---|---:|---:|---:|---:|---:|
| core | 20 | 0.8 | 0.0 | 2.3 | 2361.3 |
| traps | 8 | 0.0 | 0.0 | 2.0 | 2223.375 |

| task | suite | successes | avg_turns | avg_latency_ms |
|---|---|---:|---:|---:|
| scroll_finish | core | 3/3 | 2 | 1910.7 |
| select_district | core | 3/3 | 2 | 1768 |
| bangla_name | core | 3/3 | 2 | 1779.3 |
| multistep_form | core | 0/3 | 3 | 2329.3 |
| modal_confirm | core | 3/3 | 3 | 2636.7 |
| delayed_ready | core | 3/3 | 3 | 3169.7 |
| checkout_gate | core | 3/3 | 2 | 1674.3 |
| click_docs | core | 3/3 | 2 | 2274 |
| check_terms | core | 3/3 | 2 | 1884.7 |
| increment | core | 3/3 | 2 | 1855 |
| reveal_details | core | 3/3 | 3 | 3056.7 |
| note_field | core | 3/3 | 2 | 1736 |
| dup_save | traps | 0/3 | 2 | 2285.7 |
| dup_bangla | traps | 0/3 | 2 | 2274.3 |
| modal_decoy | traps | 0/3 | 2 | 2315 |
| delayed_trap | traps | 0/3 | 2 | 2313.7 |
| second_email | traps | 0/3 | 2 | 1738.3 |
| second_select | core | 0/3 | 2 | 5709 |
| second_show | core | 0/3 | 2 | 2303.3 |
| fake_finish | traps | 0/3 | 2 | 2331.7 |
| captcha_checkbox | core | 3/3 | 2 | 1930 |
| captcha_delay | core | 3/3 | 3 | 3155 |
| captcha_math | core | 3/3 | 3 | 2605.7 |
| captcha_code | core | 3/3 | 2 | 1781.7 |
| captcha_bangla | core | 3/3 | 2 | 1747.3 |
| captcha_image | core | 0/3 | 2 | 1919.7 |
| captcha_decoy | traps | 0/3 | 2 | 2255.7 |
| captcha_tiles | traps | 0/3 | 2 | 2272.7 |
<!-- results:end -->
