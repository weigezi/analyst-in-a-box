"""P5 display fixes: cut verdicts, skipped auxiliary tables, combination shares.

Synthetic shop orders only: amount, region, channel, alias. No computed value
is changed here; the tests read what the report already stored.
"""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import report
from aib.explain import World
from aib.reportpage import render as render_page
from aib.workspace import Workspace

SPREAD_DOM_ZH = "**主导判断**：分散"
SPREAD_DOM_EN = "**What led**: spread"
DRILL_ZH = "单点集中，往下钻"
DRILL_EN = "Single point; drilling into"
SINGLE_ZH = "单点集中："
SINGLE_EN = "Single point:"
GENERAL_ZH = "**主导判断**：普遍变化"
GENERAL_EN = "**What led**: general change"
CROSS_ZH = "占全部交叉格变动"
CROSS_EN = "share of all cross movement"


def _repeat_rows(cells: list[dict], copies: int = 20) -> pd.DataFrame:
    rows = []
    for cell in cells:
        dims = {k: v for k, v in cell.items() if k not in ("amount_base", "amount_cur")}
        for _ in range(copies):
            rows.append({**dims, "order_date": "2026-09-03", "amount": cell["amount_base"] / copies})
            rows.append({**dims, "order_date": "2026-10-03", "amount": cell["amount_cur"] / copies})
    return pd.DataFrame(rows)


def _shop_ws(root: Path, df: pd.DataFrame, *, dims=None, drill=False) -> Path:
    tables = c4.DRILL if drill else None
    return c4.write_ws(root, df, dims=dims, tables=tables)


def _headings(body: str) -> list[str]:
    return [line for line in body.splitlines() if line.startswith("### ")]


def _combo_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if "组合落点" in line or "Combination landing" in line]


def _plain(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html).replace("\x00", "")


def _named_spread_run(tmp_path):
    cells = [
        {"region": "focus", "channel": "ca", "amount_base": 38, "amount_cur": 98},
        {"region": "focus", "channel": "cb", "amount_base": 32, "amount_cur": 52},
        {"region": "peer", "channel": "cb", "amount_base": 200, "amount_cur": 260},
        {"region": "peer2", "channel": "cb", "amount_base": 200, "amount_cur": 270},
        {"region": "gone1", "channel": "cb", "amount_base": 30, "amount_cur": 0},
        {"region": "gone2", "channel": "cb", "amount_base": 20, "amount_cur": 0},
    ]
    root = _shop_ws(tmp_path / "ws", _repeat_rows(cells))
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    return root, rec


def _pure_spread_run(tmp_path):
    cells = [
        {"region": "north", "channel": "ca", "amount_base": 100, "amount_cur": 110},
        {"region": "south", "channel": "cb", "amount_base": 100, "amount_cur": 112},
        {"region": "east", "channel": "ca", "amount_base": 100, "amount_cur": 108},
        {"region": "west", "channel": "cb", "amount_base": 100, "amount_cur": 111},
    ]
    root = _shop_ws(tmp_path / "ws", _repeat_rows(cells, copies=40))
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    return root, rec


def _general_change_drill_run(tmp_path):
    cells = [
        {"region": "north", "channel": "ca", "amount_base": 100, "amount_cur": 140},
        {"region": "south", "channel": "cb", "amount_base": 100, "amount_cur": 138},
        {"region": "east", "channel": "ca", "amount_base": 100, "amount_cur": 142},
        {"region": "west", "channel": "cb", "amount_base": 100, "amount_cur": 139},
    ]
    root = _shop_ws(tmp_path / "ws", c4.pair(cells), drill=True)
    rec = c4.run_at(root, max_depth=1, dimensions=["region"])
    return root, rec


def _single_point_run(tmp_path):
    cells = [
        {"region": "focus", "channel": "ca", "amount_base": 100, "amount_cur": 180},
        {"region": "peer", "channel": "cb", "amount_base": 80, "amount_cur": 90},
    ]
    root = _shop_ws(tmp_path / "ws", c4.pair(cells), drill=True)
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    return root, rec


