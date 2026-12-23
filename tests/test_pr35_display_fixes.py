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

from aib import narrative, report
from aib.explain import World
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


def test_named_spread_cut_does_not_print_spread_dominance(tmp_path):
    """A named spread cut must not still say the change was spread."""
    root, rec = _named_spread_run(tmp_path)
    cut = rec["cuts"][0]
    assert cut["decision"]["then"]["reason"] == "spread_or_noise"
    assert report._spread_cut_is_named(rec, cut.get("dimension"), cut.get("filters"))
    ws, world = Workspace(root), World(Workspace(root))
    assert report._dominance(ws, world, cut, "zh") == report.T["zh"]["dom_spread"]
    for lang, marker in (("zh", SPREAD_DOM_ZH), ("en", SPREAD_DOM_EN)):
        verdict = "\n".join(report._cut_verdict(ws, world, rec, cut, lang))
        body = c4.section(report.render(ws, rec, lang), "拆解" if lang == "zh" else "Breakdown")
        assert marker not in verdict
        assert marker not in body


def test_pure_spread_cut_still_prints_spread_dominance(tmp_path):
    """A cut that is only spread, with no named cause, still says so."""
    root, rec = _pure_spread_run(tmp_path)
    cut = rec["cuts"][0]
    assert cut["decision"]["then"]["reason"] == "spread_or_noise"
    assert not report._spread_cut_is_named(rec, cut.get("dimension"), cut.get("filters"))
    ws, world = Workspace(root), World(Workspace(root))
    for lang, stop in (("zh", report.T["zh"]["spread"]), ("en", report.T["en"]["spread"])):
        verdict = "\n".join(report._cut_verdict(ws, world, rec, cut, lang))
        body = c4.section(report.render(ws, rec, lang), "拆解" if lang == "zh" else "Breakdown")
        assert stop in verdict
        assert stop in body
        # A named-cause hide must not swallow a cut that really is only spread.
        assert DRILL_ZH not in verdict and DRILL_EN not in verdict


def test_general_change_drill_does_not_print_single_point_lead(tmp_path):
    """general_change must not sit next to a single-point drill lead on the same cut."""
    root, rec = _general_change_drill_run(tmp_path)
    cut = rec["cuts"][0]
    assert cut["decision"]["then"]["action"] == "drill"
    assert (rec.get("narrative") or {}).get("general_change") is True
    ws, world = Workspace(root), World(Workspace(root))
    for lang, drill, general in (
        ("zh", DRILL_ZH, GENERAL_ZH),
        ("en", DRILL_EN, GENERAL_EN),
    ):
        verdict = "\n".join(report._cut_verdict(ws, world, rec, cut, lang))
        body = c4.section(report.render(ws, rec, lang), "拆解" if lang == "zh" else "Breakdown")
        assert drill not in verdict
        assert drill not in body
        assert general in verdict
        assert SINGLE_ZH not in verdict and SINGLE_EN not in verdict


def test_normal_single_point_cut_still_prints_drill_lead(tmp_path):
    """A real single-point cut with general_change false still leads with the drill."""
    root, rec = _single_point_run(tmp_path)
    cut = rec["cuts"][0]
    assert cut["decision"]["then"]["action"] == "drill"
    assert not (rec.get("narrative") or {}).get("general_change")
    ws, world = Workspace(root), World(Workspace(root))
    for lang, drill in (("zh", DRILL_ZH), ("en", DRILL_EN)):
        verdict = "\n".join(report._cut_verdict(ws, world, rec, cut, lang))
        body = c4.section(report.render(ws, rec, lang), "拆解" if lang == "zh" else "Breakdown")
        assert drill in verdict
        assert drill in body
        assert GENERAL_ZH not in verdict and GENERAL_EN not in verdict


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


def test_skipped_sources_are_visible_in_markdown(tmp_path):
    """Each skipped auxiliary table is named, with the metric, gap, and reason."""
    root, rec = _single_point_run(tmp_path)
    rec = copy.deepcopy(rec)
    rec["skipped_sources"] = [_skip_entry()]
    ws = Workspace(root)
    for lang in ("zh", "en"):
        md = report.render(ws, rec, lang)
        for surface in (md,):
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
            for surface in (md,):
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
        for surface in (md,):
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
    for surface in (zh,):
        lines = _combo_lines(surface)
        assert lines
        for line in lines:
            assert CROSS_ZH not in line
            assert "占总变化" in line
    for surface in (en,):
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


