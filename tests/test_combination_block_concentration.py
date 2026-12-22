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
from aib.explanation_cells import cell_numbers, judge_cut, passes_as_finding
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


def _total_change_clause(text: str, signed: float) -> str:
    """How a signed share of the total change has to be written.

    The percent itself is unsigned and at most 100%. Past 100% the magnitude
    is a ratio, with no percent sign. Direction is a word, not a sign on the
    percent. The phrases are the ordinary ones a share check looks for.
    """
    if abs(signed) > 1:
        magnitude_zh = f"{abs(signed):.3f} 倍"
        magnitude_en = f"{abs(signed):.3f} times"
    else:
        magnitude_zh = magnitude_en = f"{abs(signed):.1%}"
    if "组合落点" in text:
        direction = "同向" if signed >= 0 else "反向抵消"
        return f"占总变化 {magnitude_zh}，方向为{direction}"
    direction = "same direction" if signed >= 0 else "offsetting the other way"
    return f"share of the total change {magnitude_en}, {direction}"


_SIGNED_SHARE_PERCENT = re.compile(
    r"(?:占[^\d−+\-]{0,8}|share of [a-z ]{0,20})\s*[−+\-]\d+(?:\.\d+)?%"
)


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


def test_general_change_top_is_not_recorded_when_joint_share_change_is_small(tmp_path):
    """The cross cell's share change against the whole is under the line, and
    inside the largest group one channel clears both lines. That group cut is a
    general change, so its largest value is not a block.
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
    marginal = _cut(ws, base, cur, "group", {})
    assert judge_cut(marginal, ws, dimension="group")["kind"] == "general_change"
    assert marginal["top1_key"] == "g1"
    assert _two_line_keys(ws, _cut(ws, base, cur, "group", {"channel": "ca"})) == ["g1"]
    assert _find(rec, "main", "group", "g1", "channel", "ca") == []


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
        {"group": "g1", "channel": "cm", "bucket": "b0", "amount_base": 16, "amount_cur": 220},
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
        assert pct(abs(info["joint_abs"]), signed=False) in text
        clause = _total_change_clause(text, info["signed"])
        assert clause in text, (clause, text)
        assert "相对总变化" not in text
        assert _SIGNED_SHARE_PERCENT.search(text) is None


def test_share_of_total_over_one_is_not_a_percent(tmp_path):
    """A share past one is a ratio, not a percentage over 100, and has no sign."""
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 20, "amount_cur": 220},
        {"group": "g1", "channel": "cb", "amount_base": 40, "amount_cur": 20},
        {"group": "g2", "channel": "ca", "amount_base": 30, "amount_cur": 36},
        {"group": "g2", "channel": "cb", "amount_base": 180, "amount_cur": 40},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    info = _numbers(root, "group", "g1", "channel", "ca", {})
    assert abs(info["signed"]) > 1
    for text in _conclusion_texts(root, rec):
        lines = [line for line in text.splitlines() if "组合落点" in line or "Combination landing" in line]
        assert lines
        clause = _total_change_clause(text, info["signed"])
        assert clause in text, (clause, text)
        assert "相对总变化" not in text
        for line in lines:
            percents = [float(v) for v in re.findall(r"(\d+(?:\.\d+)?)%", line)]
            assert all(v <= 100.0 for v in percents), (percents, line)
            assert _SIGNED_SHARE_PERCENT.search(line) is None


def test_records_when_other_dimension_cancels_and_block_is_concentrated(tmp_path):
    """The other dimension offsets itself, so it does not point back at this block.

    Inside the block one value still clears both lines. That cell is recorded.
    """
    cells = [
        {"region": "r1", "channel": "ca", "amount_base": 10, "amount_cur": 200},
        {"region": "r1", "channel": "cb", "amount_base": 100, "amount_cur": 110},
        {"region": "r1", "channel": "cc", "amount_base": 100, "amount_cur": 105},
        {"region": "r2", "channel": "ca", "amount_base": 10, "amount_cur": 180},
        {"region": "r2", "channel": "cb", "amount_base": 400, "amount_cur": 40},
        {"region": "r2", "channel": "cc", "amount_base": 50, "amount_cur": 55},
        {"region": "r3", "channel": "ca", "amount_base": 40, "amount_cur": 42},
        {"region": "r3", "channel": "cb", "amount_base": 40, "amount_cur": 38},
        {"region": "r3", "channel": "cc", "amount_base": 40, "amount_cur": 41},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "region", {})
    judged = judge_cut(marginal, ws, dimension="region")
    assert judged["kind"] == "findings"
    assert judged["main"]["cell"]["key"] == "r1"
    inside = _cut(ws, base, cur, "channel", {"region": "r1"})
    assert _two_line_keys(ws, inside) == ["ca"]
    lookback = _cut(ws, base, cur, "region", {"channel": "ca"})
    pointed = _two_line_keys(ws, lookback)
    assert "r1" in pointed and len(pointed) != 1
    matches = _find(rec, "main", "region", "r1", "channel", "ca")
    assert matches
    info = _numbers(root, "region", "r1", "channel", "ca", {})
    _assert_signed(matches[0], info)


def test_proportional_shrink_inside_block_is_not_a_combination(tmp_path):
    """A confirmed block shrinks in proportion across its values.

    One value carries most of the block's change, and its share of the block
    does not move by 5 percentage points. That is not a combination.
    """
    cells = [
        {"region": "r1", "tier": "t1", "amount_base": 40, "amount_cur": 200},
        {"region": "r1", "tier": "t2", "amount_base": 10, "amount_cur": 50},
        {"region": "r2", "tier": "t1", "amount_base": 400, "amount_cur": 420},
        {"region": "r2", "tier": "t2", "amount_base": 100, "amount_cur": 110},
        {"region": "r3", "tier": "t1", "amount_base": 300, "amount_cur": 310},
        {"region": "r3", "tier": "t2", "amount_base": 80, "amount_cur": 88},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "tier"])
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "region", {})
    assert judge_cut(marginal, ws, dimension="region")["main"]["cell"]["key"] == "r1"
    inside = _cut(ws, base, cur, "tier", {"region": "r1"})
    t1 = cell_numbers(next(x for x in inside["segments"] if x["key"] == "t1"), inside)
    minimum = float(param(ws, "finding_min_contribution"))
    share_line = float(param(ws, "finding_min_share_change"))
    assert t1["contribution"] >= minimum
    assert abs(t1["share_change"]) < share_line
    assert _two_line_keys(ws, inside) == []
    blocked = [
        row for row in _records(rec)
        if row["landing"].get("dimensions", [None])[0] == "region"
        and row["landing"].get("values", [None])[0] == "r1"
    ]
    assert blocked == []


def test_two_or_more_values_clearing_both_lines_is_not_a_combination(tmp_path):
    """Two values in one dimension each clear both lines. Neither is the combination."""
    cells = [
        {"region": "r1", "cohort": "k1", "amount_base": 10, "amount_cur": 110},
        {"region": "r1", "cohort": "k2", "amount_base": 80, "amount_cur": 160},
        {"region": "r2", "cohort": "k1", "amount_base": 30, "amount_cur": 40},
        {"region": "r2", "cohort": "k2", "amount_base": 30, "amount_cur": 36},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "cohort"])
    ws, base, cur = _ws(root)
    inside = _cut(ws, base, cur, "cohort", {"region": "r1"})
    assert set(_two_line_keys(ws, inside)) == {"k1", "k2"}
    blocked = [
        row for row in _records(rec)
        if row["landing"].get("dimensions", [None])[0] == "region"
        and row["landing"].get("values", [None])[0] == "r1"
    ]
    assert blocked == []


def test_keeps_only_the_strongest_dimension_inside_one_block(tmp_path):
    """Two other dimensions each concentrate. Only the larger share of the block is kept."""
    cells = [
        {"region": "r1", "channel": "ca", "tier": "t1", "amount_base": 100, "amount_cur": 220},
        {"region": "r1", "channel": "ca", "tier": "t2", "amount_base": 20, "amount_cur": 30},
        {"region": "r1", "channel": "cb", "tier": "t1", "amount_base": 40, "amount_cur": 65},
        {"region": "r1", "channel": "cb", "tier": "t2", "amount_base": 20, "amount_cur": 28},
        {"region": "r2", "channel": "ca", "tier": "t1", "amount_base": 40, "amount_cur": 48},
        {"region": "r2", "channel": "cb", "tier": "t2", "amount_base": 40, "amount_cur": 44},
        {"region": "r3", "channel": "ca", "tier": "t2", "amount_base": 35, "amount_cur": 40},
        {"region": "r3", "channel": "cb", "tier": "t1", "amount_base": 35, "amount_cur": 38},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel", "tier"])
    ws, base, cur = _ws(root)
    assert judge_cut(_cut(ws, base, cur, "region", {}), ws, dimension="region")["main"]["cell"]["key"] == "r1"
    by_channel = _cut(ws, base, cur, "channel", {"region": "r1"})
    by_tier = _cut(ws, base, cur, "tier", {"region": "r1"})
    assert _two_line_keys(ws, by_channel) == ["ca"]
    assert _two_line_keys(ws, by_tier) == ["t1"]
    channel_share = cell_numbers(next(x for x in by_channel["segments"] if x["key"] == "ca"), by_channel)["contribution"]
    tier_share = cell_numbers(next(x for x in by_tier["segments"] if x["key"] == "t1"), by_tier)["contribution"]
    assert tier_share > channel_share
    assert passes_as_finding(cell_numbers(next(x for x in by_channel["segments"] if x["key"] == "ca"), by_channel), ws)["pass"] is False
    assert passes_as_finding(cell_numbers(next(x for x in by_tier["segments"] if x["key"] == "t1"), by_tier), ws)["pass"] is False
    assert _find(rec, "main", "region", "r1", "tier", "t1")
    assert _find(rec, "main", "region", "r1", "channel", "ca") == []


def test_zero_current_block_is_not_a_combination(tmp_path):
    """The block's current total is 0, so its current share is undefined.

    A large contribution inside that block is not rewritten as a combination.
    """
    cells = [
        {"region": "r1", "channel": "ca", "amount_base": 80, "amount_cur": 0},
        {"region": "r1", "channel": "cb", "amount_base": 20, "amount_cur": 0},
        {"region": "r2", "channel": "ca", "amount_base": 30, "amount_cur": 90},
        {"region": "r2", "channel": "cb", "amount_base": 40, "amount_cur": 50},
        {"region": "r3", "channel": "ca", "amount_base": 40, "amount_cur": 42},
        {"region": "r3", "channel": "cb", "amount_base": 50, "amount_cur": 48},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "region", {})
    assert judge_cut(marginal, ws, dimension="region")["main"]["cell"]["key"] == "r1"
    block = next(x for x in marginal["segments"] if x["key"] == "r1")
    assert block["cur"] == 0
    inside = _cut(ws, base, cur, "channel", {"region": "r1"})
    assert inside["total_cur"] == 0
    ca = cell_numbers(next(x for x in inside["segments"] if x["key"] == "ca"), inside)
    assert ca["contribution"] >= float(param(ws, "finding_min_contribution"))
    assert ca["share_change"] is None
    assert _two_line_keys(ws, inside) == []
    blocked = [
        row for row in _records(rec)
        if row["landing"].get("dimensions", [None])[0] == "region"
        and row["landing"].get("values", [None])[0] == "r1"
    ]
    assert blocked == []


def test_uniform_dimension_does_not_use_top1_as_a_block(tmp_path):
    """A dimension with no finding does not lend its largest value as a main block.

    Inside that value one channel clears both lines, and from that channel the
    dimension points back. It is still not a combination.
    """
    cells = [
        {"segment": "s1", "channel": "ca", "amount_base": 80, "amount_cur": 190},
        {"segment": "s1", "channel": "cb", "amount_base": 20, "amount_cur": 30},
        {"segment": "s2", "channel": "ca", "amount_base": 40, "amount_cur": 45},
        {"segment": "s2", "channel": "cb", "amount_base": 40, "amount_cur": 145},
        {"segment": "s3", "channel": "ca", "amount_base": 40, "amount_cur": 42},
        {"segment": "s3", "channel": "cb", "amount_base": 50, "amount_cur": 158},
        {"segment": "s4", "channel": "ca", "amount_base": 30, "amount_cur": 33},
        {"segment": "s4", "channel": "cb", "amount_base": 40, "amount_cur": 147},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["segment", "channel"])
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "segment", {})
    judged = judge_cut(marginal, ws, dimension="segment")
    assert judged["kind"] == "general_change"
    assert judged["main"] is None
    assert marginal["top1_key"] == "s1"
    inside = _cut(ws, base, cur, "channel", {"segment": "s1"})
    assert _two_line_keys(ws, inside) == ["ca"]
    assert _two_line_keys(ws, _cut(ws, base, cur, "segment", {"channel": "ca"})) == ["s1"]
    assert _find(rec, "main", "segment", "s1", "channel", "ca") == []


def _abs_share_of(result, pred) -> float:
    segs = result.get("segments") or []
    total = sum(abs(s.get("delta") or 0.0) for s in segs)
    if total <= 0:
        return 0.0
    return sum(abs(s.get("delta") or 0.0) for s in segs if pred(s)) / total


def _ongoing_result(result) -> dict:
    """The same additive cut with exits and entrants removed, shares recomputed."""
    kept = []
    for seg in result.get("segments") or []:
        if (seg.get("base") or 0) > 0 and (seg.get("cur") or 0) > 0:
            kept.append({k: v for k, v in seg.items() if k not in ("abs_share", "weight_base", "weight_cur")})
    total_base = sum(s["base"] for s in kept)
    total_cur = sum(s["cur"] for s in kept)
    return {
        "operator": "additive",
        "total_base": total_base,
        "total_cur": total_cur,
        "total_delta": total_cur - total_base,
        "segments": kept,
    }


def test_exit_mass_lets_the_ongoing_value_record_a_combination(tmp_path):
    """Several values go to zero and together carry at least 15% of the movement.

    Judged with those values still in the denominator, the cut is a general
    change. The ongoing values, judged on their own, have one value past the
    three lines. That value concentrates on one other dimension, so the
    combination is recorded. The values that went to zero are not.
    """
    cells = [
        {"region": "focus", "channel": "ca", "amount_base": 38, "amount_cur": 98},
        {"region": "focus", "channel": "cb", "amount_base": 32, "amount_cur": 52},
        {"region": "peer", "channel": "cb", "amount_base": 200, "amount_cur": 260},
        {"region": "peer2", "channel": "cb", "amount_base": 200, "amount_cur": 270},
        {"region": "gone1", "channel": "cb", "amount_base": 30, "amount_cur": 0},
        {"region": "gone2", "channel": "cb", "amount_base": 20, "amount_cur": 0},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "region", {})
    assert judge_cut(marginal, ws, dimension="region")["kind"] == "general_change"
    exit_share = _abs_share_of(marginal, lambda s: (s.get("base") or 0) > 0 and (s.get("cur") or 0) == 0)
    assert exit_share >= 0.15
    ongoing = judge_cut(_ongoing_result(marginal), ws, dimension="region")
    assert ongoing["kind"] == "findings"
    assert [f["cell"]["key"] for f in ongoing["findings"]] == ["focus"]
    inside = _cut(ws, base, cur, "channel", {"region": "focus"})
    assert _two_line_keys(ws, inside) == ["ca"]
    ca = cell_numbers(next(x for x in inside["segments"] if x["key"] == "ca"), inside)
    assert passes_as_finding(ca, ws)["pass"] is False
    matches = _find(rec, "main", "region", "focus", "channel", "ca")
    assert matches
    for row in _records(rec):
        assert row["landing"].get("values", [None])[0] not in ("gone1", "gone2")


def test_small_exit_tail_does_not_split_the_ongoing_values(tmp_path):
    """A few values go to zero, and together they are under 15% of the movement.

    The full cut is a general change. Judged alone, one ongoing value would
    pass the three lines, but that tail is too small to split off. No
    combination is recorded for it.
    """
    cells = [
        {"region": "focus", "channel": "ca", "amount_base": 38, "amount_cur": 98},
        {"region": "focus", "channel": "cb", "amount_base": 32, "amount_cur": 52},
        {"region": "peer", "channel": "cb", "amount_base": 200, "amount_cur": 260},
        {"region": "peer2", "channel": "cb", "amount_base": 200, "amount_cur": 270},
        {"region": "gone1", "channel": "cb", "amount_base": 16, "amount_cur": 0},
        {"region": "gone2", "channel": "cb", "amount_base": 12, "amount_cur": 0},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "region", {})
    assert judge_cut(marginal, ws, dimension="region")["kind"] == "general_change"
    exit_share = _abs_share_of(marginal, lambda s: (s.get("base") or 0) > 0 and (s.get("cur") or 0) == 0)
    assert exit_share < 0.15
    ongoing = judge_cut(_ongoing_result(marginal), ws, dimension="region")
    assert ongoing["kind"] == "findings"
    assert ongoing["main"]["cell"]["key"] == "focus"
    inside = _cut(ws, base, cur, "channel", {"region": "focus"})
    assert _two_line_keys(ws, inside) == ["ca"]
    blocked = [
        row for row in _records(rec)
        if row["landing"].get("dimensions", [None])[0] == "region"
        and row["landing"].get("values", [None])[0] == "focus"
    ]
    assert blocked == []


def test_drilled_parent_block_is_not_crossed(tmp_path):
    """A block that already has a child cut is not crossed again.

    The child block is. A dimension in the same parent-child hierarchy is not
    a combination dimension of the block.
    """
    cells = [
        {"region": "r1", "city": "c1", "channel": "ca", "amount_base": 8, "amount_cur": 70},
        {"region": "r1", "city": "c1", "channel": "cb", "amount_base": 11, "amount_cur": 60},
        {"region": "r1", "city": "c1", "channel": "cc", "amount_base": 11, "amount_cur": 60},
        {"region": "r1", "city": "c2", "channel": "ca", "amount_base": 24, "amount_cur": 40},
        {"region": "r1", "city": "c2", "channel": "cb", "amount_base": 23, "amount_cur": 30},
        {"region": "r1", "city": "c2", "channel": "cc", "amount_base": 23, "amount_cur": 20},
    ]
    for region, last_cur in (("r2", 35), ("r3", 30)):
        parts = [34, 33, 33, 34, 33, 33]
        curs = [35, 35, 35, 35, 35, last_cur]
        cities = ["c1", "c1", "c1", "c2", "c2", "c2"]
        channels = ["ca", "cb", "cc", "ca", "cb", "cc"]
        for city, channel, base_amt, cur_amt in zip(cities, channels, parts, curs):
            cells.append({
                "region": region, "city": city, "channel": channel,
                "amount_base": base_amt, "amount_cur": cur_amt,
            })
    families = {
        "place": {"columns": ["region", "city"], "hierarchy": [["region", "city"]], "use": "drill"},
        "path": {"columns": ["channel"], "use": "drill"},
    }
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL, families=families)
    rec = c4.run_at(root, max_depth=2, dimensions=["region", "city", "channel"])
    layers = [(c.get("dimension"), dict(c.get("filters") or {})) for c in rec["cuts"] if c.get("role") == "layer"]
    assert layers[0] == ("region", {})
    assert ("city", {"region": "r1"}) in layers
    parent = [
        row for row in _records(rec)
        if row["landing"].get("dimensions", [None])[0] == "region"
    ]
    assert parent == []
    matches = _find(rec, "main", "city", "c1", "channel", "ca")
    assert matches
    assert matches[0]["filters"].get("region") == "r1"
    assert matches[0]["filters"].get("city") == "c1"


def test_same_hierarchy_dimensions_are_not_combination_dimensions(tmp_path):
    """A parent and its child are one drill, not a cross. An independent dimension still is."""
    from aib.route import combination_dimensions

    cells = [
        {"region": "r1", "city": "c1", "channel": "ca", "origin": "o1", "amount_base": 10, "amount_cur": 20},
        {"region": "r1", "city": "c2", "channel": "cb", "origin": "o2", "amount_base": 10, "amount_cur": 12},
        {"region": "r2", "city": "c1", "channel": "ca", "origin": "o1", "amount_base": 10, "amount_cur": 11},
        {"region": "r2", "city": "c2", "channel": "cb", "origin": "o2", "amount_base": 10, "amount_cur": 13},
    ]
    families = {
        "place": {"columns": ["region", "city"], "hierarchy": [["region", "city"]], "use": "drill"},
        "path": {"columns": ["channel", "origin"], "use": "drill"},
    }
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL, families=families)
    ws = Workspace(root)
    assert "city" not in combination_dimensions(ws, "amount", "region", {})
    assert "region" not in combination_dimensions(ws, "amount", "city", {})
    assert "channel" in combination_dimensions(ws, "amount", "region", {})
    assert "origin" in combination_dimensions(ws, "amount", "region", {})
    assert "city" in combination_dimensions(ws, "amount", "channel", {})
    assert "origin" in combination_dimensions(ws, "amount", "channel", {})


def test_offset_alone_does_not_hide_another_dimensions_combination(tmp_path):
    """A general change whose only block is an offset does not hide another dimension.

    The other dimension has a main block that concentrates, and that combination
    is recorded.
    """
    cells = []

    def add(segment, region, channel, base_amt, cur_amt):
        cells.append({
            "segment": segment, "region": region, "channel": channel,
            "amount_base": base_amt, "amount_cur": cur_amt,
        })

    add("s1", "r1", "ca", 1, 35)
    add("s1", "r1", "cb", 3, 5)
    add("s2", "r1", "ca", 1, 35)
    add("s2", "r1", "cb", 3, 5)
    add("s3", "r1", "ca", 2, 90)
    add("s3", "r1", "cb", 6, 10)
    add("sd", "r1", "ca", 1, 10)
    add("sd", "r1", "cb", 3, 10)
    add("s1", "r2", "cb", 18, 40)
    add("s2", "r2", "cb", 18, 38)
    add("s3", "r2", "cb", 6, 3)
    add("sd", "r2", "cb", 38, 9)
    add("s1", "r3", "cb", 18, 40)
    add("s2", "r3", "cb", 18, 37)
    add("s3", "r3", "cb", 6, 2)
    add("sd", "r3", "cb", 38, 6)
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["segment", "region", "channel"])
    layers = [c["dimension"] for c in rec["cuts"] if c.get("role") == "layer"]
    assert layers == ["segment"]
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "segment", {})
    judged = judge_cut(marginal, ws, dimension="segment")
    assert judged["kind"] == "general_change"
    assert judged["main"] is None
    region = _cut(ws, base, cur, "region", {})
    assert judge_cut(region, ws, dimension="region")["main"]["cell"]["key"] == "r1"
    inside = _cut(ws, base, cur, "channel", {"region": "r1"})
    assert _two_line_keys(ws, inside) == ["ca"]
    # region=r1 × channel=ca contains the finer channel=ca × segment=s3 cell, so the write
    # keeps the finer combination. The offset on segment does not hide that recording.
    assert _find(rec, "main", "channel", "ca", "segment", "s3")
    assert not _find(rec, "main", "region", "r1", "channel", "ca")


def _combo_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if "组合落点" in line or "Combination landing" in line]


def _row_ids(ws, **equals) -> set:
    """Index of every base-period and current-period row matching these values."""
    import pandas as pd

    frame = ws.sources.frame("data")
    date = pd.to_datetime(frame["order_date"])
    base0, base1 = pd.Timestamp(c4.BASE[0]), pd.Timestamp(c4.BASE[1])
    cur0, cur1 = pd.Timestamp(c4.CUR[0]), pd.Timestamp(c4.CUR[1])
    period = ((date >= base0) & (date <= base1)) | ((date >= cur0) & (date <= cur1))
    mask = period
    for col, val in equals.items():
        mask = mask & (frame[col].astype(str) == str(val))
    return set(frame.index[mask])


_SHARE_PERCENT = re.compile(
    r"(?:占[^\d−+\-]{0,8}|share of [a-z ]{0,20})\s*([−+\-]?)(\d+(?:\.\d+)?)%"
)


def test_keeps_the_smaller_cell_when_one_row_set_contains_the_other(tmp_path):
    """A coarser cell whose rows contain a finer cell is not a second landing.

    The finer cell is the one kept.
    """
    cells = []
    for noise in ("n1", "n2", "n3"):
        cells.extend([
            {"noise": noise, "region": "r1", "city": "c1", "channel": "ca", "amount_base": 8, "amount_cur": 80},
            {"noise": noise, "region": "r1", "city": "c1", "channel": "cb", "amount_base": 6, "amount_cur": 8},
            {"noise": noise, "region": "r1", "city": "c2", "channel": "ca", "amount_base": 4, "amount_cur": 6},
            {"noise": noise, "region": "r1", "city": "c2", "channel": "cb", "amount_base": 10, "amount_cur": 12},
            {"noise": noise, "region": "r2", "city": "c3", "channel": "ca", "amount_base": 20, "amount_cur": 22},
            {"noise": noise, "region": "r2", "city": "c3", "channel": "cb", "amount_base": 20, "amount_cur": 21},
        ])
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["noise", "region", "city", "channel"])
    assert not _find(rec, "main", "region", "r1", "channel", "ca")
    assert _find(rec, "main", "city", "c1", "channel", "ca")
    ws = Workspace(root)
    fine = _row_ids(ws, city="c1", channel="ca")
    coarse = _row_ids(ws, region="r1", channel="ca")
    assert fine < coarse
    for text in _conclusion_texts(root, rec):
        lines = _combo_lines(text)
        assert any("city=c1" in line and "channel=ca" in line for line in lines)
        assert not any("region=r1" in line for line in lines)


def test_keeps_one_landing_when_synonym_columns_hit_the_same_rows(tmp_path):
    """Two columns that name the same rows are one landing.

    Impact ties, so the landing whose dimension names sort first is kept.
    """
    cells = []
    for noise in ("n1", "n2", "n3"):
        cells.extend([
            {"noise": noise, "region": "r1", "alias": "a1", "channel": "ca", "amount_base": 5, "amount_cur": 60},
            {"noise": noise, "region": "r1", "alias": "a1", "channel": "cb", "amount_base": 20, "amount_cur": 22},
            {"noise": noise, "region": "r2", "alias": "a2", "channel": "ca", "amount_base": 20, "amount_cur": 22},
            {"noise": noise, "region": "r2", "alias": "a2", "channel": "cb", "amount_base": 20, "amount_cur": 21},
        ])
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["noise", "region", "alias", "channel"])
    assert not _find(rec, "main", "region", "r1", "channel", "ca")
    assert _find(rec, "main", "alias", "a1", "channel", "ca")
    ws = Workspace(root)
    left = _row_ids(ws, region="r1", channel="ca")
    right = _row_ids(ws, alias="a1", channel="ca")
    assert left == right
    assert len(left | right) > 0
    overlap = len(left & right) / len(left | right)
    assert overlap >= 0.9
    for text in _conclusion_texts(root, rec):
        lines = _combo_lines(text)
        assert any("alias=a1" in line and "channel=ca" in line for line in lines)
        assert not any("region=r1" in line for line in lines)


def test_conclusion_shows_at_most_three_landings_and_keeps_the_main(tmp_path):
    """More than three landings are stored. The conclusion shows three, and the main stays."""
    cells = [
        {"group": "gm", "channel": "ca", "amount_base": 10, "amount_cur": 200},
        {"group": "gm", "channel": "cb", "amount_base": 30, "amount_cur": 40},
        {"group": "gs", "channel": "cc", "amount_base": 8, "amount_cur": 90},
        {"group": "gs", "channel": "cd", "amount_base": 20, "amount_cur": 24},
        {"group": "o1", "channel": "ce", "amount_base": 80, "amount_cur": 10},
        {"group": "o1", "channel": "cf", "amount_base": 20, "amount_cur": 18},
        {"group": "o2", "channel": "cg", "amount_base": 70, "amount_cur": 8},
        {"group": "o2", "channel": "ch", "amount_base": 15, "amount_cur": 14},
        {"group": "o3", "channel": "ck", "amount_base": 55, "amount_cur": 8},
        {"group": "o3", "channel": "cl", "amount_base": 10, "amount_cur": 9},
        {"group": "f1", "channel": "ci", "amount_base": 40, "amount_cur": 48},
        {"group": "f2", "channel": "cj", "amount_base": 40, "amount_cur": 46},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    stored = _records(rec)
    assert len(stored) >= 4
    assert _find(rec, "main", "group", "gm", "channel", "ca")
    assert _find(rec, "offset", "group", "o3", "channel", "ck")
    for text in _conclusion_texts(root, rec):
        lines = _combo_lines(text)
        assert len(lines) == 3
        assert any("group=gm" in line for line in lines)
        assert not any("group=o3" in line for line in lines)


def test_conclusion_names_each_share_denominator(tmp_path):
    """The cross share and the share of the total change name their denominators.

    The stored cross share stays. A share percent next to 占 or 'share of' has
    no sign and is at most 100.
    """
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 15, "amount_cur": 200},
        {"group": "g1", "channel": "cb", "amount_base": 50, "amount_cur": 55},
        {"group": "g2", "channel": "ca", "amount_base": 40, "amount_cur": 120},
        {"group": "g2", "channel": "cb", "amount_base": 80, "amount_cur": 45},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    matches = _find(rec, "main", "group", "g1", "channel", "ca")
    assert matches
    assert matches[0]["shares"]["cross"] is not None
    for text in _conclusion_texts(root, rec):
        assert "交叉份额" not in text
        assert "cross share" not in text
        if "组合落点" in text:
            assert "占全部交叉格变动" in text
            assert "占总变化" in text
        if "Combination landing" in text:
            assert "share of all cross movement" in text
            assert "share of the total change" in text
        bad = []
        for match in _SHARE_PERCENT.finditer(text):
            if match.group(1) or float(match.group(2)) > 100:
                bad.append(match.group(0))
        assert bad == []


def _conclusion_surfaces(root, rec) -> list[str]:
    """Markdown conclusion and the HTML conclusion lines, in both languages."""
    from aib import report
    from aib.reportpage import Nums, _three_lines

    ws = Workspace(root)
    texts = []
    for lang, heading in (("zh", "结论"), ("en", "Conclusion")):
        texts.append(c4.section(report.render(ws, rec, lang=lang), heading))
        lines = _three_lines(ws, rec, lang, Nums(lang=lang, state=rec))
        plain = "\n".join(
            re.sub(r"<[^>]+>", "", x).replace("\x00", "")
            for x in lines["where"] + lines["clues"])
        texts.append(plain)
    return texts


def _group_move(result, pred) -> tuple[float, float, list[str]]:
    """Signed sum, unsigned share of this cut's absolute movement, names by |delta|."""
    segs = list(result.get("segments") or [])
    total = sum(abs(s.get("delta") or 0.0) for s in segs)
    chosen = [s for s in segs if pred(s)]
    delta = sum(s.get("delta") or 0.0 for s in chosen)
    share = sum(abs(s.get("delta") or 0.0) for s in chosen) / total
    names = [s["key"] for s in sorted(chosen, key=lambda s: (-abs(s.get("delta") or 0.0), str(s.get("key"))))]
    return delta, share, names