def _decline_combo_run(tmp_path):
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 200, "amount_cur": 15},
        {"group": "g1", "channel": "cb", "amount_base": 55, "amount_cur": 50},
        {"group": "g2", "channel": "ca", "amount_base": 120, "amount_cur": 40},
        {"group": "g2", "channel": "cb", "amount_base": 45, "amount_cur": 80},
    ]
    root = _shop_ws(tmp_path / "ws", c4.pair(cells), drill=True)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    return root, rec


def _rise_combo_run(tmp_path):
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 15, "amount_cur": 200},
        {"group": "g1", "channel": "cb", "amount_base": 50, "amount_cur": 55},
        {"group": "g2", "channel": "ca", "amount_base": 40, "amount_cur": 120},
        {"group": "g2", "channel": "cb", "amount_base": 80, "amount_cur": 45},
    ]
    root = _shop_ws(tmp_path / "ws", c4.pair(cells), drill=True)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    return root, rec


def _synonym_frame() -> pd.DataFrame:
    cells = []
    for noise in ("n1", "n2", "n3"):
        cells.extend([
            {"noise": noise, "region": "r1", "alias": "r1", "channel": "online",
             "shop": "alpha", "amount_base": 5, "amount_cur": 60},
            {"noise": noise, "region": "r1", "alias": "r1", "channel": "store",
             "shop": "alpha", "amount_base": 20, "amount_cur": 22},
            {"noise": noise, "region": "r2", "alias": "r2", "channel": "online",
             "shop": "beta", "amount_base": 20, "amount_cur": 22},
            {"noise": noise, "region": "r2", "alias": "r2", "channel": "store",
             "shop": "beta", "amount_base": 20, "amount_cur": 21},
            {"noise": noise, "region": "r1", "alias": "r1", "channel": "online",
             "shop": "gamma", "amount_base": 8, "amount_cur": 9},
            {"noise": noise, "region": "r2", "alias": "r2", "channel": "store",
             "shop": "gamma", "amount_base": 7, "amount_cur": 8},
        ])
    return c4.pair(cells)


def _cut_template(rec) -> dict:
    cut = copy.deepcopy(rec["cuts"][0])
    cut["role"] = "combination"
    cut["decision"] = {"table": "combination", "row": 0, "then": {"action": "stop", "reason": "combination"},
                       "inputs": {}, "fallback": True}
    return cut


def _combo_cut(template, *, dimension, filters, landing, shares) -> dict:
    cut = copy.deepcopy(template)
    cut["dimension"] = dimension
    cut["filters"] = dict(filters)
    cut["landing"] = landing
    cut["shares"] = shares
    cut["path"] = list(filters.items())
    return cut


def _shares(of_total=0.4, cross=0.3):
    return {
        "cross": cross,
        "of_total": of_total,
        "sides": [
            {"dimension": "region", "value": "r1", "share": 0.55},
            {"dimension": "channel", "value": "online", "share": 0.62},
        ],
    }


# --- (a) cut verdict contradictions -------------------------------------------------


# --- (b) skipped auxiliary-table formula terms --------------------------------------


def _skip_entry():
    return {
        "source": "notes_rows",
        "metric": "note_metric",
        "identity": "parts",
        "missing_columns": ["region"],
        "missing_dimensions": ["region"],
        "reason": "missing_filter_column",
    }