def test_recorded_combinations_keep_filters(tmp_path):
    """Narrative copies keep the filters stored on each combination."""
    root, rec = _rise_combo_run(tmp_path)
    stored = []
    for cut in rec["cuts"]:
        if cut.get("role") == "combination":
            stored.append(cut)
        nested = cut.get("combination")
        if isinstance(nested, dict):
            stored.append(nested)
        stored.extend(x for x in (cut.get("combinations") or []) if isinstance(x, dict))
    assert stored
    recorded = narrative._recorded_combinations(rec)
    assert recorded
    assert all(isinstance(row.get("filters"), dict) for row in recorded)
    stored_filters = [dict(row.get("filters") or {}) for row in stored]
    recorded_filters = [dict(row.get("filters") or {}) for row in recorded]
    assert any(item for item in stored_filters)
    assert recorded_filters
    assert any(item in stored_filters for item in recorded_filters)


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


def _body_with_combo_cuts(tmp_path, cuts_builder, *, question_filters=None):
    root = _shop_ws(tmp_path / "ws", _synonym_frame(), dims=["noise", "region", "alias", "channel", "shop"])
    rec = c4.run_at(root, max_depth=1, dimensions=["noise"])
    rec = copy.deepcopy(rec)
    rec["cuts"] = [c for c in rec["cuts"] if c.get("role") != "combination"]
    rec["cuts"].extend(cuts_builder(rec))
    if question_filters is not None:
        rec["filters"] = dict(question_filters)
    rec["narrative"] = rec.get("narrative") or {}
    rec["narrative"]["combinations"] = narrative._recorded_combinations(rec)
    ws = Workspace(root)
    bodies = {}
    for lang, heading in (("zh", "拆解"), ("en", "Breakdown")):
        bodies[lang] = c4.section(report.render(ws, rec, lang), heading)
    return rec, bodies


def test_synonym_combination_cuts_are_not_duplicated_in_the_breakdown(tmp_path):
    """Two synonym-column combination cuts that hit the same rows render one table."""
    def build(rec):
        template = _cut_template(rec)
        landing_region = {"dimensions": ["region", "channel"], "values": ["r1", "online"], "from": "main"}
        landing_alias = {"dimensions": ["alias", "channel"], "values": ["r1", "online"], "from": "main"}
        shares = _shares()
        return [
            _combo_cut(template, dimension="channel", filters={"region": "r1"},
                       landing=landing_region, shares=shares),
            _combo_cut(template, dimension="channel", filters={"alias": "r1"},
                       landing=landing_alias, shares=shares),
        ]

    rec, bodies = _body_with_combo_cuts(tmp_path, build)
    combo_cuts = [c for c in rec["cuts"] if c.get("role") == "combination"]
    assert len(combo_cuts) == 2
    for lang in ("zh", "en"):
        heads = _headings(bodies[lang])
        combo_heads = [h for h in heads if "region=r1" in h or "alias=r1" in h]
        assert len(combo_heads) == 1, heads


def test_synonym_combination_cuts_under_question_filters_are_deduped(tmp_path):
    """Question-level filters still collapse synonym combination tables."""
    def build(rec):
        template = _cut_template(rec)
        landing_region = {"dimensions": ["region", "channel"], "values": ["r1", "online"], "from": "main"}
        landing_alias = {"dimensions": ["alias", "channel"], "values": ["r1", "online"], "from": "main"}
        shares = _shares()
        return [
            _combo_cut(template, dimension="channel", filters={"region": "r1"},
                       landing=landing_region, shares=shares),
            _combo_cut(template, dimension="channel", filters={"alias": "r1"},
                       landing=landing_alias, shares=shares),
        ]

    rec, bodies = _body_with_combo_cuts(tmp_path, build, question_filters={"shop": "alpha"})
    assert sum(1 for c in rec["cuts"] if c.get("role") == "combination") == 2
    for lang in ("zh", "en"):
        heads = _headings(bodies[lang])
        combo_heads = [h for h in heads if "region=r1" in h or "alias=r1" in h]
        assert len(combo_heads) == 1, heads


def test_non_synonym_combination_cuts_with_different_rows_are_both_kept(tmp_path):
    """Two combinations whose rows differ stay two tables."""
    def build(rec):
        template = _cut_template(rec)
        shares = _shares()
        return [
            _combo_cut(
                template, dimension="channel", filters={"region": "r1"},
                landing={"dimensions": ["region", "channel"], "values": ["r1", "online"], "from": "main"},
                shares=shares,
            ),
            _combo_cut(
                template, dimension="channel", filters={"shop": "beta"},
                landing={"dimensions": ["shop", "channel"], "values": ["beta", "store"], "from": "secondary"},
                shares=_shares(of_total=0.2, cross=0.15),
            ),
        ]

    rec, bodies = _body_with_combo_cuts(tmp_path, build)
    assert sum(1 for c in rec["cuts"] if c.get("role") == "combination") == 2
    for lang in ("zh", "en"):
        heads = _headings(bodies[lang])
        assert any("region=r1" in h for h in heads), heads
        assert any("shop=beta" in h for h in heads), heads


