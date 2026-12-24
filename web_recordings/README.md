Recorded traffic for `tasks_web.json`: one Playwright HAR archive per task (`<task id>.zip`).
`python eval_web.py` replays only from these; anything not recorded is aborted and counted.
Re-record a task with `python eval_web.py --record --task ID` (needs a policy) or `--snapshot --task ID` (start page
and the task's `pages` only). Tasks with `record_from` must be recorded on your own machine: the site refuses the
cloud browser.
