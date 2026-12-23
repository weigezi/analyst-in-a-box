"""Round 2: shares that cannot be computed say so, integral numbers are accepted for keep, and more edge cases.

Pure fictional data. Nothing here changes what round 1 pinned (tests/test_blocks_no_hidden_other.py).
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import params, waterfall
from aib.workspace import Workspace

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws


def _additive(values, *, net=None, base=1000.0):
    net = float(sum(values)) if net is None else net
    return {
        "operator": "additive", "total_base": base, "total_cur": base + net, "total_delta": net,
        "segments": [{"key": f"k{i:02d}", "delta": v} for i, v in enumerate(values)],
    }


def _plain(steps):
    return [s for s in steps if not s.get("residual")]


# ---------- net change 0: a share of it cannot be computed; it is None with a reason, never 0.0 ----------

NET_ZERO = [50.0, 30.0, -40.0, -40.0]


def test_net_zero_merged_items_have_no_share_of_net_and_say_why():
    wf = waterfall.contribution_steps(_additive(NET_ZERO), dimension="d", keep=2)
    assert wf["net_change"] == 0
    merged = wf["steps"][-1].get("merged")
    assert isinstance(merged, list) and len(merged) == 2
    assert sorted(m["value"] for m in merged) == [-40.0, 30.0]
    for m in merged:
        assert m["share_of_net"] is None
        assert "net change is 0" in (m.get("share_of_net_note") or "")


def test_net_zero_merged_items_still_give_their_share_of_movement():
    wf = waterfall.contribution_steps(_additive(NET_ZERO), dimension="d", keep=2)
    merged = {m["key"]: m for m in wf["steps"][-1].get("merged", [])}
    assert len(merged) == 2
    # steps are 50, -40 and the merged -10: the movement they add up to is 100
    assert merged["k03"]["share_of_movement"] == pytest.approx(0.4)
    assert merged["k01"]["share_of_movement"] == pytest.approx(0.3)


def test_net_zero_steps_and_the_graph_carry_the_same_reason():
    wf = waterfall.contribution_steps(_additive(NET_ZERO), dimension="d", keep=2)
    assert "net change is 0" in (wf.get("share_of_net_note") or "")
    for s in wf["steps"]:
        assert "net change is 0" in (s.get("share_of_net_note") or "")
    assert wf["parts_closed"] is True


def test_net_zero_in_a_rate_cut_is_the_same():
    result = {"operator": "divisive", "rate_base": 0.2, "rate_cur": 0.2,
              "segments": [{"key": f"k{i}", "total": v} for i, v in enumerate([0.05, 0.03, -0.04, -0.04])]}
    wf = waterfall.contribution_steps(result, dimension="d", keep=2)
    merged = wf["steps"][-1].get("merged", [])
    assert len(merged) == 2
    assert all(m["share_of_net"] is None and m.get("share_of_net_note") for m in merged)


def test_a_normal_net_has_no_note_and_shares_of_movement_on_merged_items():
    values = [60.0, 50.0, 40.0, 30.0, 20.0]
    wf = waterfall.contribution_steps(_additive(values), dimension="d", keep=2)
    assert wf.get("share_of_net_note") is None
    steps_movement = 60 + 50 + 90   # kept 60, 50, merged 40 + 30 + 20
    for m in wf["steps"][-1].get("merged", []):
        assert "share_of_net_note" not in m
        assert m["share_of_net"] == pytest.approx(m["value"] / 200.0)
        assert m["share_of_movement"] == pytest.approx(abs(m["value"]) / steps_movement)
    assert len(wf["steps"][-1]["merged"]) == 3


# ---------- a tiny net change makes every share huge: not hidden, flagged, no value changed ----------

TINY = [60.0, -30.0, -29.9999999]


def _tiny():
    return {"operator": "additive", "total_base": 1000.0, "total_cur": 1000.0 + 1e-7, "total_delta": 1e-7,
            "segments": [{"key": f"k{i}", "delta": v} for i, v in enumerate(TINY)]}


def test_tiny_net_is_flagged_and_the_huge_shares_are_still_given():
    wf = waterfall.contribution_steps(_tiny(), dimension="d", keep=1)
    net = wf["net_change"]
    assert 0 < net < 1e-6
    assert "tiny" in (wf.get("share_of_net_note") or "")
    first = wf["steps"][0]
    assert first["share_of_net"] == pytest.approx(60.0 / net)
    assert first["share_of_net"] > 1e8
    assert "tiny" in (first.get("share_of_net_note") or "")
    merged = wf["steps"][-1].get("merged", [])
    assert len(merged) == 2
    for m in merged:
        assert m["share_of_net"] == pytest.approx(m["value"] / net)
        assert "tiny" in (m.get("share_of_net_note") or "")


def test_the_rule_for_tiny_is_a_named_constant_and_the_movement_is_given():
    assert getattr(waterfall, "NET_TINY_VS_MOVEMENT", None) == 1e-6
    wf = waterfall.contribution_steps(_tiny(), dimension="d", keep=1)
    assert wf.get("movement") == pytest.approx(60.0 + 30.0 + 29.9999999)


def test_a_net_just_above_the_rule_is_not_flagged():
    # movement 100, net 1e-3: |net| / movement = 1e-5, above the 1e-6 rule
    result = {
        "operator": "additive", "total_base": 1000.0, "total_cur": 1000.001, "total_delta": 0.001,
        "segments": [{"key": "a", "delta": 50.0}, {"key": "b", "delta": -49.999}]}
    wf = waterfall.contribution_steps(result, dimension="d", keep=1)
    assert wf.get("share_of_net_note") is None
    assert all("share_of_net_note" not in s for s in wf["steps"])


# ---------- a value that is missing stays missing ----------

def test_missing_value_in_the_merged_list_stays_none():
    result = _additive([40.0, 30.0, 20.0])
    result["segments"].append({"key": "gap", "delta": None})
    wf = waterfall.contribution_steps(result, dimension="d", keep=2)
    merged = {m["key"]: m for m in wf["steps"][-1].get("merged", [])}
    assert set(merged) == {"k02", "gap"}
    assert merged["gap"]["value"] is None
    assert merged["gap"]["share_of_net"] is None
    assert merged["gap"]["share_of_movement"] is None
    assert "missing" in (merged["gap"].get("share_of_net_note") or "")
    assert merged["k02"]["value"] == 20.0
    assert wf["steps"][-1]["value"] == pytest.approx(20.0)


# ---------- keep: whole numbers of any integer type are accepted ----------

@pytest.mark.parametrize("given", [3, np.int64(3), np.int32(3), 3.0, np.float64(3.0)])
def test_keep_accepts_integral_numbers(given):
    wf = waterfall.contribution_steps(_additive([9.0, 8.0, 7.0, 6.0, 5.0]), dimension="d", keep=given)
    assert len(_plain(wf["steps"])) == 3
    assert wf["keep"] == 3 and type(wf["keep"]) is int
    assert wf["steps"][-1]["others"] == 2


def test_dimensions_entry_accepts_a_numpy_integer(tmp_path):
    df = pair([{"city": f"c{i}", "amount_base": 100.0, "amount_cur": 100.0 + i + 1} for i in range(6)])
    ws = Workspace(write_ws(tmp_path, df, explored=False))
    out = waterfall.waterfalls_for_dimensions(ws, "amount", BASE, CUR, {}, ["city"], keep=np.int64(2))
    assert len(_plain(out[0]["steps"])) == 2 and out[0]["keep"] == 2


@pytest.mark.parametrize("bad", [True, False, np.bool_(True), "3", 2.5, float("nan"), float("inf"), -float("inf"),
                                 0, 0.0, -3.0, np.int64(0), np.int64(-1), np.float64(0.5), [3], b"3"])
def test_keep_still_rejects_everything_else(bad):
    with pytest.raises(params.BadParam) as e:
        params.positive_int_or_none("keep", bad)
    msg = str(e.value)
    assert msg.startswith("参数 keep 收到 ") and msg.endswith("，需要正整数")
    with pytest.raises(ValueError):
        waterfall.contribution_steps(_additive([1.0, 2.0]), dimension="d", keep=bad)


def test_none_and_a_plain_positive_int_are_unchanged():
    assert params.positive_int_or_none("keep", None) is None
    assert params.positive_int_or_none("keep", 7) == 7


# ---------- no hidden cap: 60 members, no keep, all 60 stay ----------

def test_sixty_members_without_keep_are_all_kept():
    values = [float(i + 1) for i in range(60)]
    wf = waterfall.contribution_steps(_additive(values), dimension="d")
    assert len(_plain(wf["steps"])) == 60
    assert wf["n_members"] == 60 and wf["keep"] is None
    assert [s for s in wf["steps"] if s.get("residual")] == []   # no other/residual step (22:06 ruling)


def test_sixty_stores_in_a_workspace_without_keep_are_all_kept(tmp_path):
    df = pair([{"city": f"c{i:02d}", "amount_base": 100.0, "amount_cur": 100.0 + i + 1} for i in range(60)])
    ws = Workspace(write_ws(tmp_path, df, explored=False))
    out = waterfall.waterfalls_for_dimensions(ws, "amount", BASE, CUR, {}, ["city"])
    assert len(_plain(out[0]["steps"])) == 60
    assert [s for s in out[0]["steps"] if s.get("residual")] == []   # no other/residual step (22:06 ruling)


# ---------- keep at or above the member count: nothing is merged and nothing is double counted ----------

@pytest.mark.parametrize("keep", [5, 6, 100])
def test_keep_at_or_above_the_count_has_no_other_step_and_nothing_double_counted(keep):
    values = [9.0, 8.0, 7.0, 6.0, 5.0]
    wf = waterfall.contribution_steps(_additive(values), dimension="d", keep=keep)
    plain = _plain(wf["steps"])
    assert sorted(s["label_key"] for s in plain) == [f"k{i:02d}" for i in range(5)]
    assert [s for s in wf["steps"] if s.get("residual")] == []   # 22:06 ruling: no other/residual step at all
    assert len(wf["steps"]) == 5
    assert math.fsum(s["value"] for s in wf["steps"]) == pytest.approx(sum(values))
