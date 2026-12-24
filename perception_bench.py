"""Perception benchmark: how well perception.observe(page) sees real-world page patterns, with no model.

Pages live in perception_bench/*.html (files starting with "_" are iframe children); targets.json says what a person
wants to click on each. Targets are marked data-target, things a person cannot use data-decoy.
Optional fields (el["blocked"], obs.state, obs.summary) default to "nothing seen".

    python perception_bench.py [--dir FOLDER] [--page NAME] [--save] [--label TEXT]
"""
import argparse
import json
import tempfile
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import config
import perception

PAGES = config.ROOT / "perception_bench"
STATES = ("cookie_banner", "modal", "login", "captcha", "loading", "toast")
SUMMARY_LIMIT = 4000
RATIOS = ("recall", "name", "blocked", "false_blocked", "decoys", "summary_has", "summary_not", "summary_length")

# {targets|decoys: {name: data-agent-id or null}} over the document, open shadow roots and same-origin iframes.
# A name that is not on the page at all has no key.
LOOKUP_JS = """
() => {
  const out = {targets: {}, decoys: {}};
  const idOf = node => {
    const hit = node.closest('[data-agent-id]') || node.querySelector('[data-agent-id]');
    return hit ? hit.getAttribute('data-agent-id') : null;
  };
  const walk = root => {
    for (const node of root.querySelectorAll('*')) {
      if (node.hasAttribute('data-target')) out.targets[node.getAttribute('data-target')] = idOf(node);
      if (node.hasAttribute('data-decoy')) out.decoys[node.getAttribute('data-decoy')] = idOf(node);
      if (node.shadowRoot) walk(node.shadowRoot);
      if (node.tagName === 'IFRAME' && node.contentDocument) walk(node.contentDocument);
    }
  };
  walk(document);
  return out;
}
"""


def load_spec() -> dict:
    data = json.loads((PAGES / "targets.json").read_text(encoding="utf-8"))
    return {name: entry for name, entry in data.items() if not name.startswith("_")}


def _ratios(counts: dict) -> dict:
    return {key: (hit / total if total else None) for key, (hit, total) in counts.items()}


def score_page(spec: dict, found: dict, decoys_found: dict, obs_state: dict, obs_summary: str) -> dict:
    """Pure scoring of one page. Each ratio is None when it does not apply; "counts" holds [hits, total]."""
    counts = {key: [0, 0] for key in RATIOS}

    def add(key, hit):
        counts[key][0] += bool(hit)
        counts[key][1] += 1

    missed, misnamed = [], []
    for name, want in spec["targets"].items():
        el = found.get(name)
        add("recall", el is not None)
        if el is not None:
            text = str(el.get("text", "")).lower()
            named = all(word.lower() in text for word in want["words"])
            add("name", named)
            if not named:
                misnamed.append(name)
        else:
            missed.append(name)
        if want.get("covered"):
            add("blocked", el is not None and el.get("blocked") is True)
        elif el is not None:
            add("false_blocked", el.get("blocked") is True)
    for name in spec.get("decoys", []):
        add("decoys", decoys_found.get(name))
    summary = obs_summary.lower()
    if "summary_has" in spec:
        for word in spec["summary_has"]:
            add("summary_has", word.lower() in summary)
        for word in spec.get("summary_not", []):
            add("summary_not", summary and word.lower() not in summary)  # an empty summary earns nothing
        add("summary_length", 0 < len(obs_summary) <= SUMMARY_LIMIT)
    expected = sorted(spec.get("states", []))
    seen = sorted(kind for kind, on in (obs_state or {}).items() if on)
    return {**_ratios(counts), "counts": counts, "states_expected": expected, "states_seen": seen,
            "states_exact": expected == seen, "missed": missed, "misnamed": misnamed}