def test_same_landing_under_different_filters_is_not_deduped(tmp_path):
    """The same dimension pair under two block filters stays two tables."""
    def build(rec):
        template = _cut_template(rec)
        landing = {"dimensions": ["region", "channel"], "values": ["r1", "online"], "from": "main"}
        return [
            _combo_cut(template, dimension="channel", filters={"shop": "alpha", "region": "r1"},
                       landing=landing, shares=_shares()),
            _combo_cut(template, dimension="channel", filters={"shop": "gamma", "region": "r1"},
                       landing=landing, shares=_shares(of_total=0.1, cross=0.08)),
        ]

    rec, bodies = _body_with_combo_cuts(tmp_path, build)
    assert sum(1 for c in rec["cuts"] if c.get("role") == "combination") == 2
    for lang in ("zh", "en"):
        heads = _headings(bodies[lang])
        assert any("shop=alpha" in h for h in heads), heads
        assert any("shop=gamma" in h for h in heads), heads


# ======================================================================================
# Neutral replacements (display only). Fictional rows. The layout tools lay out what they
# are given: nothing is added, hidden, de-duplicated, re-signed or rewritten.
# ======================================================================================

from aib.report import pct, render_report_md  # noqa: E402,F811

_VERDICT_WORDS = ("主导判断", "What led", "单点集中", "Single point", "普遍变化", "general change")


def _render(sections, checks=None, lang="zh"):
    return render_report_md(sections, title="T", checks=checks, lang=lang)


def _md(sections, checks=None, lang="zh"):
    out = _render(sections, checks, lang)
    assert out["missing_columns"] == []
    return out["markdown"]


def test_neutral_a_sentence_next_to_a_named_cause_is_not_suppressed():
    """Successor of test_named_spread_cut_does_not_print_spread_dominance."""
    body = "The change is spread over many cells. Cell focus=ca is named as the cause."
    for lang in ("zh", "en"):
        assert body in _md([{"title": "Breakdown", "body_md": body}], lang=lang)


def test_neutral_layout_adds_no_dominance_line_of_its_own():
    """Successor of test_pure_spread_cut_still_prints_spread_dominance."""
    open_check = {"check": "parts_add_up", "got": 97.5, "want": 100.0, "gap": -2.5, "closed": False}
    for lang in ("zh", "en"):
        for checks in (None, [open_check]):
            md = _md([{"title": "Breakdown", "body_md": "Four regions moved by about the same amount."}], checks, lang)
            for word in _VERDICT_WORDS + ("数据存疑", "Data in doubt"):
                assert word.lower() not in md.lower()


def test_neutral_two_statements_in_one_body_both_stay():
    """Successor of test_general_change_drill_does_not_print_single_point_lead."""
    body = "Every region rose.\n\nRegion north rose most."
    md = _md([{"title": "Breakdown", "body_md": body}])
    assert "Every region rose." in md and "Region north rose most." in md
    assert md.index("Every region rose.") < md.index("Region north rose most.")


def test_neutral_bold_markers_and_special_characters_pass_through_untouched():
    """Successor of test_normal_single_point_cut_still_prints_drill_lead."""
    body = "**Lead**: focus & peer <2> \"quoted\" 100% \u2212 5.0"
    chart = {"alt": "focus vs peer", "path": "charts/a b.svg"}
    md = _md([{"title": "Breakdown", "body_md": body, "charts": [chart]}])
    assert body in md
    assert "![focus vs peer](charts/a b.svg)" in md


def test_neutral_every_row_of_a_table_naming_sources_is_printed():
    """Successor of test_skipped_sources_are_visible_in_markdown."""
    rows = [["notes_rows", "note_metric", "parts", "region"], ["other_rows", "m2", "split", "channel"]]
    table = {"headers": ["source", "metric", "identity", "column"], "rows": rows}
    for lang in ("zh", "en"):
        md = _md([{"title": "Sources", "body_md": "b", "tables": [table]}], lang=lang)
        for row in rows:
            assert "| " + " | ".join(row) + " |" in md


def test_neutral_empty_or_absent_tables_add_no_lines():
    """Successor of test_empty_skipped_sources_render_no_skip_notice."""
    plain = _md([{"title": "S", "body_md": "b"}])
    assert _md([{"title": "S", "body_md": "b", "tables": []}]) == plain
    assert _md([{"title": "S", "body_md": "b", "charts": []}]) == plain
    assert _md([{"title": "S", "body_md": "b", "tables": None}]) == plain
    assert "|" not in plain