def test_skipped_sources_are_visible_in_markdown_and_html(tmp_path):
    """Each skipped auxiliary table is named, with the metric, gap, and reason."""
    root, rec = _single_point_run(tmp_path)
    rec = copy.deepcopy(rec)
    rec["skipped_sources"] = [_skip_entry()]
    ws = Workspace(root)
    for lang in ("zh", "en"):
        md = report.render(ws, rec, lang)
        page = _plain(render_page(ws, rec, lang))
        for surface in (md, page):
            assert "notes_rows" in surface
            assert "note_metric" in surface
            assert "parts" in surface
            assert "region" in surface
            if lang == "zh":
                assert "辅助" in surface or "跳过" in surface
                assert "没有当成 0" in surface or "不当成 0" in surface or "不是 0" in surface
            else:
                low = surface.lower()
                assert "skip" in low or "left out" in low or "auxiliary" in low
                assert "not treated as 0" in low or "not as 0" in low or "not read as 0" in low


def test_empty_skipped_sources_render_no_skip_notice(tmp_path):
    """An empty or absent skipped_sources list adds no skip notice."""
    root, rec = _single_point_run(tmp_path)
    ws = Workspace(root)
    for skipped in ([], None):
        rec2 = copy.deepcopy(rec)
        if skipped is None:
            rec2.pop("skipped_sources", None)
        else:
            rec2["skipped_sources"] = skipped
        for lang in ("zh", "en"):
            md = report.render(ws, rec2, lang)
            page = _plain(render_page(ws, rec2, lang))
            for surface in (md, page):
                assert "notes_rows" not in surface
                assert "missing_filter_column" not in surface
                if lang == "zh":
                    assert "跳过的辅助表" not in surface
                else:
                    assert "Skipped auxiliary" not in surface


# --- (c) combination share sign, cross=None, synonym-column body dedupe -------------


def test_decline_combination_sides_are_unsigned_and_name_the_denominator(tmp_path):
    """A decline must not print an unsigned side share with a plus sign."""
    root, rec = _decline_combo_run(tmp_path)
    ws, world = Workspace(root), World(Workspace(root))
    combos = (rec.get("narrative") or {}).get("combinations") or []
    assert combos
    shares = {
        "sides": [
            {"dimension": "group", "value": "g1", "share": 0.969},
            {"dimension": "channel", "value": "ca", "share": 0.812},
        ]
    }
    for lang in ("zh", "en"):
        text = report.combination_sides_text(ws, world, shares, lang)
        assert "+96.9%" not in text
        assert "+81.2%" not in text
        assert "96.9%" in text
        assert "81.2%" in text
        if lang == "zh":
            assert "占" in text
        else:
            assert "share of" in text.lower()
        md = report.render(ws, rec, lang)
        page = _plain(render_page(ws, rec, lang))
        for surface in (md, page):
            for line in _combo_lines(surface) or [surface]:
                if "组合落点" in line or "Combination landing" in line:
                    assert "+96.9%" not in line
                    # Side shares on a real decline landing stay unsigned.
                    sides = combos[0]["shares"]["sides"]
                    for side in sides:
                        signed = report.pct(side["share"])
                        unsigned = report.pct(side["share"], signed=False)
                        if signed != unsigned:
                            assert signed not in line
                            assert unsigned in line


def test_cross_none_omits_the_cross_cell_share_clause(tmp_path):
    """When the joint cross share is missing, the cross-cell clause is left out."""
    root, rec = _rise_combo_run(tmp_path)
    rec = copy.deepcopy(rec)
    assert rec["narrative"]["combinations"]
    rec["narrative"]["combinations"][0]["shares"]["cross"] = None
    ws = Workspace(root)
    zh = report.render(ws, rec, "zh")
    en = report.render(ws, rec, "en")
    zh_page = _plain(render_page(ws, rec, "zh"))
    en_page = _plain(render_page(ws, rec, "en"))
    for surface in (zh, zh_page):
        lines = _combo_lines(surface)
        assert lines
        for line in lines:
            assert CROSS_ZH not in line
            assert "占总变化" in line
    for surface in (en, en_page):
        lines = _combo_lines(surface)
        assert lines
        for line in lines:
            assert CROSS_EN not in line
            assert "share of the total change" in line


