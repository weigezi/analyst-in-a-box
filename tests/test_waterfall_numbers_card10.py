"""Neutral number tests for the cross-dimension waterfall (calculation and display only).

Fictional data only. These call the waterfall functions directly: no run, no
narrative fields, no judgment of what led. Each one replaces a test that read a
narrative field with no writer (see 卡10_无写入方字段_清单.md).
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


def _ws(tmp_path, name, cells):
    return Workspace(write_ws(tmp_path / name, pair(cells), explored=False))


def _standalone(ws, dim, key):
    return float(ws.total("amount", CUR, {dim: key}) - ws.total("amount", BASE, {dim: key}))


def _member(ws, dim, key):
    return {"dimension": dim, "key": key, "standalone": _standalone(ws, dim, key)}


def _wf(ws, members):
    return waterfall.cross_dimension_waterfall(ws, "amount", BASE, CUR, {}, members)


def _overlap_cells():
    return [
        {"region": "alpha", "channel": "x", "amount_base": 10, "amount_cur": 100},
        {"region": "alpha", "channel": "y", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "x", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "y", "amount_base": 10, "amount_cur": 10},
    ]


def _near_even_cells():
    return [
        {"region": "east", "channel": "web", "amount_base": 50, "amount_cur": 55},
        {"region": "east", "channel": "store", "amount_base": 50, "amount_cur": 55},
        {"region": "west", "channel": "web", "amount_base": 50, "amount_cur": 54},
        {"region": "west", "channel": "store", "amount_base": 50, "amount_cur": 56},
    ]


def _opposite_sign_cells():
    return [
        {"region": "alpha", "channel": "x", "amount_base": 50, "amount_cur": 150},
        {"region": "alpha", "channel": "y", "amount_base": 50, "amount_cur": 50},
        {"region": "beta", "channel": "x", "amount_base": 50, "amount_cur": 30},
        {"region": "beta", "channel": "y", "amount_base": 50, "amount_cur": 40},
    ]


def test_overlapping_members_are_counted_once_and_the_steps_close_on_the_net_change(tmp_path):
    ws = _ws(tmp_path, "overlap", _overlap_cells())
    wf = _wf(ws, [_member(ws, "region", "alpha"), _member(ws, "channel", "x")])
    assert wf["net_change"] == pytest.approx(90.0)
    steps = wf["steps"]
    assert [st.get("label_key") for st in steps] == ["alpha", "x", None]
    assert [st["value"] for st in steps] == [pytest.approx(90.0), pytest.approx(0.0), pytest.approx(0.0)]
    assert steps[1]["standalone"] == pytest.approx(90.0)  # alone it moved 90; after alpha it adds nothing
    assert math.fsum(st["value"] for st in steps) == pytest.approx(wf["net_change"])
    assert math.fsum(st["share_of_net"] for st in steps) == pytest.approx(1.0)
    assert wf["parts_closed"] is True


def test_sentence_payload_prints_the_chart_numbers_and_the_net_change(tmp_path):
    ws = _ws(tmp_path, "sentence", _overlap_cells())
    wf = _wf(ws, [_member(ws, "region", "alpha"), _member(ws, "channel", "x")])
    sent = waterfall.decomposition_sentence_payload(wf)
    assert sent["net_change"] == pytest.approx(90.0)
    assert sent["from_chart"] == "charts.waterfall"
    for text in (sent["en"], sent["zh"]):
        assert "region=alpha +100%" in text
        assert "channel=x +0%" in text
        assert "nan" not in text.lower()
    assert "residual 0%" in sent["en"]
    assert "余差 0%" in sent["zh"]


def test_an_empty_member_list_gives_one_residual_step_equal_to_the_net_change(tmp_path):
    ws = _ws(tmp_path, "empty", _overlap_cells())
    wf = _wf(ws, [])
    assert len(wf["steps"]) == 1
    only = wf["steps"][0]
    assert only["residual"] is True
    assert only["dimension"] is None and only["label_key"] is None
    assert only["value"] == pytest.approx(90.0)
    assert only["share_of_net"] == pytest.approx(1.0)
    assert wf["key_members"] == []


def test_standalone_moves_of_a_near_even_change_are_the_hand_computed_differences(tmp_path):
    ws = _ws(tmp_path, "even", _near_even_cells())
    assert float(ws.total("amount", CUR) - ws.total("amount", BASE)) == pytest.approx(20.0)
    assert _standalone(ws, "region", "east") == pytest.approx(10.0)
    assert _standalone(ws, "region", "west") == pytest.approx(10.0)
    assert _standalone(ws, "channel", "web") == pytest.approx(9.0)
    assert _standalone(ws, "channel", "store") == pytest.approx(11.0)


def test_two_dimension_members_of_a_near_even_change_split_exclusively_and_leave_the_rest_as_residual(tmp_path):
    ws = _ws(tmp_path, "even_split", _near_even_cells())
    wf = _wf(ws, [_member(ws, "region", "east"), _member(ws, "channel", "web")])
    by_key = {st["label_key"]: st for st in wf["steps"]}
    assert by_key["east"]["value"] == pytest.approx(10.0)   # east/web +5 and east/store +5
    assert by_key["web"]["value"] == pytest.approx(4.0)     # only west/web is left in web
    assert by_key[None]["value"] == pytest.approx(6.0)      # west/store
    assert by_key["east"]["share_of_net"] == pytest.approx(0.5)
    assert by_key["web"]["share_of_net"] == pytest.approx(0.2)
    assert by_key[None]["share_of_net"] == pytest.approx(0.3)
    assert wf["shares_sum_to_one"] is True


def test_a_member_moving_against_the_total_has_a_negative_value_and_share_and_shares_still_sum_to_one(tmp_path):
    ws = _ws(tmp_path, "against", _opposite_sign_cells())
    wf = _wf(ws, [_member(ws, "region", "alpha"), _member(ws, "region", "beta")])
    by_key = {st["label_key"]: st for st in wf["steps"]}
    assert wf["net_change"] == pytest.approx(70.0)
    assert by_key["alpha"]["value"] == pytest.approx(100.0)
    assert by_key["beta"]["value"] == pytest.approx(-30.0)
    assert by_key["alpha"]["share_of_net"] == pytest.approx(100 / 70)
    assert by_key["beta"]["share_of_net"] == pytest.approx(-30 / 70)
    assert by_key["beta"]["share_of_net"] < 0 < by_key["alpha"]["share_of_net"]
    assert math.fsum(st["share_of_net"] for st in wf["steps"]) == pytest.approx(1.0)
    sent = waterfall.decomposition_sentence_payload(wf)
    assert "\u221243%" in sent["en"] and "+143%" in sent["en"]


def _negative_net_cells():
    return [
        {"region": "alpha", "channel": "x", "amount_base": 100, "amount_cur": 20},
        {"region": "alpha", "channel": "y", "amount_base": 50, "amount_cur": 45},
        {"region": "beta", "channel": "x", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "y", "amount_base": 10, "amount_cur": 15},
    ]


def _small_residual_cells():
    # Channel x moves by +99.5; the only rest-of-total movement is +0.5 in channel y.
    return [
        {"region": "alpha", "channel": "x", "amount_base": 100, "amount_cur": 199.5},
        {"region": "alpha", "channel": "y", "amount_base": 50, "amount_cur": 50.5},
        {"region": "beta", "channel": "x", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "y", "amount_base": 10, "amount_cur": 10},
    ]


def test_a_falling_total_gives_positive_shares_to_the_fall_and_negative_to_the_rise(tmp_path):
    ws = _ws(tmp_path, "falling", _negative_net_cells())
    wf = _wf(ws, [_member(ws, "region", "alpha"), _member(ws, "region", "beta")])
    by_key = {st["label_key"]: st for st in wf["steps"]}
    assert wf["net_change"] == pytest.approx(-80.0)
    assert by_key["alpha"]["value"] == pytest.approx(-85.0)
    assert by_key["beta"]["value"] == pytest.approx(5.0)
    # share_of_net = value / net_change, signed: the part that falls with the total is positive.
    assert by_key["alpha"]["share_of_net"] == pytest.approx(85 / 80)
    assert by_key["beta"]["share_of_net"] == pytest.approx(-5 / 80)
    assert by_key[None]["share_of_net"] == pytest.approx(0.0)
    assert math.fsum(st["share_of_net"] for st in wf["steps"]) == pytest.approx(1.0)
    assert waterfall.moves_against_total(by_key["beta"]) is True
    assert waterfall.moves_against_total(by_key["alpha"]) is False


def test_a_small_residual_is_kept_as_its_own_share_not_rounded_to_zero(tmp_path):
    ws = _ws(tmp_path, "small_rest", _small_residual_cells())
    wf = _wf(ws, [_member(ws, "channel", "x")])
    by_key = {st["label_key"]: st for st in wf["steps"]}
    assert wf["net_change"] == pytest.approx(100.0)
    assert by_key["x"]["value"] == pytest.approx(99.5)
    assert by_key[None]["residual"] is True
    assert by_key[None]["value"] == pytest.approx(0.5)
    assert by_key[None]["share_of_net"] == pytest.approx(0.005)
    assert by_key["x"]["share_of_net"] == pytest.approx(0.995)
    assert math.fsum(st["share_of_net"] for st in wf["steps"]) == pytest.approx(1.0)
