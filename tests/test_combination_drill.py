"""Combination drill: inside the main block, a same-direction secondary, and an offset,
look at every other cuttable dimension once. Record a combination only when both
sides concentrate on one value and the cross cell passes the three lines.

Synthetic neutral amounts. No business hypothesis is stored in the workspace.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import search
from aib.explanation_cells import cell_numbers
from aib.ops.additive import decompose
from aib.workspace import Workspace, window


def _landings(rec) -> set[tuple]:
    found = set()
    for cut in rec["cuts"]:
        if cut.get("role") != "combination":
            continue
        assert cut.get("role") != "layer"
        landing = cut["landing"]
        dims = landing["dimensions"]
        vals = landing["values"]
        assert len(dims) == 2 and len(vals) == 2
        found.add((landing["from"], dims[0], vals[0], dims[1], vals[1]))
    return found


def _share(result, key) -> float:
    seg = next(x for x in result["segments"] if x["key"] == key)
    return cell_numbers(seg, result)["contribution"]


def _assert_shares(root, rec, filters):
    ws = Workspace(root)
    base, cur = window(*c4.BASE), window(*c4.CUR)
    for cut in rec["cuts"]:
        if cut.get("role") != "combination":
            continue
        landing = cut["landing"]
        dim_a, dim_m = landing["dimensions"]
        key_a, key_m = landing["values"]
        _, marg_a = search.decompose(ws, "amount", dim_a, base, cur, filters)
        _, marg_m = search.decompose(ws, "amount", dim_m, base, cur, filters)
        joint = decompose(ws.segments("amount", [dim_a, dim_m], base, cur, filters))
        cross = _share(joint, f"{key_a} / {key_m}")
        sides = cut["shares"]["sides"]
        assert cut["shares"]["cross"] == pytest.approx(cross)
        assert sides[0]["dimension"] == dim_a and sides[0]["value"] == key_a
        assert sides[0]["share"] == pytest.approx(_share(marg_a, key_a))
        assert sides[1]["dimension"] == dim_m and sides[1]["value"] == key_m
        assert sides[1]["share"] == pytest.approx(_share(marg_m, key_m))


def _assert_endpoint(rec):
    assert [s["id"] for s in rec["slots"]] == ["alpha=a"]
    assert rec["slots"][0]["leaf"] is True
    assert [c["dimension"] for c in rec["cuts"] if c.get("role") == "layer"] == ["alpha"]


def _assert_no_hypothesis(root):
    world = yaml.safe_load((root / "world.yaml").read_text(encoding="utf-8"))
    assert world["mechanisms"] == [] and world["events"] == []


def _trap_frame(routed: bool):
    rows = []

    def add(alpha, late, early, weak, cross, solo, half, b, c, scope="keep"):
        for flat in ("f1", "f2"):
            row = {
                "alpha": alpha, "zz_late": late, "aa_early": early, "aa_flat": flat,
                "weak": weak, "cross": cross, "solo": solo, "half": half,
                "scope_k": scope, "amount_base": b / 2, "amount_cur": c / 2,
            }
            if routed:
                row["pay"] = late
                row["cohort"] = late
            rows.append(row)

    for late, early, weak, cross, solo, half, b, c in (
        ("m", "e1", "w1", "c1", "s1", "h1", 4, 18),
        ("m", "e1", "w1", "c3", "s1", "h2", 4, 10),
        ("m", "e1", "w2", "c1", "s2", "h1", 3, 13),
        ("m", "e1", "w2", "c2", "s2", "h3", 2, 12),
        ("n", "e2", "w2", "c2", "s1", "h2", 8, 20),
        ("o", "e2", "w3", "c3", "s1", "h1", 4, 17),
        ("n", "e3", "w3", "c3", "s2", "h3", 31, 34),
        ("o", "e3", "w3", "c1", "s2", "h2", 2, 4),
    ):
        add("a", late, early, weak, cross, solo, half, b, c)
    add("rest", "m", "e1", "w3", "c1", "s2", "h9", 10, 14)
    add("rest", "n", "e2", "w3", "c3", "s2", "h9", 35, 39)
    add("rest", "o", "e3", "w3", "c3", "s2", "h9", 35, 37)
    add("z", "m", "e1", "w3", "c3", "s1", "h9", 8, 6)
    add("drop_a", "drop_m", "e1", "w1", "c1", "s1", "h1", 5, 500, scope="drop")
    return c4.pair(rows)


def _families_for_trap():
    return {
        "piece": {"columns": ["alpha"], "use": "drill"},
        "flatfam": {"columns": ["aa_flat"], "use": "drill"},
        "earlyfam": {"columns": ["aa_early"], "use": "drill"},
        "latefam": {"columns": ["zz_late"], "use": "drill"},
        "time": {"columns": ["cohort"], "use": "first_cut"},
        "other": {"columns": ["pay"], "use": "filter_only"},
        "scopefam": {"columns": ["scope_k"], "use": "drill"},
        "solofam": {"columns": ["solo"], "use": "drill"},
        "weakfam": {"columns": ["weak"], "use": "drill"},
        "crossfam": {"columns": ["cross"], "use": "drill"},
        "halffam": {"columns": ["half"], "use": "drill"},
    }, {"status": "confirmed", "order": [
        "piece", "flatfam", "earlyfam", "halffam", "solofam", "weakfam", "crossfam", "latefam",
    ]}


@pytest.mark.parametrize("routed", [True, False])
def test_later_dimension_combination_is_recorded_on_both_drill_paths(tmp_path, routed):
    families, order = _families_for_trap() if routed else (None, None)
    root = c4.write_ws(tmp_path / "ws", _trap_frame(routed), families=families, family_order=order, tables=c4.DRILL)
    filters = {"scope_k": "keep"}
    rec = c4.run_at(root, max_depth=1, filters=filters)
    _assert_no_hypothesis(root)
    _assert_endpoint(rec)
    assert _landings(rec) == {("main", "alpha", "a", "zz_late", "m")}
    ws = Workspace(root)
    base, cur = window(*c4.BASE), window(*c4.CUR)
    _, inside = search.decompose(ws, "amount", "zz_late", base, cur, {**filters, "alpha": "a"})
    assert _share(inside, "m") < 0.6
    _assert_shares(root, rec, filters)


def _secondary_frame():
    cells = [
        {"alpha": "a", "late": "m", "band": "x", "amount_base": 20, "amount_cur": 170},
        {"alpha": "a", "late": "n", "band": "x", "amount_base": 60, "amount_cur": 70},
        {"alpha": "c", "late": "x", "band": "p", "amount_base": 15, "amount_cur": 155},
        {"alpha": "c", "late": "x", "band": "q", "amount_base": 25, "amount_cur": 35},
        {"alpha": "rest", "late": "m", "band": "x", "amount_base": 20, "amount_cur": 28},
        {"alpha": "rest", "late": "x", "band": "p", "amount_base": 20, "amount_cur": 26},
        {"alpha": "noise", "late": "x", "band": "x", "amount_base": 200, "amount_cur": 212},
    ]
    return c4.pair(cells)


@pytest.mark.parametrize("routed", [True, False])
def test_secondary_same_direction_block_records_its_combination(tmp_path, routed):
    families = order = None
    if routed:
        families = {
            "piece": {"columns": ["alpha"], "use": "drill"},
            "latefam": {"columns": ["late"], "use": "drill"},
            "bandfam": {"columns": ["band"], "use": "drill"},
        }
        order = {"status": "confirmed", "order": ["piece", "latefam", "bandfam"]}
    root = c4.write_ws(tmp_path / "ws", _secondary_frame(), families=families, family_order=order, tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1)
    _assert_no_hypothesis(root)
    _assert_endpoint(rec)
    assert _landings(rec) == {
        ("main", "alpha", "a", "late", "m"),
        ("secondary", "alpha", "c", "band", "p"),
    }
    _assert_shares(root, rec, {})


def _offset_frame():
    cells = [
        {"alpha": "a", "opp": "v", "amount_base": 20, "amount_cur": 210},
        {"alpha": "a", "opp": "u", "amount_base": 100, "amount_cur": 110},
        {"alpha": "z", "opp": "u", "amount_base": 150, "amount_cur": 10},
        {"alpha": "z", "opp": "v", "amount_base": 110, "amount_cur": 100},
        {"alpha": "tiny", "opp": "t", "amount_base": 20, "amount_cur": 18},
        {"alpha": "noise", "opp": "n", "amount_base": 430, "amount_cur": 440},
    ]
    return c4.pair(cells)


@pytest.mark.parametrize("routed", [True, False])
def test_offset_block_records_its_combination(tmp_path, routed):
    families = order = None
    if routed:
        families = {
            "piece": {"columns": ["alpha"], "use": "drill"},
            "oppfam": {"columns": ["opp"], "use": "drill"},
        }
        order = {"status": "confirmed", "order": ["piece", "oppfam"]}
    root = c4.write_ws(tmp_path / "ws", _offset_frame(), families=families, family_order=order, tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1)
    _assert_no_hypothesis(root)
    _assert_endpoint(rec)
    assert _landings(rec) == {
        ("main", "alpha", "a", "opp", "v"),
        ("offset", "alpha", "z", "opp", "u"),
    }
    _assert_shares(root, rec, {})
