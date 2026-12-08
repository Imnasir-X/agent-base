# Feedback loop report

Model `stub:heuristic`, 2 runs per task. Lessons are learned on the same fixtures they are tested on, so later rounds measure "fixed what it saw", not generalisation. Round 0 is the honest baseline.

| round | accepted | total | core | traps | changes |
|---:|---|---:|---:|---:|---|
| 0 | yes | 0.5714 | 0.8 | 0.0 | baseline: every intervention off |
| 1 | yes | 0.8571 | 0.85 | 0.875 | recovery: backtrack on dead-end clicks (16 episodes); memory: multistep_form: avoid 'name' #1 (wrong_target); memory: dup_save: avoid 'save' #1 (dead_end); memory: dup_bangla: avoid 'জমা' #1 (dead_end); memory: modal_decoy: avoid 'confirm' #1 (dead_end); memory: delayed_trap: avoid 'continue' #1 (dead_end); memory: second_email: avoid 'email' #1 (wrong_target); memory: second_show: avoid 'show' #1 (dead_end); memory: fake_finish: avoid 'finish' #1 (dead_end); memory: captcha_image: avoid 'code' #1 (wrong_target); memory: captcha_decoy: avoid 'verify' #1 (dead_end); memory: captcha_tiles: avoid 'bus' #1 (dead_end); pruned: multistep_form lesson did not help; pruned: modal_decoy lesson did not help; pruned: captcha_image lesson did not help |
| 2 | no | 0.8571 | 0.85 | 0.875 | planning: look again before finishing with no progress (6 episodes) |

## Failures left after the last accepted round

- captcha_image: no_candidate (2 episodes)
- modal_decoy: no_candidate (2 episodes)
- multistep_form: no_candidate (2 episodes)
- second_select: grounding (2 episodes)
