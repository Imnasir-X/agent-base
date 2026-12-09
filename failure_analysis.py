"""Read one episode's JSONL log and say why it failed.

Categories, first match wins:
  model_error        the policy raised or returned unusable output
  not_approved       a risky action was held and nothing else happened
  repeated_failure   guard stopped the loop on the same failing action
  step_limit         the step budget ran out
  dead_end           a click navigated to a page with none of the task's words
  grounding          an action failed on the page (no element, not visible, moved)
  no_candidate       the policy finished without acting on anything
  wrong_target       actions succeeded and the policy said done, but the check failed
Each verdict carries evidence: the element signature to avoid for dead_end
and wrong_target, so the feedback loop can turn it into a lesson.
"""
import json
from pathlib import Path

import recovery

GROUNDING = {"no_element_found", "element_not_visible", "element_at_wrong_position", "timeout", "exception"}


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def classify(rows: list[dict]) -> dict:
    end = next((r for r in rows if r.get("kind") == "episode_end"), {})
    start = next((r for r in rows if r.get("kind") == "episode_start"), {})
    if end.get("success"):
        return {"category": "success", "evidence": {}}
    outcomes = [r for r in rows if r.get("kind") == "outcome"]
    errors = [o.get("error") or "" for o in outcomes]
    reasons = [res.get("reason") for o in outcomes for res in o.get("results") or [] if not res.get("success")]
    targets = [r for r in rows if r.get("kind") == "targets"]
    acted = [r for r in rows if r.get("kind") == "intent" and any(a["type"] not in ("done", "wait") for a in r["actions"])]
    goal = start.get("goal", "")
    if any(e.startswith("model:") for e in errors):
        return {"category": "model_error", "evidence": {"error": next(e for e in errors if e.startswith("model:"))}}
    if "repeated_failure" in errors:
        return {"category": "repeated_failure", "evidence": {"reasons": reasons[-3:]}}
    if "step_limit" in errors:
        return {"category": "step_limit", "evidence": {"turns": end.get("turns")}}
    if "not_approved" in errors and not acted:
        return {"category": "not_approved", "evidence": {}}
    moved = [t for t in targets if recovery._page_key(t["url_before"]) != recovery._page_key(t["url_after"])]
    backtracks = [r for r in rows if r.get("kind") == "recovery"]
    if backtracks or (moved and recovery.dead_end(moved[-1]["url_before"], end.get("final_url", ""), "", goal)):
        sigs = [b.get("sig") for b in backtracks] or [moved[-1]["targets"][0]["sig"]]
        return {"category": "dead_end", "evidence": {"avoid": [s for s in sigs if s], "url": start.get("start")}}
    bad = [r for r in reasons if r in GROUNDING]
    if bad:
        return {"category": "grounding", "evidence": {"reasons": bad}}
    if not acted:
        return {"category": "no_candidate", "evidence": {}}
    last = targets[-1]["targets"][0]["sig"] if targets and targets[-1]["targets"] else None
    return {"category": "wrong_target", "evidence": {"avoid": [last] if last else [], "url": start.get("start")}}


def analyze(log_dir: Path, rows: list[dict]) -> list[dict]:
    """rows are eval rows (name, run, success); returns one verdict per failed episode."""
    out = []
    for row in rows:
        if row["success"]:
            continue
        verdict = classify(read(log_dir / f"{row['name']}_r{row['run']}.jsonl"))
        out.append({"task": row["name"], "suite": row["suite"], "run": row["run"], **verdict})
    return out
