"""Cross-dimension additive decomposition & cell_numbers arithmetic (neutral entry).

Replaces the retired aib.run combination-drilling state-machine tests with direct
neutral checks on Workspace.segments, ops.additive.decompose, explanation_cells.cell_numbers,
and aib.calc two-dimension additive entry. Synthetic neutral amounts only.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import calc, search
from aib.explanation_cells import cell_numbers
from aib.ops.additive import decompose
from aib.workspace import Workspace, window


def _share(result, key) -> float:
    seg = next(x for x in result["segments"] if x["key"] == key)
    return cell_numbers(seg, result)["contribution"]


def _trap_frame():
    rows = []

    def add(alpha, late, early, b, c, scope="keep"):
        rows.append({
            "alpha": alpha, "zz_late": late, "aa_early": early,
            "scope_k": scope, "amount_base": b, "amount_cur": c,
        })

    add("a", "m", "e1", 13, 53)
    add("a", "n", "e2", 39, 54)
    add("a", "o", "e3", 6, 21)
    add("rest", "m", "e1", 10, 14)
    add("rest", "n", "e2", 35, 39)
    add("rest", "o", "e3", 35, 37)
    add("z", "m", "e1", 8, 6)
    add("drop_a", "drop_m", "e1", 5, 500, scope="drop")
    return c4.pair(rows)


@pytest.mark.parametrize("dim_b", ["zz_late", "aa_early"])
def test_cross_cell_decomposition_closes_under_scope_filter(tmp_path, dim_b):
    root = c4.write_ws(tmp_path / "ws", _trap_frame(), tables=c4.DRILL)
    ws = Workspace(root)
    base, cur = window(*c4.BASE), window(*c4.CUR)
    filters = {"scope_k": "keep"}

    _, marg_a = search.decompose(ws, "amount", "alpha", base, cur, filters)
    _, marg_b = search.decompose(ws, "amount", dim_b, base, cur, filters)
    joint = decompose(ws.segments("amount", ["alpha", dim_b], base, cur, filters))

    assert marg_a["closed"] is True
    assert marg_b["closed"] is True
    assert joint["closed"] is True
    assert joint["total_delta"] == pytest.approx(marg_a["total_delta"])
    assert joint["total_delta"] == pytest.approx(marg_b["total_delta"])
    assert sum(cell_numbers(s, joint)["contribution"] for s in joint["segments"]) == pytest.approx(1.0)


@pytest.mark.parametrize("target_alpha,target_late,expected_delta", [
    ("a", "m", 40.0),
    ("z", "m", -2.0),
])
def test_same_direction_and_offset_cross_cell_numbers(tmp_path, target_alpha, target_late, expected_delta):
    root = c4.write_ws(tmp_path / "ws", _trap_frame(), tables=c4.DRILL)
    ws = Workspace(root)
    base, cur = window(*c4.BASE), window(*c4.CUR)
    filters = {"scope_k": "keep"}

    joint = decompose(ws.segments("amount", ["alpha", "zz_late"], base, cur, filters))
    key = f"{target_alpha} / {target_late}"
    seg = next(s for s in joint["segments"] if s["key"] == key)
    nums = cell_numbers(seg, joint)
    assert seg["delta"] == pytest.approx(expected_delta)
    assert seg["share"] == pytest.approx(expected_delta / joint["total_delta"])
    abs_total = sum(abs(s["delta"]) for s in joint["segments"])
    assert nums["contribution"] == pytest.approx(abs(expected_delta) / abs_total)


@pytest.mark.parametrize("include_offset", [True, False])
def test_calc_add_two_dimension_matches_ops_additive(tmp_path, include_offset):
    rows = [
        {"维度1": "alpha", "维度值1": "a", "维度2": "zz_late", "维度值2": "m", "基期": 13.0, "当期": 53.0},
        {"维度1": "alpha", "维度值1": "a", "维度2": "zz_late", "维度值2": "n", "基期": 39.0, "当期": 54.0},
        {"维度1": "alpha", "维度值1": "rest", "维度2": "zz_late", "维度值2": "m", "基期": 10.0, "当期": 14.0},
    ]
    if include_offset:
        rows.append({"维度1": "alpha", "维度值1": "z", "维度2": "zz_late", "维度值2": "m", "基期": 8.0, "当期": 6.0})
    out = calc.run_kind("add", rows)
    assert out["closed"] is True
    expected_total = 57.0 if include_offset else 59.0
    assert out["总变化量"] == pytest.approx(expected_total)
    assert sum(r["贡献度"] for r in out["rows"]) == pytest.approx(1.0)
