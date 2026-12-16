"""Block-local combination concentration.

A combination is one cell inside a main, same-direction secondary, or
offset block. Concentration inside that block uses the block's own
contribution and share change. The recorded cross share is that cell's
signed share of the total change.

Synthetic neutral amounts. No column is tied to a scored question.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import search
from aib.defaults import param
from aib.explanation_cells import cell_numbers, passes_as_finding
from aib.ops.additive import decompose
from aib.workspace import Workspace, window


def _records(rec) -> list[dict]:
    found = []

    def add(landing, shares, host_filters, record_filters=None):
        if not isinstance(landing, dict):
            return
        filters = record_filters if isinstance(record_filters, dict) else host_filters
        found.append({
            "landing": landing,
            "shares": shares or {},
            "filters": dict(filters or {}),
        })

    for cut in rec["cuts"]:
        host = dict(cut.get("filters") or {})
        if cut.get("role") == "combination" and isinstance(cut.get("landing"), dict):
            add(cut["landing"], cut.get("shares") or {}, host)
        nested = cut.get("combination")
        if isinstance(nested, dict) and isinstance(nested.get("landing"), dict):
            add(nested["landing"], nested.get("shares") or {}, host, nested.get("filters"))
        for extra in cut.get("combinations") or []:
            if isinstance(extra, dict) and isinstance(extra.get("landing"), dict):
                add(extra["landing"], extra.get("shares") or {}, host, extra.get("filters"))
    return found


def _find(rec, origin, dim_a, key, other, other_key) -> list[dict]:
    hits = []
    for row in _records(rec):
        landing = row["landing"]
        if landing.get("from") != origin:
            continue
        if landing.get("dimensions") != [dim_a, other]:
            continue
        if landing.get("values") != [key, other_key]:
            continue
        hits.append(row)
    return hits


def _ws(root):
    return Workspace(root), window(*c4.BASE), window(*c4.CUR)


def _two_line_keys(ws, result) -> list:
    min_c = float(param(ws, "finding_min_contribution"))
    min_s = float(param(ws, "finding_min_share_change"))
    keys = []
    for seg in result.get("segments") or []:
        nums = cell_numbers(seg, result)
        contribution, change = nums.get("contribution"), nums.get("share_change")
        if contribution is None or change is None:
            continue
        if contribution >= min_c and abs(change) >= min_s:
            keys.append(seg.get("key"))
    return keys


def _cut(ws, base, cur, dim, scope):
    return search.decompose(ws, "amount", dim, base, cur, scope)[1]


def _numbers(root, block_dim, block_key, other, other_key, parent):
    """Signed share of the question's total change, plus the joint absolute share."""
    ws, base, cur = _ws(root)
    total = _cut(ws, base, cur, block_dim, {})["total_delta"]
    forward = _cut(ws, base, cur, other, {**parent, block_dim: block_key})
    seg = next(x for x in forward["segments"] if x["key"] == other_key)
    joint = decompose(ws.segments("amount", [block_dim, other], base, cur, parent))
    joint_seg = next(x for x in joint["segments"] if x["key"] == f"{block_key} / {other_key}")
    joint_nums = cell_numbers(joint_seg, joint)
    return {
        "ws": ws,
        "signed": seg["delta"] / total,
        "joint_abs": joint_nums["contribution"],
        "joint_sc": joint_nums["share_change"],
        "inside": cell_numbers(seg, forward),
        "forward": forward,
    }


def _assert_signed(row, info):
    """The signed share of the total change is recorded beside the locked cross share."""
    assert "of_total" in row["shares"]
    assert row["shares"]["of_total"] == pytest.approx(info["signed"])


def _conclusion_texts(root, rec) -> list[str]:
    from aib import report
    from aib.reportpage import Nums, _three_lines

    ws = Workspace(root)
    texts = []
    for lang, heading in (("zh", "结论"), ("en", "Conclusion")):
        texts.append(c4.section(report.render(ws, rec, lang=lang), heading))
        where = _three_lines(ws, rec, lang, Nums(lang=lang, state=rec))["where"]
        plain = "\n".join(re.sub(r"<[^>]+>", "", x).replace("\x00", "") for x in where)
        texts.append(plain)
    return texts