def _assert_no_general_change_fight(text: str) -> None:
    assert "这是普遍变化" not in text
    assert "不硬造主因" not in text
    assert "general change" not in text.lower()
    assert "region这一刀" not in text
    assert "the cut by region" not in text


def test_exit_mass_conclusion_names_the_zero_group_and_drops_general_change(tmp_path):
    """A zero group large enough to strip is named, and the conclusion does not call the cut general.

    The full cut is still a general change. The ongoing values have one finding,
    and that finding is the combination's main. The conclusion must not say this
    is a general change or rule the cut out as spread, and it must say how many
    values went to zero, which ones, their combined change, and their share of
    this cut.
    """
    from aib.report import fmt, pct

    cells = [
        {"region": "focus", "channel": "ca", "amount_base": 38, "amount_cur": 98},
        {"region": "focus", "channel": "cb", "amount_base": 32, "amount_cur": 52},
        {"region": "peer", "channel": "cb", "amount_base": 200, "amount_cur": 260},
        {"region": "peer2", "channel": "cb", "amount_base": 200, "amount_cur": 270},
        {"region": "gone1", "channel": "cb", "amount_base": 30, "amount_cur": 0},
        {"region": "gone2", "channel": "cb", "amount_base": 20, "amount_cur": 0},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "region", {})
    assert judge_cut(marginal, ws, dimension="region")["kind"] == "general_change"
    delta, share, names = _group_move(
        marginal, lambda s: (s.get("base") or 0) > 0 and (s.get("cur") or 0) == 0)
    assert share >= 0.15
    assert names == ["gone1", "gone2"]
    assert _find(rec, "main", "region", "focus", "channel", "ca")
    groups = [g for g in (rec.get("narrative") or {}).get("structural_groups") or [] if g.get("kind") == "exit"]
    assert len(groups) == 1
    assert groups[0]["count"] == 2
    assert groups[0]["keys"] == names
    assert groups[0]["delta"] == pytest.approx(delta)
    assert groups[0]["share"] == pytest.approx(share)
    assert groups[0]["dimension"] == "region"
    unit = ws.metrics["amount"].get("unit")
    zh = f"另有 2 项本期归零（gone1，gone2），合计 {fmt(delta, unit, True)}，占本刀变动 {pct(share, False)}。"
    en = (f"Also, 2 items went to zero this period (gone1, gone2), together {fmt(delta, unit, True)}, "
          f"share of this cut movement {pct(share, False)}.")
    for text in _conclusion_surfaces(root, rec):
        _assert_no_general_change_fight(text)
        if "组合落点" in text or "另有" in text:
            assert zh in text
            assert "来自主因" in text
        if "Combination landing" in text or "went to zero" in text:
            assert en in text
            assert "the main cause" in text
        bad = [m.group(0) for m in _SHARE_PERCENT.finditer(text) if m.group(1) or float(m.group(2)) > 100]
        assert bad == []


