"""Conclusions write already-recorded combination landings and shares.

Reads only what cuts already stored (standalone role=combination, or a
combination record on an existing cut). Does not re-judge concentration.
Synthetic neutral amounts; empty world (no business hypothesis).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import report
from aib.report import pct
from aib.reportpage import Nums, _three_lines
from aib.workspace import Workspace


def _combo_records(rec) -> list[dict]:
    found = []
    for cut in rec["cuts"]:
        if cut.get("role") == "combination" and cut.get("landing") and cut.get("shares"):
            found.append({"landing": cut["landing"], "shares": cut["shares"]})
        nested = cut.get("combination")
        if (isinstance(nested, dict) and nested.get("role") == "combination"
                and nested.get("landing") and nested.get("shares")):
            found.append({"landing": nested["landing"], "shares": nested["shares"]})
    return found


def _strip_html(text: str) -> str:
    plain = re.sub(r"<[^>]+>", "", text)
    return plain.replace("\x00", "")


def _html_where(ws, rec, lang="zh") -> str:
    tl = _three_lines(ws, rec, lang, Nums(lang=lang, state=rec))
    return "\n".join(_strip_html(x) for x in tl["where"])


def _html_clues(ws, rec, lang="zh") -> str:
    tl = _three_lines(ws, rec, lang, Nums(lang=lang, state=rec))
    return "\n".join(_strip_html(x) for x in tl["clues"])


def _assert_landing_and_shares_in(text: str, landing: dict, shares: dict):
    dims, vals = landing["dimensions"], landing["values"]
    for dim, val in zip(dims, vals):
        assert f"{dim}={val}" in text, (dim, val, text)
    cross = pct(abs(shares["cross"]), signed=False)
    assert cross in text, (cross, text)
    for side in shares["sides"]:
        side_txt = pct(side["share"], signed=False)
        assert side_txt in text, (side, side_txt, text)
        assert f"{side['dimension']}={side['value']}" in text


def _assert_combo_in_md_and_html(root, rec, landing, shares):
    ws = Workspace(root)
    for lang, heading in (("zh", "结论"), ("en", "Conclusion")):
        md = c4.section(report.render(ws, rec, lang=lang), heading)
        _assert_landing_and_shares_in(md, landing, shares)
        where = _html_where(ws, rec, lang)
        _assert_landing_and_shares_in(where, landing, shares)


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


def _nested_frame():
    cells = [
        {"alpha": "a", "late": "m", "amount_base": 20, "amount_cur": 170},
        {"alpha": "a", "late": "n", "amount_base": 60, "amount_cur": 70},
        {"alpha": "c", "late": "p", "amount_base": 15, "amount_cur": 155},
        {"alpha": "c", "late": "q", "amount_base": 25, "amount_cur": 35},
        {"alpha": "rest", "late": "m", "amount_base": 20, "amount_cur": 28},
        {"alpha": "noise", "late": "x", "amount_base": 200, "amount_cur": 212},
    ]
    return c4.pair(cells)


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


def _one_side_frame():
    """alpha concentrates; inside alpha=a, late does not — no combination record."""
    cells = [
        {"alpha": "a", "late": "m", "amount_base": 20, "amount_cur": 120},
        {"alpha": "a", "late": "n", "amount_base": 20, "amount_cur": 100},
        {"alpha": "b", "late": "m", "amount_base": 50, "amount_cur": 55},
        {"alpha": "noise", "late": "x", "amount_base": 200, "amount_cur": 210},
    ]
    return c4.pair(cells)


def _no_combo_frame():
    cells = [
        {"alpha": "a", "amount_base": 20, "amount_cur": 200},
        {"alpha": "b", "amount_base": 100, "amount_cur": 110},
    ]
    return c4.pair(cells)


def test_standalone_combination_cut_writes_landing_and_shares(tmp_path):
    root = c4.write_ws(tmp_path / "ws", _secondary_frame(), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1)
    combos = _combo_records(rec)
    by_from = {c["landing"]["from"]: c for c in combos}
    assert set(by_from) == {"main", "secondary"}
    for origin in ("main", "secondary"):
        _assert_combo_in_md_and_html(root, rec, by_from[origin]["landing"], by_from[origin]["shares"])


def test_nested_combination_record_writes_landing_and_shares(tmp_path):
    root = c4.write_ws(tmp_path / "ws", _nested_frame(), tables=c4.DRILL)
    rec = c4.run_at(root)
    nested = [c for c in rec["cuts"] if c.get("combination")]
    assert len(nested) == 1
    record = nested[0]["combination"]
    assert record["role"] == "combination"
    assert "landing" not in nested[0]
    _assert_combo_in_md_and_html(root, rec, record["landing"], record["shares"])


def test_offset_combination_writes_landing_and_shares(tmp_path):
    root = c4.write_ws(tmp_path / "ws", _offset_frame(), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1)
    combos = _combo_records(rec)
    by_from = {c["landing"]["from"]: c for c in combos}
    assert "offset" in by_from and "main" in by_from
    for origin in ("main", "offset"):
        _assert_combo_in_md_and_html(root, rec, by_from[origin]["landing"], by_from[origin]["shares"])


def test_one_side_only_stays_single_side_not_combination(tmp_path):
    root = c4.write_ws(tmp_path / "ws", _one_side_frame(), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1)
    assert _combo_records(rec) == []
    ws = Workspace(root)
    zh = c4.section(report.render(ws, rec, lang="zh"), "结论")
    en = c4.section(report.render(ws, rec, lang="en"), "Conclusion")
    assert "组合落点" not in zh
    assert "Combination landing" not in en
    assert "alpha=a" in zh and "alpha=a" in en
    where = _html_where(ws, rec, "zh")
    assert "组合落点" not in where
    assert "alpha=a" in where


def test_no_hypothesis_writes_cell_and_marks_reason_unconfirmed(tmp_path):
    root = c4.write_ws(tmp_path / "ws", _secondary_frame(), tables=c4.DRILL)
    world = (root / "world.yaml").read_text(encoding="utf-8")
    assert "mechanisms: []" in world and "events: []" in world
    rec = c4.run_at(root, max_depth=1)
    main = next(c for c in _combo_records(rec) if c["landing"]["from"] == "main")
    ws = Workspace(root)
    zh = c4.section(report.render(ws, rec, lang="zh"), "结论")
    en = c4.section(report.render(ws, rec, lang="en"), "Conclusion")
    _assert_landing_and_shares_in(zh, main["landing"], main["shares"])
    assert "业务原因还没证实" in zh
    assert "business reason not yet confirmed" in en.lower()
    clues_zh = _html_clues(ws, rec, "zh")
    clues_en = _html_clues(ws, rec, "en")
    assert "业务原因还没证实" in clues_zh or "业务原因还没证实" in _html_where(ws, rec, "zh")
    assert "business reason not yet confirmed" in (clues_en + _html_where(ws, rec, "en")).lower()


def test_leaf_adopted_secondary_combination_still_in_conclusion(tmp_path):
    """After the drill takes a deeper leaf, narrative no longer keeps the secondary;
    the secondary combination record must still reach the conclusion."""
    root = c4.write_ws(tmp_path / "ws", _secondary_frame(), tables=c4.DRILL)
    rec = c4.run_at(root)  # default depth: leaf adopted
    assert (rec.get("narrative") or {}).get("secondary") is None
    secondary = next(c for c in _combo_records(rec) if c["landing"]["from"] == "secondary")
    assert secondary["landing"]["values"] == ["c", "p"]
    _assert_combo_in_md_and_html(root, rec, secondary["landing"], secondary["shares"])


def test_no_combination_record_keeps_prior_conclusion_shape(tmp_path):
    root = c4.write_ws(tmp_path / "ws", _no_combo_frame(), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1)
    assert _combo_records(rec) == []
    ws = Workspace(root)
    zh = c4.section(report.render(ws, rec, lang="zh"), "结论")
    en = c4.section(report.render(ws, rec, lang="en"), "Conclusion")
    assert "组合落点" not in zh
    assert "Combination landing" not in en
    assert "过线的解释格是 **alpha=a**" in zh
    assert "explanation cell that clears the gates is **alpha=a**" in en
    where = _html_where(ws, rec, "zh")
    assert "组合落点" not in where
    assert "alpha=a" in where