def _share_change_cells():
    return [
        {"group": "g1", "channel": "ca", "amount_base": 40, "amount_cur": 200},
        {"group": "g1", "channel": "cb", "amount_base": 200, "amount_cur": 130},
        {"group": "g2", "channel": "ca", "amount_base": 80, "amount_cur": 90},
        {"group": "g9", "channel": "cz", "amount_base": 5000, "amount_cur": 5030},
    ]


def test_two_values_excess_near_one_still_records_combination(tmp_path):
    """Inside the block there are two values. One carries the block's change
    but its excess multiple stays near 1, so the base-mix rule rejects it.
    The block's own contribution and share change still name that one value.
    """
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 80, "amount_cur": 180},
        {"group": "g1", "channel": "cb", "amount_base": 20, "amount_cur": 30},
        {"group": "g2", "channel": "ca", "amount_base": 40, "amount_cur": 50},
        {"group": "g2", "channel": "cb", "amount_base": 40, "amount_cur": 45},
        {"group": "g3", "channel": "cb", "amount_base": 100, "amount_cur": 110},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    info = _numbers(root, "group", "g1", "channel", "ca", {})
    inside = info["inside"]
    band = float(param(info["ws"], "finding_excess_near_one_band"))
    min_excess = float(param(info["ws"], "finding_min_excess_multiple"))
    assert inside["n_groups"] == 2
    assert abs(inside["excess_multiple"] - 1) <= band
    assert inside["excess_multiple"] < min_excess
    assert _two_line_keys(info["ws"], info["forward"]) == ["ca"]
    assert passes_as_finding(inside, info["ws"])["reason"] == "expected_from_base_mix"
    matches = _find(rec, "main", "group", "g1", "channel", "ca")
    assert matches
    _assert_signed(matches[0], info)


def test_offset_records_when_lookback_lands_on_the_main_block(tmp_path):
    """The offset block's change sits on one value of the other dimension.
    From that value, the other dimension concentrates on the main block.
    """
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 20, "amount_cur": 400},
        {"group": "g1", "channel": "cb", "amount_base": 20, "amount_cur": 220},
        {"group": "g2", "channel": "cb", "amount_base": 40, "amount_cur": 5},
        {"group": "g2", "channel": "ca", "amount_base": 80, "amount_cur": 78},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    ws, base, cur = _ws(root)
    inside = _cut(ws, base, cur, "channel", {"group": "g2"})
    assert _two_line_keys(ws, inside) == ["cb"]
    cb = cell_numbers(next(x for x in inside["segments"] if x["key"] == "cb"), inside)
    assert passes_as_finding(cb, ws)["pass"] is True
    lookback = _cut(ws, base, cur, "group", {"channel": "cb"})
    assert _two_line_keys(ws, lookback) == ["g1"]
    matches = _find(rec, "offset", "group", "g2", "channel", "cb")
    assert matches
    info = _numbers(root, "group", "g2", "channel", "cb", {})
    assert info["signed"] < 0
    _assert_signed(matches[0], info)


def test_records_when_joint_absolute_share_is_below_contribution_line(tmp_path):
    """The cell is the one concentrated value inside its block, and its share
    of every cross cell's absolute movement is below the contribution line.
    """
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 15, "amount_cur": 200},
        {"group": "g1", "channel": "cb", "amount_base": 50, "amount_cur": 55},
        {"group": "g2", "channel": "ca", "amount_base": 40, "amount_cur": 120},
        {"group": "g2", "channel": "cb", "amount_base": 80, "amount_cur": 45},
        {"group": "g3", "channel": "ca", "amount_base": 30, "amount_cur": 100},
        {"group": "g3", "channel": "cb", "amount_base": 70, "amount_cur": 45},
        {"group": "g4", "channel": "ca", "amount_base": 25, "amount_cur": 65},
        {"group": "g4", "channel": "cb", "amount_base": 40, "amount_cur": 20},
        {"group": "g5", "channel": "ca", "amount_base": 20, "amount_cur": 70},
        {"group": "g5", "channel": "cb", "amount_base": 90, "amount_cur": 40},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    info = _numbers(root, "group", "g1", "channel", "ca", {})
    minimum = float(param(info["ws"], "finding_min_contribution"))
    assert info["joint_abs"] < minimum
    assert _two_line_keys(info["ws"], info["forward"]) == ["ca"]
    ws, base, cur = _ws(root)
    assert _two_line_keys(ws, _cut(ws, base, cur, "group", {"channel": "ca"})) == ["g1"]
    matches = _find(rec, "main", "group", "g1", "channel", "ca")
    assert matches
    _assert_signed(matches[0], info)


