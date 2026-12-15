"""Static HTML viewer for one trajectory log (logs/*.jsonl). No server needed.

    python replay_html.py logs/increment_r0.jsonl -o runs/increment_r0.html

A plan, when the run had one, is shown first as a checklist per version
([x] done, [>] active, [!] failed, [ ] to do). Each turn shows the numbered SoM screenshot (a dot marks any x,y point),
the actions with their grounding path, the result, latency and token usage. Screenshots are embedded as base64, so the
file can be shared on its own. Masked fields stay masked: the saved shots
already have secrets blacked out and log params are scrubbed.
"""
import argparse
import base64
import html
import json
from pathlib import Path

SCHEMA = 1


def load(path: Path) -> dict:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    outcomes = {row["turn_id"]: row for row in rows if row.get("kind") == "outcome"}
    turns = [(row, outcomes.get(row["turn_id"], {})) for row in rows if row.get("kind") == "intent"]
    meta = {row["kind"]: row for row in rows if row.get("kind") in ("episode_start", "episode_end", "check")}
    return {"turns": turns, "plans": plans(rows), **meta}


def plans(rows) -> list[dict]:
    """Every plan version with its steps' final status, from plan / step_done / step_failed lines."""
    out = []
    for row in rows:
        kind = row.get("kind")
        if kind == "plan":
            steps = [dict(step) for step in row.get("steps") or []]
            first = next((i for i, step in enumerate(steps) if step.get("status") != "done"), None)
            if first is not None:
                steps[first]["status"] = "active"
            out.append({"version": row.get("version"), "source": row.get("source"), "note": row.get("note"), "steps": steps})
        elif kind in ("step_done", "step_failed") and out:
            steps, index = out[-1]["steps"], int(row.get("index", -1))
            if 0 <= index < len(steps):
                steps[index]["status"] = "done" if kind == "step_done" else "failed"
                if kind == "step_done" and index + 1 < len(steps):
                    steps[index + 1]["status"] = "active"
    return out


def _plans(items) -> str:
    from plan import checklist
    return "".join(f"<section class=plan><h2>Plan v{html.escape(str(p['version']))} · {html.escape(str(p['source']))}"
                   f" · {html.escape(str(p['note'] or ''))}</h2><pre>{html.escape(chr(10).join(checklist(p['steps'])))}</pre></section>"
                   for p in items)


def _img(path: str) -> str:
    try:
        data = base64.b64encode(Path(path).read_bytes()).decode()
    except OSError:
        return "<p class=miss>screenshot not found: " + html.escape(path or "") + "</p>"
    return f'<img src="data:image/png;base64,{data}">'


def _marks(actions) -> str:
    out = []
    for action in actions:
        params = action.get("params") or {}
        if "x" in params and "y" in params:
            out.append(f'<i class=dot style="left:{float(params["x"]) - 6}px;top:{float(params["y"]) - 6}px"></i>')
    return "".join(out)


def _turn(index: int, intent: dict, outcome: dict) -> str:
    obs = intent.get("observation") or {}
    acts = intent.get("actions") or []
    res = outcome.get("results") or []
    rows = "".join(
        f"<li><b>{html.escape(a.get('type', ''))}</b> {html.escape(json.dumps(a.get('params') or {}, ensure_ascii=False))}"
        f" → {'ok' if i < len(res) and res[i].get('success') else html.escape((res[i].get('reason') if i < len(res) else '') or 'not run')}</li>"
        for i, a in enumerate(acts))
    usage = outcome.get("usage") or {}
    meta = f"latency {outcome.get('latency_ms', '?')} ms · tokens in {usage.get('input_tokens')} out {usage.get('output_tokens')}"
    error = f"<p class=err>error: {html.escape(str(outcome.get('error')))}</p>" if outcome.get("error") else ""
    return (f'<section><h2>Turn {index} · step {intent.get("step")}</h2><p class=url>{html.escape(obs.get("url", ""))}</p>'
            f'<div class=shot>{_img(obs.get("som", ""))}{_marks(acts)}</div><ul>{rows}</ul><p class=meta>{meta}</p>{error}</section>')


def render(path: Path) -> str:
    data = load(path)
    start, end, check = data.get("episode_start") or {}, data.get("episode_end") or {}, data.get("check") or {}
    head = (f"<h1>{html.escape(start.get('goal') or (data['turns'][0][0].get('task') if data['turns'] else path.name))}</h1>"
            f"<p>model {html.escape(str(start.get('model', '?')))} · success {end.get('success', check.get('success', '?'))}"
            f" · reward {end.get('reward', '?')} · turns {len(data['turns'])}</p>")
    body = _plans(data["plans"]) + "".join(_turn(i + 1, intent, outcome) for i, (intent, outcome) in enumerate(data["turns"]))
    style = ("body{font:14px sans-serif;max-width:1180px;margin:20px auto}section{border-top:1px solid #ccc;padding:8px 0}"
             ".shot{position:relative;display:inline-block}.shot img{max-width:1100px;border:1px solid #999}"
             ".dot{position:absolute;width:12px;height:12px;border-radius:6px;background:#0af;border:2px solid #fff}"
             ".err{color:#b00}.url,.meta{color:#555}.plan pre{background:#f4f4f4;padding:8px}")
    return f"<!doctype html><meta charset=utf-8><title>{html.escape(path.name)}</title><style>{style}</style>{head}{body}"


def main():
    parser = argparse.ArgumentParser(description="Render a trajectory log as a static HTML page")
    parser.add_argument("log", type=Path)
    parser.add_argument("-o", "--out", type=Path)
    args = parser.parse_args()
    out = args.out or args.log.with_suffix(".html")
    out.write_text(render(args.log), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
