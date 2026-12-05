"""General properties for the cross-dimension contribution waterfall (P2 outward result).

Assert structure and accounting rules only. Do not encode a particular member, share,
or narrative as the "right story" for any demo or exam case.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import explanation_cells, waterfall
from aib.report import render
from aib.run import run
from aib.workspace import Workspace

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws


class _Ws:
    def __init__(self, overrides=None):
        self.params = {k: {"value": v} for k, v in (overrides or {}).items()}


def _net_and_shares(wf: dict) -> tuple[float, float]:
    net = float(wf.get("net_change") or 0.0)
    share_sum = math.fsum(float(st.get("share_of_net") or 0.0) for st in wf["steps"])
    return net, share_sum


def test_cross_dimension_steps_include_residual_and_shares_sum_to_one():
    """Exclusive allocation of already-selected members + residual; shares of net sum to 1.0."""
    # Two selected members on different dims; intersection overlaps so exclusive must not double-count.
    members = [
        {"dimension": "region", "key": "alpha", "standalone": 90.0},
        {"dimension": "channel", "key": "x", "standalone": 90.0},
    ]
    # Synthetic exclusive values as a pure function would compute after overlap removal.
    steps = waterfall.allocate_exclusive_steps(
        members,
        exclusive_values={"region:alpha": 90.0, "channel:x": 0.0},
        net_change=90.0,
    )
    assert any(st.get("residual") for st in steps)
    residual = next(st for st in steps if st.get("residual"))
    assert residual.get("residual") is True
    share_sum = math.fsum(st["share_of_net"] for st in steps)
    assert share_sum == pytest.approx(1.0)
    assert math.fsum(st["value"] for st in steps) == pytest.approx(90.0)
    # Overlap counted once: the second member's exclusive value is not its standalone 90.
    non_res = [st for st in steps if not st.get("residual")]
    assert math.fsum(st["value"] for st in non_res) == pytest.approx(90.0)
    assert any(st["value"] == pytest.approx(0.0) for st in non_res) or len(non_res) == 1


def test_allocate_always_emits_residual_even_when_zero():
    steps = waterfall.allocate_exclusive_steps(
        [{"dimension": "g", "key": "only", "standalone": 10.0}],
        exclusive_values={"g:only": 10.0},
        net_change=10.0,
    )
    res = [st for st in steps if st.get("residual")]
    assert len(res) == 1
    assert res[0]["value"] == pytest.approx(0.0)
    assert res[0]["share_of_net"] == pytest.approx(0.0)


def test_main_chart_is_single_cross_dimension_waterfall(tmp_path):
    """Outward result: one main cross-dimension waterfall; per-dimension charts are details only."""
    df = pair([
        {"region": "alpha", "channel": "x", "amount_base": 10, "amount_cur": 100},
        {"region": "alpha", "channel": "y", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "x", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "y", "amount_base": 10, "amount_cur": 10},
    ])
    root = write_ws(tmp_path / "xd", df, explored=False)
    s = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "dimensions": ["region", "channel"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    charts = s.get("charts") or {}
    assert "waterfall" in charts
    main = charts["waterfall"]
    assert main.get("kind") == "cross_dimension"
    assert any(st.get("residual") for st in main["steps"])
    net, share_sum = _net_and_shares(main)
    assert net != 0
    assert share_sum == pytest.approx(1.0)
    # Main labels are contribution shares of the net change.
    for st in main["steps"]:
        assert "share_of_net" in st
        assert "value" in st  # absolute amount may be secondary
    # Per-dimension charts, if present, are details — not the main conclusion.
    details = charts.get("waterfall_details") or []
    assert charts.get("waterfall") is main
    if details:
        assert all(d.get("kind") != "cross_dimension" or d is not main for d in details)
        assert "waterfalls" not in charts or charts["waterfalls"] is details


def test_waterfall_places_gate_selected_members_only(tmp_path):
    """Chart explains already-selected members; items that fail the three gates stay in residual."""
    # "bulk" moves with the base mix (expected) — high contribution, excess near 1.
    # "spike" is small in absolute terms relative to bulk but unusual; only spike should pass if tuned
    # via fixture so bulk fails expected_from_base_mix and spike passes — without hard-coding thresholds.
    df = pair([
        {"region": "bulk", "channel": "x", "amount_base": 80, "amount_cur": 88},
        {"region": "bulk", "channel": "y", "amount_base": 10, "amount_cur": 11},
        {"region": "spike", "channel": "x", "amount_base": 5, "amount_cur": 50},
        {"region": "spike", "channel": "y", "amount_base": 5, "amount_cur": 5},
    ])
    root = write_ws(tmp_path / "gates", df, explored=False)
    ws = Workspace(root)
    s = run(ws, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "dimensions": ["region", "channel"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    # Independently judge the region cut: whatever fails must not appear as a non-residual main step.
    region_cut = next(c for c in s["cuts"] if c["dimension"] == "region")
    judged = explanation_cells.judge_cut(region_cut["result"], ws, dimension="region")
    failed_keys = {
        seg["key"] for seg in region_cut["result"]["segments"]
        if not explanation_cells.passes_as_finding(
            explanation_cells.cell_numbers(seg, region_cut["result"]), ws
        )["pass"]
    }
    main = s["charts"]["waterfall"]
    placed = {st.get("label_key") for st in main["steps"]
              if not st.get("residual") and st.get("dimension") == "region"}
    assert failed_keys.isdisjoint(placed)
    if judged["kind"] == "general_change":
        # No region key members → region movers are not promoted just to fill the chart.
        assert not placed


def test_decomposition_sentence_accounts_for_full_net_change(tmp_path):
    df = pair([
        {"region": "alpha", "channel": "x", "amount_base": 10, "amount_cur": 100},
        {"region": "alpha", "channel": "y", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "x", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "y", "amount_base": 10, "amount_cur": 10},
    ])
    root = write_ws(tmp_path / "sent", df, explored=False)
    s = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "dimensions": ["region", "channel"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    narr = s.get("narrative") or {}
    sentence = narr.get("decomposition_sentence")
    assert isinstance(sentence, dict)
    assert sentence.get("en") and sentence.get("zh")
    # Sentence is derived from the same main waterfall (cite, do not re-judge).
    assert sentence.get("from_chart") == "charts.waterfall"
    main = s["charts"]["waterfall"]
    assert math.fsum(st["share_of_net"] for st in main["steps"]) == pytest.approx(1.0)


def test_report_cites_decomposition_sentence_and_main_chart(tmp_path):
    df = pair([
        {"region": "alpha", "channel": "x", "amount_base": 10, "amount_cur": 100},
        {"region": "alpha", "channel": "y", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "x", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "y", "amount_base": 10, "amount_cur": 10},
    ])
    root = write_ws(tmp_path / "cite", df, explored=False)
    s = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "dimensions": ["region", "channel"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    md = render(Workspace(root), s, "en")
    sent = (s.get("narrative") or {}).get("decomposition_sentence") or {}
    assert sent.get("en")
    assert sent["en"] in md
    # Report cites the chart; it must not emit a second competing per-dimension main waterfall block.
    assert md.count("charts/waterfall") <= 1 or "waterfall.en.svg" in md
    # Details may mention per-dimension breakdowns separately, but the cited sentence is the account.
    assert "decomposition_sentence" not in md  # human text, not the field name
