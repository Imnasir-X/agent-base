"""Perception benchmark: the scoring function without a browser, then the pages and a short run in Chromium."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import perception_bench as bench

SPEC = {
    "targets": {"go": {"words": ["search"], "covered": False}, "under": {"words": ["new", "task"], "covered": True},
                "gone": {"words": ["x"], "covered": False}},
    "decoys": ["ghost", "skip"],
    "states": ["modal"],
    "summary_has": ["Tram", "harbour"],
    "summary_not": ["careers", "sitemap"],
}


def test_score_page_counts_each_measure():
    found = {"go": {"text": "Search flights"}, "under": {"text": "New thing", "blocked": True}, "gone": None}
    row = bench.score_page(SPEC, found, {"ghost": True, "skip": False}, {"modal": True, "toast": False},
                           "tram line, sitemap")
    assert row["recall"] == pytest.approx(2 / 3)
    assert row["name"] == 0.5 and row["misnamed"] == ["under"] and row["missed"] == ["gone"]
    assert row["blocked"] == 1.0 and row["false_blocked"] == 0.0
    assert row["decoys"] == 0.5
    assert row["summary_has"] == 0.5 and row["summary_not"] == 0.5 and row["summary_length"] == 1.0
    assert row["states_exact"]


def test_score_page_without_optional_fields():
    row = bench.score_page(SPEC, {}, {}, {}, "")
    assert row["recall"] == 0 and row["name"] is None and row["false_blocked"] is None
    assert row["blocked"] == 0 and row["decoys"] == 0
    assert row["summary_has"] == row["summary_not"] == row["summary_length"] == 0
    assert not row["states_exact"]


def test_too_long_summary_and_no_summary_spec():
    assert bench.score_page(SPEC, {}, {}, {}, "a" * 4001)["summary_length"] == 0
    plain = {"targets": {}, "states": []}
    row = bench.score_page(plain, {}, {}, {}, "")
    assert row["summary_has"] is None and row["recall"] is None and row["states_exact"]


def test_totals_micro_average_and_state_precision():
    a = bench.score_page(SPEC, {"go": {"text": "search"}}, {}, {"modal": True}, "")
    b = bench.score_page({"targets": {"one": {"words": ["a"]}}, "states": []}, {"one": {"text": "a"}}, {}, {"modal": True}, "")
    total = bench.totals({"a": a, "b": b})
    assert total["recall"] == 0.5
    assert total["states"]["modal"]["precision"] == 0.5 and total["states"]["modal"]["recall"] == 1.0
    assert total["states"]["toast"]["precision"] is None
    assert total["states_exact"] == 0.5


def test_every_page_is_listed():
    spec = bench.load_spec()
    pages = {p.name for p in bench.PAGES.glob("*.html") if not p.name.startswith("_")}
    assert pages == set(spec)
    for name, entry in spec.items():
        assert set(entry["states"]) <= set(bench.STATES), name
    for path in bench.PAGES.glob("*.html"):
        source = path.read_text(encoding="utf-8")
        assert "http://" not in source and "https://" not in source, path.name


# Is each target's centre covered by something that is not the target? Only targets inside the viewport.
COVER_JS = """
() => {
  const out = {};
  const walk = root => {
    for (const node of root.querySelectorAll('*')) {
      if (node.hasAttribute('data-target')) {
        const r = node.getBoundingClientRect();
        const x = r.x + r.width / 2, y = r.y + r.height / 2;
        const view = node.ownerDocument.defaultView;
        if (x >= 0 && y >= 0 && x < view.innerWidth && y < view.innerHeight) {
          const hit = root.elementFromPoint(x, y);
          out[node.getAttribute('data-target')] = !(hit && node.contains(hit));
        }
      }
      if (node.shadowRoot) walk(node.shadowRoot);
      if (node.tagName === 'IFRAME' && node.contentDocument) walk(node.contentDocument);
    }
  };
  walk(document);
  return out;
}
"""


@pytest.mark.browser
def test_marks_and_covered_flags_match_the_pages():
    from playwright.sync_api import sync_playwright

    server = bench.serve()
    try:
        with sync_playwright() as play:
            browser = play.chromium.launch(headless=True)
            page = browser.new_page(viewport=config.VIEWPORT)
            for name, entry in bench.load_spec().items():
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/{name}")
                marked = page.evaluate(bench.LOOKUP_JS)
                assert set(marked["targets"]) == set(entry["targets"]), name
                assert set(marked["decoys"]) == set(entry["decoys"]), name
                covered = page.evaluate(COVER_JS)
                for target, want in entry["targets"].items():
                    assert covered.get(target, False) == want["covered"], (name, target)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.browser
def test_bench_runs_and_finds_native_controls():
    old = config.RUN_DIR
    result = bench.run(["clickable_divs.html", "iframe_login.html", "shadow_dom.html"])
    assert config.RUN_DIR == old
    pages = result["pages"]
    for page_name, targets in (("clickable_divs.html", ["native", "link"]), ("iframe_login.html", ["contact"]),
                               ("shadow_dom.html", ["native"])):
        row = pages[page_name]
        assert not set(targets) & set(row["missed"] + row["misnamed"]), page_name
    for row in [*pages.values(), result["totals"]]:
        for key in bench.RATIOS:
            assert row[key] is None or 0 <= row[key] <= 1
