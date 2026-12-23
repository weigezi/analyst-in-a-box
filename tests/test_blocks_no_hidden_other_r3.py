"""Supervisor ruling 22:06: nothing merged means no other/residual step at all.

- keep at or above the number of members, or no keep: every member is a step, no residual step;
- keep one below the number of members: the other step is there, with exactly one merged item;
- a consumer of the steps (site/build.py chart_specs) that used to draw an empty "other 0" row now has none, and does
  not need the step to exist.

Pure fictional data.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import waterfall
from aib.workspace import Workspace

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws
ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"

VALUES = [9.0, 8.0, 7.0, 6.0, -5.0]          # net 25, five members


def _result(values=VALUES):
    net = float(sum(values))
    return {"operator": "additive", "total_base": 1000.0, "total_cur": 1000.0 + net, "total_delta": net,
            "segments": [{"key": f"k{i}", "delta": v} for i, v in enumerate(values)]}


def _residual(steps):
    return [s for s in steps if s.get("residual")]


# ---------- keep = members, keep > members, no keep: no other step ----------

@pytest.mark.parametrize("keep", [None, 5, 6, 1000])
def test_nothing_merged_means_no_other_step(keep):
    wf = waterfall.contribution_steps(_result(), dimension="d", keep=keep)
    assert _residual(wf["steps"]) == []
    assert [s["label_key"] for s in wf["steps"]] == ["k0", "k1", "k2", "k3", "k4"]
    assert math.fsum(s["value"] for s in wf["steps"]) == pytest.approx(25.0)
    assert wf["parts_closed"] is True and wf["shares_sum_to_one"] is True
    assert wf["n_members"] == 5


def test_keep_equal_to_the_members_in_a_rate_cut_has_no_other_step():
    result = {"operator": "divisive", "rate_base": 0.2, "rate_cur": 0.25,
              "segments": [{"key": f"k{i}", "total": v / 1000.0} for i, v in enumerate(VALUES)]}
    wf = waterfall.contribution_steps(result, dimension="d", keep=5)
    assert _residual(wf["steps"]) == [] and len(wf["steps"]) == 5
    assert wf["parts_closed"] is True


def test_keep_equal_to_the_members_through_a_workspace_has_no_other_step(tmp_path):
    df = pair([{"city": f"c{i}", "amount_base": 100.0, "amount_cur": 100.0 + d} for i, d in enumerate(VALUES)])
    ws = Workspace(write_ws(tmp_path, df, explored=False))
    out = waterfall.waterfalls_for_dimensions(ws, "amount", BASE, CUR, {}, ["city"], keep=5)
    assert _residual(out[0]["steps"]) == [] and len(out[0]["steps"]) == 5


def test_no_segments_at_all_gives_no_steps_and_no_error():
    wf = waterfall.contribution_steps(_result([]), dimension="d", keep=3)
    assert wf["steps"] == [] and wf["n_members"] == 0


# ---------- keep = members - 1: the other step is there with exactly one merged item ----------

def test_keep_one_below_the_members_has_an_other_step_with_exactly_one_merged_item():
    wf = waterfall.contribution_steps(_result(), dimension="d", keep=4)
    res = _residual(wf["steps"])
    assert len(res) == 1 and wf["steps"][-1] is res[0]
    assert len(wf["steps"]) == 5
    assert res[0]["others"] == 1 and res[0]["keys"] == ["k4"]
    assert res[0]["value"] == pytest.approx(-5.0)
    merged = res[0].get("merged")
    assert isinstance(merged, list) and len(merged) == 1
    item = merged[0]
    assert item["key"] == "k4" and item["value"] == pytest.approx(-5.0)
    assert item["share_of_net"] == pytest.approx(-5.0 / 25.0)
    assert item["share_of_movement"] == pytest.approx(5.0 / 35.0)
    assert res[0]["share_of_net"] == pytest.approx(item["share_of_net"])
    assert wf["parts_closed"] is True and wf["shares_sum_to_one"] is True


def test_one_merged_item_in_a_workspace_carries_its_own_number(tmp_path):
    df = pair([{"city": f"c{i}", "amount_base": 100.0, "amount_cur": 100.0 + d} for i, d in enumerate(VALUES)])
    ws = Workspace(write_ws(tmp_path, df, explored=False))
    out = waterfall.waterfalls_for_dimensions(ws, "amount", BASE, CUR, {}, ["city"], keep=4)
    res = _residual(out[0]["steps"])
    assert len(res) == 1 and res[0]["others"] == 1
    assert [m["key"] for m in res[0]["merged"]] == ["c4"]
    assert res[0]["merged"][0]["value"] == pytest.approx(-5.0)


# ---------- consumers of the steps: the report page data feed ----------

def _chart_rows(wf):
    sys.path.insert(0, str(SITE / "vendor"))
    sys.path.insert(0, str(SITE))
    import build  # noqa: E402

    lab = build.Labels({"labels": {"values": {}, "dimensions": {}, "metrics": {}}})
    s = {"charts": {"waterfall": wf, "daily": {"current": [], "base": []},
                    "range": {"history": [], "current_change": 0.0, "usual_range": [0, 0],
                              "unusual_below": 0, "unusual_above": 0}},
         "metric": "revenue", "qualify": {}, "current": ["2026-01-01", "2026-01-07"]}
    return build.chart_specs("c1", s, lab, "", 0, None)["c1.waterfall"]["rows"]


def test_report_page_rows_have_no_other_row_when_nothing_was_merged():
    rows = _chart_rows(waterfall.contribution_steps(_result(), dimension="d", keep=5))
    assert [r.get("kind") for r in rows if r.get("kind")] == ["total"]
    assert len(rows) == 6


def test_report_page_rows_draw_no_empty_other_row_without_keep():
    rows = _chart_rows(waterfall.contribution_steps(_result(), dimension="d"))
    assert not [r for r in rows if r.get("kind") == "others"]


def test_report_page_rows_still_draw_the_other_row_when_one_item_was_merged():
    rows = _chart_rows(waterfall.contribution_steps(_result(), dimension="d", keep=4))
    others = [r for r in rows if r.get("kind") == "others"]
    assert len(others) == 1 and others[0]["n"] == 1 and others[0]["value"] == pytest.approx(-5.0)