def test_entrant_mass_conclusion_names_the_new_group_and_drops_general_change(tmp_path):
    """A new group large enough to strip is named, and the conclusion does not call the cut general."""
    from aib.report import fmt, pct

    cells = [
        {"region": "focus", "channel": "ca", "amount_base": 38, "amount_cur": 98},
        {"region": "focus", "channel": "cb", "amount_base": 32, "amount_cur": 52},
        {"region": "peer", "channel": "cb", "amount_base": 200, "amount_cur": 260},
        {"region": "peer2", "channel": "cb", "amount_base": 200, "amount_cur": 270},
        {"region": "new1", "channel": "cb", "amount_base": 0, "amount_cur": 30},
        {"region": "new2", "channel": "cb", "amount_base": 0, "amount_cur": 20},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "region", {})
    assert judge_cut(marginal, ws, dimension="region")["kind"] == "general_change"
    delta, share, names = _group_move(
        marginal, lambda s: (s.get("base") or 0) == 0 and (s.get("cur") or 0) > 0)
    assert share >= 0.15
    assert names == ["new1", "new2"]
    assert _find(rec, "main", "region", "focus", "channel", "ca")
    groups = [g for g in (rec.get("narrative") or {}).get("structural_groups") or [] if g.get("kind") == "entrant"]
    assert len(groups) == 1
    assert groups[0]["count"] == 2
    assert groups[0]["keys"] == names
    assert groups[0]["delta"] == pytest.approx(delta)
    assert groups[0]["share"] == pytest.approx(share)
    unit = ws.metrics["amount"].get("unit")
    zh = f"另有 2 项本期新进（new1，new2），合计 {fmt(delta, unit, True)}，占本刀变动 {pct(share, False)}。"
    en = (f"Also, 2 items entered this period (new1, new2), together {fmt(delta, unit, True)}, "
          f"share of this cut movement {pct(share, False)}.")
    for text in _conclusion_surfaces(root, rec):
        _assert_no_general_change_fight(text)
        if "组合落点" in text or "另有" in text:
            assert zh in text
            assert "来自主因" in text
        if "Combination landing" in text or "entered this period" in text:
            assert en in text
            assert "the main cause" in text


