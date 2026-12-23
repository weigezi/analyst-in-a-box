"""Five engine problems the reviewer found in 0.2's first reports, each pinned down with the demo shop's numbers."""

import re
import shutil
import sys
from pathlib import Path

import pytest

from aib import waterfall
from aib.run import run

ROOT = Path(__file__).absolute().parent.parent
DEMO = ROOT / "demo" / "store"
sys.path.insert(0, str(DEMO))
import answer_key  # noqa: E402


@pytest.fixture(scope="module")
def rev(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("rev")
    ws = tmp / "ws"
    shutil.copytree(DEMO / "workspace", ws, ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))
    c = answer_key.CASES["revenue_last_week"]
    return run(ws, {**c["run"], "id": "rev"}, out_dir=tmp / "out"), tmp / "out"


def conclusion(out, lang):
    return (out / f"report.{lang}.md").read_text(encoding="utf-8").split("\n## ")[1]


def test_market_expectation_uses_the_usual_gap(rev):
    s, out = rev
    q = s["qualify"]
    # the shop runs about 4.5 points below its market every week; the plain split credits that gap to "own" each time
    assert -0.06 < q["usual_gap"] < -0.03
    assert q["expected_growth"] == pytest.approx(q["market_growth"] + q["usual_gap"])
    assert abs(q["own_part_usual"]) < abs(q["own_part"])
    assert q["own_part"] == pytest.approx(-104662, abs=1)          # 0.1's plain number, still recorded
    assert s["narrative"]["market"]["is_estimate"]
    unusual = (out / "report.zh.md").read_text(encoding="utf-8").split("\n## ")[2]
    assert "估计" in unusual and "−104,662" in unusual


def test_holiday_weeks_are_left_out_of_the_history_and_named(rev):
    s, out = rev
    lo = s["qualify"]["history_basis"]["left_out_for_holidays"]
    assert any(x["window"][0] == "2026-09-21" for x in lo)          # the Mid-Autumn week (year on year -24.8%)
    assert all(h["window"][0] not in {x["window"][0] for x in lo} for h in s["qualify"]["history"])
    assert "没算进比较的历史" in (out / "report.zh.md").read_text(encoding="utf-8")


def test_no_share_above_100_or_against_the_sign(rev):
    """Absolute-movement shares and ordinary growth rates stay ≤100%.

    Signed shares of *net change* on the main cross-dimension waterfall (and its
    accounting sentence) may exceed 100% when offsets exist; that is intentional
    and those lines are excluded from the ≤100% scan below.
    """
    s, out = rev
    wf = (s.get("charts") or {}).get("waterfall") or {}
    # The accounting sentence is built from the chart steps; its share-of-net labels may exceed 100%.
    cite = waterfall.decomposition_sentence_payload(wf) if wf.get("steps") else {}
    for lang in ("zh", "en"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        # Drop the accounting sentence so share-of-net labels are not treated as movement shares.
        text = cite.get(lang) or ""
        if text:
            md = md.replace(text, "")
        for v in re.findall(r"(\d+(?:\.\d+)?)%", md):
            assert float(v) <= 100.0, (lang, v)
    # Main chart shares of net (including residual) still sum to 1.0 when there is a net change.
    wf = (s.get("charts") or {}).get("waterfall") or {}
    if wf.get("net_change"):
        assert abs(sum(st.get("share_of_net") or 0 for st in wf.get("steps") or []) - 1.0) < 1e-6


def test_usual_range_and_threshold_lines_are_separate(rev):
    s, _ = rev
    q, r = s["qualify"], s["charts"]["range"]
    lo, hi = q["usual_range"]
    assert lo < q["history_median"] < hi
    assert q["unusual_below"] < lo and q["unusual_above"] > hi
    assert set(r) >= {"usual_range", "unusual_below", "unusual_above", "history", "current_change"}