def totals(pages: dict) -> dict:
    """Micro-average the page counts, and precision/recall per state kind over pages."""
    counts = {key: [sum(p["counts"][key][i] for p in pages.values()) for i in (0, 1)] for key in RATIOS}
    states = {}
    for kind in STATES:
        pairs = [(kind in p["states_expected"], kind in p["states_seen"]) for p in pages.values()]
        hit = sum(want and got for want, got in pairs)
        wanted, got = sum(w for w, _ in pairs), sum(g for _, g in pairs)
        states[kind] = {"precision": hit / got if got else None, "recall": hit / wanted if wanted else None,
                        "expected": wanted, "seen": got}
    exact = sum(p["states_exact"] for p in pages.values())
    return {**_ratios(counts), "counts": counts, "states": states,
            "states_exact": exact / len(pages) if pages else None, "pages": len(pages)}


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve() -> ThreadingHTTPServer:
    """Serve the pages on a random local port (iframes must be same-origin)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(PAGES)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def run_page(page, url: str, spec: dict) -> dict:
    """Observe one page with the current perception and score it."""
    page.goto(url)
    obs = perception.observe(page)
    by_id = {str(el["id"]): el for el in obs.elements}
    if len(by_id) != len(obs.elements):
        raise ValueError(f"duplicate element ids in one snapshot: {url}")
    marked = page.evaluate(LOOKUP_JS)
    absent = (set(spec["targets"]) - set(marked["targets"])) | (set(spec.get("decoys", [])) - set(marked["decoys"]))
    if absent:
        raise ValueError(f"marked in targets.json but not on {url}: {sorted(absent)}")
    found = {name: by_id.get(str(eid)) for name, eid in marked["targets"].items()}
    decoys = {name: str(eid) in by_id for name, eid in marked["decoys"].items()}
    return score_page(spec, found, decoys, getattr(obs, "state", {}) or {}, getattr(obs, "summary", "") or "")


def run(names: list[str] | None = None) -> dict:
    """Run the bench on the named pages (all by default): {"totals": ..., "pages": ...}."""
    from playwright.sync_api import sync_playwright

    spec = load_spec()
    server, old_run_dir = serve(), config.RUN_DIR
    base = f"http://127.0.0.1:{server.server_address[1]}"
    pages = {}
    try:
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as play:
            config.RUN_DIR = Path(tmp)
            browser = play.chromium.launch(headless=True)
            for name in names or sorted(spec):
                page = browser.new_page(viewport=config.VIEWPORT)
                pages[name] = run_page(page, f"{base}/{name}", spec[name])
                page.close()
            browser.close()
    finally:
        config.RUN_DIR = old_run_dir
        server.shutdown()
        server.server_close()
    return {"totals": totals(pages), "pages": pages}


def report(result: dict) -> str:
    def cell(value):
        return "-" if value is None else f"{value:.2f}"

    keys = RATIOS[:-1]
    head = f"{'page':24}" + "".join(f"{k:>14}" for k in keys) + f"{'states':>8}"
    lines = [head]
    for name, row in result["pages"].items():
        lines.append(f"{name.removesuffix('.html'):24}" + "".join(f"{cell(row[k]):>14}" for k in keys)
                     + f"{'ok' if row['states_exact'] else 'wrong':>8}")
    total = result["totals"]
    lines += ["", f"TOTAL over {total['pages']} pages (decoys and false_blocked: lower is better)"]
    lines += [f"  {k:16}{cell(total[k]):>6}  ({total['counts'][k][0]}/{total['counts'][k][1]})" for k in RATIOS]
    lines.append(f"  {'states_exact':16}{cell(total['states_exact']):>6}")
    for kind, row in total["states"].items():
        lines.append(f"  state {kind:14} precision {cell(row['precision'])}  recall {cell(row['recall'])}")
    return "\n".join(lines)


def main(argv=None) -> None:
    global PAGES
    parser = argparse.ArgumentParser(description="Score perception.observe on the benchmark pages.")
    parser.add_argument("--dir", default=str(PAGES), help="folder with the pages and targets.json")
    parser.add_argument("--page", help="one page name, with or without .html")
    parser.add_argument("--save", action="store_true", help="write results/perception_<time>.json")
    parser.add_argument("--label", default="current")
    args = parser.parse_args(argv)
    PAGES = Path(args.dir).resolve()
    names = None
    if args.page:
        names = [args.page if args.page.endswith(".html") else f"{args.page}.html"]
        if names[0] not in load_spec():
            parser.error(f"unknown page: {args.page}")
    result = run(names)
    print(report(result))
    if args.save:
        config.RESULTS_DIR.mkdir(exist_ok=True)
        path = config.RESULTS_DIR / f"perception_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
        path.write_text(json.dumps({"label": args.label, **result}, indent=1) + "\n", encoding="utf-8")
        print(f"saved {path}")


if __name__ == "__main__":
    main()