def test_small_exit_tail_stays_general_change_without_a_structure_line(tmp_path):
    """Values that go to zero and together stay under 15% do not get a structure line.

    The cut stays a general change.
    """
    cells = [
        {"region": "focus", "channel": "ca", "amount_base": 38, "amount_cur": 98},
        {"region": "focus", "channel": "cb", "amount_base": 32, "amount_cur": 52},
        {"region": "peer", "channel": "cb", "amount_base": 200, "amount_cur": 260},
        {"region": "peer2", "channel": "cb", "amount_base": 200, "amount_cur": 270},
        {"region": "gone1", "channel": "cb", "amount_base": 16, "amount_cur": 0},
        {"region": "gone2", "channel": "cb", "amount_base": 12, "amount_cur": 0},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    ws, base, cur = _ws(root)
    marginal = _cut(ws, base, cur, "region", {})
    assert judge_cut(marginal, ws, dimension="region")["kind"] == "general_change"
    assert _abs_share_of(marginal, lambda s: (s.get("base") or 0) > 0 and (s.get("cur") or 0) == 0) < 0.15
    assert (rec.get("narrative") or {}).get("general_change") is True
    assert ((rec.get("narrative") or {}).get("structural_groups") or []) == []
    saw_zh = saw_en = False
    for text in _conclusion_surfaces(root, rec):
        assert "本期归零" not in text
        assert "went to zero this period" not in text
        if "这是普遍变化" in text:
            saw_zh = True
        if "general change" in text.lower():
            saw_en = True
    assert saw_zh and saw_en
