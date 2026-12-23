"""waterfall.py is an arithmetic tool: it allocates what the caller passes in.

Pure fictional data. Pairs of tests: (a) the old judging / blocking pieces are gone and the
caller's member list is kept as given; (b) the arithmetic still closes: steps plus residual
add up to the net change and shares of net sum to 1.0.
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import waterfall
from aib.workspace import Workspace

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws

WATERFALL_SRC = Path(waterfall.__file__)

REMOVED = [
    "collect_key_members",
    "analysis_cut_waterfall",
    "sentence_no_cut",
    "sentence_non_additive_ratio",
    "sentence_main_chart_blocked",
    "decomposition_sentence_payload",
    "refuse_bad_claims",
]


def _stores_ws(tmp_path, base_cur):
    """One dimension 'store'; base_cur maps store -> (base, cur)."""
    df = pair([
        {"store": name, "amount_base": b, "amount_cur": c}
        for name, (b, c) in base_cur.items()
    ])
    return Workspace(write_ws(tmp_path, df, explored=False))


def _members(ws, keys):
    out = []
    for key in keys:
        stand = float(ws.total("amount", CUR, {"store": key}) - ws.total("amount", BASE, {"store": key}))
        out.append({"dimension": "store", "key": key, "standalone": stand})
    return out


def _non_residual(steps):
    return [st for st in steps if not st.get("residual")]


# ---------- the judging / blocking pieces are gone ----------

@pytest.mark.parametrize("name", REMOVED)
def test_judging_function_is_removed(name):
    assert not hasattr(waterfall, name)


def test_source_has_no_gate_dependency():
    src = WATERFALL_SRC.read_text(encoding="utf-8")
    assert "explanation_cells" not in src
    assert "judge_cut" not in src


def test_source_has_no_hard_written_sentences():
    src = WATERFALL_SRC.read_text(encoding="utf-8")
    assert not re.search(r"[\u4e00-\u9fff]", src), "waterfall.py must not carry written-out Chinese sentences"
    for fragment in ("cannot be added across segments", "offsets", "do not use"):
        assert fragment not in src


def test_result_carries_no_sentence_or_block_marker():
    steps = waterfall.allocate_exclusive_steps(
        [{"dimension": "g", "key": "a", "standalone": 5.0}],
        exclusive_values={"g:a": 5.0},
        net_change=5.0,
    )
    for st in steps:
        assert not any("sentence" in k or "blocked" in k for k in st)


# ---------- the caller's member list is kept as given ----------

def test_allocate_keeps_every_member_without_truncating_to_four():
    members = [{"dimension": "store", "key": f"s{i}", "standalone": -10.0 - i} for i in range(6)]
    values = {f"store:s{i}": -10.0 - i for i in range(6)}
    net = math.fsum(values.values())
    steps = waterfall.allocate_exclusive_steps(members, exclusive_values=values, net_change=net)
    assert [st["label_key"] for st in _non_residual(steps)] == [f"s{i}" for i in range(6)]
    assert len(steps) == 7
    assert steps[-1]["residual"] is True and steps[-1]["value"] == pytest.approx(0.0)


def test_allocate_keeps_member_that_moves_against_the_total():
    members = [
        {"dimension": "g", "key": "big", "standalone": 100.0},
        {"dimension": "g", "key": "small", "standalone": -40.0},
    ]
    steps = waterfall.allocate_exclusive_steps(
        members, exclusive_values={"g:big": 100.0, "g:small": -40.0}, net_change=60.0)
    assert [st["label_key"] for st in _non_residual(steps)] == ["big", "small"]
    small = steps[1]
    assert small["value"] == pytest.approx(-40.0)
    assert small["share_of_net"] == pytest.approx(-40.0 / 60.0)
    assert waterfall.moves_against_total(small) is True
    assert waterfall.moves_against_total(steps[0]) is False


def test_cross_dimension_waterfall_keeps_six_falling_stores(tmp_path):
    cells = {f"st{i}": (100.0, 100.0 - 5.0 * (i + 1)) for i in range(6)}
    cells["other"] = (100.0, 100.0)
    ws = _stores_ws(tmp_path / "six", cells)
    keys = [f"st{i}" for i in range(6)]
    net = float(ws.total("amount", CUR) - ws.total("amount", BASE))
    wf = waterfall.cross_dimension_waterfall(ws, "amount", BASE, CUR, {}, _members(ws, keys), net_change=net)
    placed = [st["label_key"] for st in _non_residual(wf["steps"])]
    assert sorted(placed) == sorted(keys)
    assert len(wf["key_members"]) == 6
    assert wf["parts_closed"] is True


def test_cross_dimension_waterfall_keeps_member_with_minus_forty_percent(tmp_path):
    ws = _stores_ws(tmp_path / "minus", {
        "up": (100.0, 200.0), "down": (100.0, 60.0), "flat": (50.0, 50.0)})
    net = float(ws.total("amount", CUR) - ws.total("amount", BASE))
    wf = waterfall.cross_dimension_waterfall(
        ws, "amount", BASE, CUR, {}, _members(ws, ["up", "down"]), net_change=net)
    by_key = {st["label_key"]: st for st in _non_residual(wf["steps"])}
    assert set(by_key) == {"up", "down"}
    assert by_key["down"]["value"] == pytest.approx(-40.0)
    assert by_key["down"]["share_of_net"] == pytest.approx(-40.0 / 60.0)


def test_cross_dimension_waterfall_ignores_member_order_choice_but_not_membership(tmp_path):
    ws = _stores_ws(tmp_path / "pick", {"a": (10.0, 30.0), "b": (10.0, 12.0), "c": (10.0, 9.0)})
    net = float(ws.total("amount", CUR) - ws.total("amount", BASE))
    one = waterfall.cross_dimension_waterfall(ws, "amount", BASE, CUR, {}, _members(ws, ["b"]), net_change=net)
    assert [st["label_key"] for st in _non_residual(one["steps"])] == ["b"]
    assert one["steps"][-1]["value"] == pytest.approx(net - 2.0)


# ---------- arithmetic still closes (counter-check) ----------

def test_cross_dimension_waterfall_closes_and_shares_sum_to_one(tmp_path):
    ws = _stores_ws(tmp_path / "close", {
        "a": (40.0, 90.0), "b": (30.0, 20.0), "c": (20.0, 25.0), "d": (10.0, 10.0)})
    net = float(ws.total("amount", CUR) - ws.total("amount", BASE))
    wf = waterfall.cross_dimension_waterfall(
        ws, "amount", BASE, CUR, {}, _members(ws, ["a", "b"]), net_change=net)
    assert wf["parts_closed"] is True
    assert wf["shares_sum_to_one"] is True
    assert math.fsum(st["value"] for st in wf["steps"]) == pytest.approx(net)
    assert math.fsum(st["share_of_net"] for st in wf["steps"]) == pytest.approx(1.0)
    residual = [st for st in wf["steps"] if st.get("residual")]
    assert len(residual) == 1


def test_cross_dimension_waterfall_has_no_judgement_fields(tmp_path):
    ws = _stores_ws(tmp_path / "fields", {"a": (10.0, 20.0), "b": (10.0, 10.0)})
    net = float(ws.total("amount", CUR) - ws.total("amount", BASE))
    wf = waterfall.cross_dimension_waterfall(ws, "amount", BASE, CUR, {}, _members(ws, ["a"]), net_change=net)
    for field in ("selects_key_members", "general_change_distribution", "analysis_dimension", "blocked"):
        assert field not in wf
    assert not any("sentence" in k for k in wf)


def test_empty_member_list_gives_plain_residual_arithmetic_only(tmp_path):
    ws = _stores_ws(tmp_path / "empty", {"a": (10.0, 20.0), "b": (10.0, 10.0)})
    net = float(ws.total("amount", CUR) - ws.total("amount", BASE))
    wf = waterfall.cross_dimension_waterfall(ws, "amount", BASE, CUR, {}, [], net_change=net)
    assert len(wf["steps"]) == 1 and wf["steps"][0]["residual"] is True
    assert wf["steps"][0]["value"] == pytest.approx(net)
    assert wf["parts_closed"] is True
    assert "general_change_distribution" not in wf


def test_contribution_steps_keeps_what_keep_says_and_closes():
    result = {
        "operator": "additive", "total_base": 100.0, "total_cur": 130.0, "total_delta": 30.0,
        "segments": [{"key": k, "delta": d} for k, d in (("a", 20), ("b", -5), ("c", 8), ("d", 4), ("e", 3))],
    }
    wf_all = waterfall.contribution_steps(result, dimension="g", keep=5)
    assert len(_non_residual(wf_all["steps"])) == 5
    wf_two = waterfall.contribution_steps(result, dimension="g", keep=2)
    assert len(_non_residual(wf_two["steps"])) == 2
    for wf in (wf_all, wf_two):
        assert wf["parts_closed"] is True
        assert wf["shares_sum_to_one"] is True
        assert "general_change_distribution" not in wf



# ---------- keep has no default: not passing keep keeps every item, nothing is merged ----------

import inspect  # noqa: E402

_SEVEN = (("a", 20), ("b", -9), ("c", 8), ("d", 6), ("e", 5), ("f", -3), ("g", 2))


def _seven_result():
    return {
        "operator": "additive", "total_base": 100.0,
        "total_cur": 100.0 + sum(d for _, d in _SEVEN),
        "total_delta": float(sum(d for _, d in _SEVEN)),
        "segments": [{"key": k, "delta": float(d)} for k, d in _SEVEN],
    }


def test_contribution_steps_keep_has_no_default():
    p = inspect.signature(waterfall.contribution_steps).parameters["keep"]
    assert p.default is None


def test_waterfalls_for_dimensions_keep_has_no_default():
    p = inspect.signature(waterfall.waterfalls_for_dimensions).parameters["keep"]
    assert p.default is None


def test_source_has_no_numeric_keep_default():
    src = WATERFALL_SRC.read_text(encoding="utf-8")
    assert not re.search(r"keep\s*(:\s*int\s*)?=\s*\d", src)


def test_contribution_steps_without_keep_keeps_every_item_and_merges_nothing():
    wf = waterfall.contribution_steps(_seven_result(), dimension="g")
    non_res = _non_residual(wf["steps"])
    assert sorted(st["label_key"] for st in non_res) == sorted(k for k, _ in _SEVEN)
    # supervisor ruling 22:06: nothing merged, so there is no other/residual step at all
    assert [st for st in wf["steps"] if st.get("residual")] == []
    assert len(wf["steps"]) == len(_SEVEN)
    assert wf["parts_closed"] is True
    assert wf["shares_sum_to_one"] is True


def test_contribution_steps_with_keep_merges_by_that_value():
    wf = waterfall.contribution_steps(_seven_result(), dimension="g", keep=3)
    assert len(_non_residual(wf["steps"])) == 3
    residual = wf["steps"][-1]
    assert residual["residual"] is True and residual["others"] == 4
    assert math.fsum(st["value"] for st in wf["steps"]) == pytest.approx(sum(d for _, d in _SEVEN))


def _seven_store_ws(tmp_path):
    cells = {f"st{i}": (100.0, 100.0 + d) for i, (_, d) in enumerate(_SEVEN)}
    return _stores_ws(tmp_path / "seven", cells)


def test_waterfalls_for_dimensions_without_keep_keeps_every_item(tmp_path):
    ws = _seven_store_ws(tmp_path)
    out = waterfall.waterfalls_for_dimensions(ws, "amount", BASE, CUR, {}, ["store"])
    assert len(out) == 1
    non_res = _non_residual(out[0]["steps"])
    assert len(non_res) == len(_SEVEN)
    assert [st for st in out[0]["steps"] if st.get("residual")] == []   # nothing merged: no other/residual step
    assert out[0]["parts_closed"] is True


def test_waterfalls_for_dimensions_with_keep_merges_by_that_value(tmp_path):
    ws = _seven_store_ws(tmp_path)
    out = waterfall.waterfalls_for_dimensions(ws, "amount", BASE, CUR, {}, ["store"], keep=2)
    assert len(out) == 1
    assert len(_non_residual(out[0]["steps"])) == 2
    assert out[0]["steps"][-1]["others"] == len(_SEVEN) - 2
    assert out[0]["parts_closed"] is True