def test_records_when_joint_share_change_is_below_line(tmp_path):
    """The cell clears contribution among all cross cells, and its share change
    against the whole stays under the share-change line. Inside its own block
    it is the only concentrated value.
    """
    cells = _share_change_cells()
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    info = _numbers(root, "group", "g1", "channel", "ca", {})
    min_c = float(param(info["ws"], "finding_min_contribution"))
    min_s = float(param(info["ws"], "finding_min_share_change"))
    assert info["joint_abs"] >= min_c
    assert abs(info["joint_sc"]) < min_s
    assert _two_line_keys(info["ws"], info["forward"]) == ["ca"]
    ws, base, cur = _ws(root)
    assert _two_line_keys(ws, _cut(ws, base, cur, "group", {"channel": "ca"})) == ["g1"]
    matches = _find(rec, "main", "group", "g1", "channel", "ca")
    assert matches
    _assert_signed(matches[0], info)


def test_finds_block_when_first_cut_stops_on_another_dimension(tmp_path):
    """The drill's only cut is an unrelated dimension. The main block is on
    another dimension that was not cut.
    """
    cells = []
    for noise in ("n1", "n2"):
        cells.extend([
            {"noise": noise, "group": "g1", "channel": "ca", "amount_base": 10, "amount_cur": 100},
            {"noise": noise, "group": "g1", "channel": "cb", "amount_base": 20, "amount_cur": 25},
            {"noise": noise, "group": "g2", "channel": "ca", "amount_base": 15, "amount_cur": 20},
            {"noise": noise, "group": "g2", "channel": "cb", "amount_base": 15, "amount_cur": 18},
        ])
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["noise", "group", "channel"])
    layers = [c["dimension"] for c in rec["cuts"] if c.get("role") == "layer"]
    assert layers == ["noise"]
    info = _numbers(root, "group", "g1", "channel", "ca", {})
    assert _two_line_keys(info["ws"], info["forward"]) == ["ca"]
    matches = _find(rec, "main", "group", "g1", "channel", "ca")
    assert matches
    _assert_signed(matches[0], info)


def test_secondary_block_on_the_next_layer_records_combination(tmp_path):
    """The same-direction secondary is a value on the second layer, inside
    the first block. The combination is that cell, not a top-level pair.
    """
    cells = [
        {"group": "g1", "channel": "cm", "bucket": "b0", "amount_base": 20, "amount_cur": 220},
        {"group": "g1", "channel": "cm", "bucket": "b1", "amount_base": 20, "amount_cur": 30},
        {"group": "g1", "channel": "cs", "bucket": "b0", "amount_base": 8, "amount_cur": 12},
        {"group": "g1", "channel": "cs", "bucket": "b1", "amount_base": 8, "amount_cur": 140},
        {"group": "g1", "channel": "co", "bucket": "b0", "amount_base": 40, "amount_cur": 48},
        {"group": "g2", "channel": "cs", "bucket": "b1", "amount_base": 150, "amount_cur": 30},
        {"group": "g2", "channel": "cm", "bucket": "b0", "amount_base": 40, "amount_cur": 48},
        {"group": "g2", "channel": "co", "bucket": "b0", "amount_base": 30, "amount_cur": 33},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=2, dimensions=["group", "channel", "bucket"])
    roles = [c.get("role") for c in rec["cuts"]]
    assert roles[:3] == ["layer", "layer", "cross_check"]
    ws, base, cur = _ws(root)
    layer = _cut(ws, base, cur, "channel", {"group": "g1"})
    secondary_keys = [
        seg["key"] for seg in layer["segments"]
        if seg["key"] != layer["top1_key"] and passes_as_finding(cell_numbers(seg, layer), ws)["pass"]
    ]
    assert secondary_keys == ["cs"]
    parent = {"group": "g1"}
    inside = _cut(ws, base, cur, "bucket", {**parent, "channel": "cs"})
    assert _two_line_keys(ws, inside) == ["b1"]
    assert _two_line_keys(ws, _cut(ws, base, cur, "channel", {**parent, "bucket": "b1"})) == ["cs"]
    matches = _find(rec, "secondary", "channel", "cs", "bucket", "b1")
    assert matches
    assert matches[0]["filters"].get("group") == "g1"
    assert matches[0]["filters"].get("channel") == "cs"
    info = _numbers(root, "channel", "cs", "bucket", "b1", parent)
    _assert_signed(matches[0], info)