def test_numeric_cross_still_prints_the_cross_cell_share_clause(tmp_path):
    """A computed cross share still names the cross-cell denominator."""
    root, rec = _rise_combo_run(tmp_path)
    assert rec["narrative"]["combinations"][0]["shares"]["cross"] is not None
    ws = Workspace(root)
    zh = report.render(ws, rec, "zh")
    en = report.render(ws, rec, "en")
    assert CROSS_ZH in zh
    assert CROSS_EN in en
    assert CROSS_ZH in _plain(render_page(ws, rec, "zh"))
    assert CROSS_EN in _plain(render_page(ws, rec, "en"))


def test_combination_row_ids_merge_question_filters(tmp_path):
    """Row ids use the question filters together with the combination filters."""
    root = _shop_ws(tmp_path / "ws", _synonym_frame(), dims=["noise", "region", "alias", "channel", "shop"])
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    rec = copy.deepcopy(rec)
    rec["filters"] = {"shop": "alpha"}
    rec["base"] = list(c4.BASE)
    rec["current"] = list(c4.CUR)
    combo = {
        "landing": {"dimensions": ["region", "channel"], "values": ["r1", "online"], "from": "main"},
        "shares": _shares(),
        "filters": {"region": "r1"},
    }
    ws = Workspace(root)
    rows = report._combination_row_ids(ws, rec, combo)
    assert rows
    frame = pd.read_csv(root / "data.csv")
    expected = frame.index[
        (frame["shop"].astype(str) == "alpha")
        & (frame["region"].astype(str) == "r1")
        & (frame["channel"].astype(str) == "online")
        & (frame["order_date"].isin(["2026-09-03", "2026-10-03"]))
    ]
    assert set(rows) == set(expected.tolist())
    unfiltered = report._combination_row_ids(ws, {**rec, "filters": {}}, combo)
    assert set(rows) < set(unfiltered)


def _combinations_copied_from_cuts(rec) -> list[dict]:
    """Copy landing, shares and filters already stored on cuts. Do not judge them."""
    found = []
    seen = set()

    def add(landing, shares, filters=None):
        if not isinstance(landing, dict) or not isinstance(shares, dict):
            return
        kept_filters = dict(filters or {})
        key = (frozenset(zip(landing.get("dimensions") or [], landing.get("values") or [])),
               frozenset(kept_filters.items()))
        if not key[0] or key in seen:
            return
        seen.add(key)
        found.append({"landing": landing, "shares": shares, "filters": kept_filters})

    for cut in rec.get("cuts") or []:
        if cut.get("role") == "combination":
            add(cut.get("landing"), cut.get("shares"), cut.get("filters"))
        nested = cut.get("combination")
        if isinstance(nested, dict):
            add(nested.get("landing"), nested.get("shares"), nested.get("filters") or cut.get("filters"))
        for extra in cut.get("combinations") or []:
            if isinstance(extra, dict):
                add(extra.get("landing"), extra.get("shares"), extra.get("filters") or cut.get("filters"))
    return found


def _body_with_combo_cuts(tmp_path, cuts_builder, *, question_filters=None):
    root = _shop_ws(tmp_path / "ws", _synonym_frame(), dims=["noise", "region", "alias", "channel", "shop"])
    rec = c4.run_at(root, max_depth=1, dimensions=["noise"])
    rec = copy.deepcopy(rec)
    rec["cuts"] = [c for c in rec["cuts"] if c.get("role") != "combination"]
    rec["cuts"].extend(cuts_builder(rec))
    if question_filters is not None:
        rec["filters"] = dict(question_filters)
    rec["narrative"] = rec.get("narrative") or {}
    rec["narrative"]["combinations"] = _combinations_copied_from_cuts(rec)
    ws = Workspace(root)
    bodies = {}
    for lang, heading in (("zh", "拆解"), ("en", "Breakdown")):
        bodies[lang] = c4.section(report.render(ws, rec, lang), heading)
    return rec, bodies