def test_neutral_share_text_given_without_a_sign_gets_no_plus():
    """Successor of test_decline_combination_sides_are_unsigned_and_name_the_denominator."""
    body = "sides 96.9% and 81.2%"
    for lang in ("zh", "en"):
        md = _md([{"title": "Landing", "body_md": body}], lang=lang)
        assert body in md
        assert "+96.9%" not in md and "+81.2%" not in md
    assert pct(0.969, signed=False) == "96.9%"
    assert pct(0.969) == "+96.9%"
    assert pct(-0.969, signed=False) == "\u221296.9%"


def test_neutral_a_missing_value_in_a_check_shows_a_dash_and_no_extra_clause():
    """Successor of test_cross_none_omits_the_cross_cell_share_clause."""
    check = {"check": "cross_share", "got": None, "want": 0.3, "gap": None, "closed": False}
    for lang in ("zh", "en"):
        lines = [x for x in _md([{"title": "S", "body_md": "b"}], [check], lang).splitlines() if x.startswith("- ")]
        assert lines == ["- cross_share: got=\u2014; want=0.3; gap=\u2014; closed=False"]


def test_neutral_a_number_in_a_check_is_shown_as_given_not_rounded():
    """Successor of test_numeric_cross_still_prints_the_cross_cell_share_clause."""
    check = {"check": "cross_share", "got": 0.30000001, "want": 0.3, "gap": 1e-08, "closed": True}
    line = [x for x in _md([{"title": "S", "body_md": "b"}], [check]).splitlines() if x.startswith("- ")][0]
    assert "got=0.30000001" in line and "want=0.3" in line and "gap=1e-08" in line and "closed=True" in line


def test_neutral_extra_check_fields_print_in_given_order_including_nested_values():
    """Successor of test_recorded_combinations_keep_filters."""
    check = {"check": "landing", "got": 1.0, "want": 1.0, "gap": 0.0, "closed": True,
             "filters": {"region": "r1"}, "note": "kept as given"}
    line = [x for x in _md([{"title": "S", "body_md": "b"}], [check]).splitlines() if x.startswith("- ")][0]
    assert line.endswith("filters={'region': 'r1'}; note=kept as given")
    assert line.index("got=") < line.index("want=") < line.index("gap=") < line.index("closed=") < line.index("filters=")


def test_neutral_every_given_table_column_and_row_is_laid_out():
    """Successor of test_combination_row_ids_merge_question_filters."""
    headers = ["row", "shop", "region", "channel", "amount"]
    rows = [[str(i), "alpha", "r1", "online", f"{i * 1.5:.1f}"] for i in range(1, 8)]
    md = _md([{"title": "Rows", "body_md": "b", "tables": [{"headers": headers, "rows": rows}]}])
    table_lines = [x for x in md.splitlines() if x.startswith("|")]
    assert len(table_lines) == 2 + len(rows)
    assert table_lines[0] == "| " + " | ".join(headers) + " |"
    for row, line in zip(rows, table_lines[2:]):
        assert line == "| " + " | ".join(row) + " |"


def test_neutral_two_identical_sections_both_stay():
    """Successor of test_synonym_combination_cuts_are_not_duplicated_in_the_breakdown."""
    section = {"title": "region=r1 x channel=online", "body_md": "same rows"}
    out = _render([dict(section), dict(section)])
    assert out["section_count"] == 2
    assert out["markdown"].count("## region=r1 x channel=online") == 2
    assert out["markdown"].count("same rows") == 2


def test_neutral_two_identical_tables_in_one_section_both_stay():
    """Successor of test_synonym_combination_cuts_under_question_filters_are_deduped."""
    table = {"headers": ["h1", "h2"], "rows": [["a", "1"], ["b", "2"]]}
    md = _md([{"title": "S", "body_md": "b", "tables": [dict(table), dict(table)]}])
    assert md.count("| h1 | h2 |") == 2
    assert md.count("| a | 1 |") == 2


def test_neutral_sections_with_different_bodies_keep_the_given_order():
    """Successor of test_non_synonym_combination_cuts_with_different_rows_are_both_kept."""
    sections = [{"title": "region=r1", "body_md": "first rows"}, {"title": "shop=beta", "body_md": "second rows"}]
    md = _md(sections)
    assert md.index("## region=r1") < md.index("first rows") < md.index("## shop=beta") < md.index("second rows")


def test_neutral_the_same_check_name_given_twice_prints_two_lines():
    """Successor of test_same_landing_under_different_filters_is_not_deduped."""
    base = {"check": "landing_share", "got": 0.4, "want": 0.4, "gap": 0.0, "closed": True}
    other = dict(base, got=0.1, want=0.1)
    lines = [x for x in _md([{"title": "S", "body_md": "b"}], [base, other]).splitlines() if x.startswith("- ")]
    assert len(lines) == 2
    assert "got=0.4;" in lines[0] and "got=0.1;" in lines[1]