def test_spread_inside_block_is_not_a_combination(tmp_path):
    """Two values inside the block each clear contribution and share change.
    Neither one is recorded as the block's combination.
    """
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 10, "amount_cur": 110},
        {"group": "g1", "channel": "cb", "amount_base": 80, "amount_cur": 160},
        {"group": "g2", "channel": "ca", "amount_base": 30, "amount_cur": 40},
        {"group": "g2", "channel": "cb", "amount_base": 30, "amount_cur": 36},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    ws, base, cur = _ws(root)
    inside = _cut(ws, base, cur, "channel", {"group": "g1"})
    assert set(_two_line_keys(ws, inside)) == {"ca", "cb"}
    blocked = [
        row for row in _records(rec)
        if row["landing"].get("dimensions", [None])[0] == "group"
        and row["landing"].get("values", [None])[0] == "g1"
    ]
    assert blocked == []


def test_already_recorded_combination_keeps_signed_share_of_total_change(tmp_path):
    """A pair the previous rule already records stays recorded. Its cross
    share is the cell's signed share of the total change, which is not the
    absolute share of every cross cell.
    """
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 15, "amount_cur": 200},
        {"group": "g1", "channel": "cb", "amount_base": 50, "amount_cur": 55},
        {"group": "g2", "channel": "ca", "amount_base": 40, "amount_cur": 120},
        {"group": "g2", "channel": "cb", "amount_base": 80, "amount_cur": 45},
        {"group": "g3", "channel": "ca", "amount_base": 30, "amount_cur": 100},
        {"group": "g3", "channel": "cb", "amount_base": 70, "amount_cur": 45},
        {"group": "g4", "channel": "ca", "amount_base": 25, "amount_cur": 65},
        {"group": "g4", "channel": "cb", "amount_base": 40, "amount_cur": 20},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    matches = _find(rec, "main", "group", "g1", "channel", "ca")
    assert matches
    info = _numbers(root, "group", "g1", "channel", "ca", {})
    assert info["signed"] != pytest.approx(info["joint_abs"])
    # The cut this pair already had keeps the absolute share of every cross cell.
    assert matches[0]["shares"]["cross"] == pytest.approx(info["joint_abs"])
    _assert_signed(matches[0], info)
    from aib.report import pct
    for text in _conclusion_texts(root, rec):
        assert pct(info["joint_abs"]) in text
        assert pct(info["signed"]) in text


def test_share_of_total_over_one_is_not_a_percent(tmp_path):
    """A signed share past one is written, and not as a percentage over 100."""
    cells = _share_change_cells()
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    info = _numbers(root, "group", "g1", "channel", "ca", {})
    assert abs(info["signed"]) > 1
    shown = f"{info['signed']:+.3f}"
    for text in _conclusion_texts(root, rec):
        lines = [line for line in text.splitlines() if "组合落点" in line or "Combination landing" in line]
        assert lines
        for line in lines:
            percents = [float(v) for v in re.findall(r"(\d+(?:\.\d+)?)%", line)]
            assert all(v <= 100.0 for v in percents), (percents, line)
            assert shown in line
