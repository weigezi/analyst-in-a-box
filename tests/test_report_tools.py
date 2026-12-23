"""Card 7: report.py is a pure SVG chart tool and a pure Markdown layout tool.

Neutral fictional rows only. Each behaviour has a case that should fire and a control that should not.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET

import pytest

from aib.report import (
    pairwise_jaccard_overlap,
    render_bar_svg,
    render_daily_svg,
    render_report_md,
    render_waterfall_svg,
)

NS = "{http://www.w3.org/2000/svg}"

BLOCK_MARKERS = (
    "数据存疑",
    "Data in doubt",
    "交付前自检没通过",
    "还不是发现",
    "看不出变化",
    "no conclusion yet",
)


def _svg_texts(svg: str) -> list[str]:
    root = ET.fromstring(svg)
    return [(t.text or "") for t in root.iter(NS + "text")]


def _svg_fills(svg: str) -> list[str]:
    root = ET.fromstring(svg)
    return [r.get("fill") or "" for r in root.iter(NS + "rect")]


def _assert_only_missing(result: dict, expected: list[str]) -> None:
    assert set(result.keys()) == {"missing_columns"}
    assert result["missing_columns"] == expected


def _no_block_language(text: str) -> None:
    lowered = text.lower()
    for marker in BLOCK_MARKERS:
        assert marker.lower() not in lowered, marker


# ---- bar chart ------------------------------------------------------------------------------------

def test_bar_missing_label_returns_only_missing_columns():
    result = render_bar_svg([{"value": 3.0}], title="bars")
    _assert_only_missing(result, ["label"])


def test_bar_missing_value_returns_only_missing_columns():
    result = render_bar_svg([{"label": "alpha"}], title="bars")
    _assert_only_missing(result, ["value"])


def test_bar_does_not_guess_alias_columns():
    result = render_bar_svg([{"name": "alpha", "delta": 3.0}], title="bars")
    _assert_only_missing(result, ["label", "value"])


def test_bar_complete_rows_draw_svg_and_empty_missing_columns():
    rows = [
        {"label": "alpha", "value": 4.0, "share": 0.4},
        {"label": "beta", "value": -2.0, "share": 0.2},
    ]
    result = render_bar_svg(rows, title="parts", lang="en")
    assert result["missing_columns"] == []
    assert result["row_count"] == 2
    assert result["svg"].startswith("<svg")
    texts = "".join(_svg_texts(result["svg"]))
    assert "alpha" in texts and "beta" in texts
    assert "parts" in texts


def test_bar_uses_display_value_when_given():
    rows = [{"label": "alpha", "value": 4.0, "display_value": "four units"}]
    result = render_bar_svg(rows, title="parts")
    assert "four units" in "".join(_svg_texts(result["svg"]))


def test_bar_omits_share_when_share_is_absent():
    rows = [{"label": "alpha", "value": 4.0}]
    result = render_bar_svg(rows, title="parts")
    texts = "".join(_svg_texts(result["svg"]))
    assert "alpha" in texts
    assert "%" not in texts


def test_bar_top_k_merges_tail_and_keeps_the_sum():
    rows = [
        {"label": "a", "value": 10.0},
        {"label": "b", "value": -8.0},
        {"label": "c", "value": 3.0},
        {"label": "d", "value": 2.0},
        {"label": "e", "value": -1.0},
    ]
    result = render_bar_svg(rows, title="parts", lang="zh", top_k=2)
    assert result["missing_columns"] == []
    assert result["row_count"] == 3
    texts_list = _svg_texts(result["svg"])
    # Title, then label and value text for each drawn row, in order. The merged
    # row's value is 3 + 2 + (-1) = 4; with 10 and -8 kept, the total stays 6.
    assert texts_list == ["parts", "a", "+10.00", "b", "\u22128.00", "其余 3 项", "+4.00"]
    shown = [float(t.replace("\u2212", "-")) for t in texts_list[2::2]]
    assert sum(shown) == pytest.approx(sum(r["value"] for r in rows))


def test_bar_top_k_english_other_label():
    rows = [
        {"label": "a", "value": 5.0},
        {"label": "b", "value": 4.0},
        {"label": "c", "value": 1.0},
    ]
    result = render_bar_svg(rows, title="parts", lang="en", top_k=1)
    texts = "".join(_svg_texts(result["svg"]))
    assert "Other 2 items" in texts
    assert result["row_count"] == 2


def test_bar_without_top_k_draws_every_row():
    rows = [{"label": f"r{i}", "value": float(i + 1)} for i in range(20)]
    result = render_bar_svg(rows, title="parts", lang="zh")
    assert result["row_count"] == 20
    texts = "".join(_svg_texts(result["svg"]))
    assert "其余" not in texts
    for i in range(20):
        assert f"r{i}" in texts


def test_bar_top_k_not_applied_when_row_count_is_within_k():
    rows = [{"label": "a", "value": 2.0}, {"label": "b", "value": 1.0}]
    result = render_bar_svg(rows, title="parts", top_k=5)
    assert result["row_count"] == 2
    texts = "".join(_svg_texts(result["svg"]))
    assert "其余" not in texts
    assert "a" in texts and "b" in texts


# ---- waterfall ------------------------------------------------------------------------------------

def test_waterfall_missing_label_returns_only_missing_columns():
    result = render_waterfall_svg([{"value": 1.0}], base=10.0, current=11.0, title="wf")
    _assert_only_missing(result, ["label"])


def test_waterfall_missing_value_returns_only_missing_columns():
    result = render_waterfall_svg([{"label": "step"}], base=10.0, current=11.0, title="wf")
    _assert_only_missing(result, ["value"])


def test_waterfall_closed_steps_return_zero_diff_and_svg():
    steps = [{"label": "up", "value": 7.0}, {"label": "down", "value": -2.0}]
    result = render_waterfall_svg(steps, base=100.0, current=105.0, title="wf", lang="en")
    assert result["missing_columns"] == []
    assert result["base"] == 100.0
    assert result["current"] == 105.0
    assert result["steps_sum"] == pytest.approx(5.0)
    assert result["net_change"] == pytest.approx(5.0)
    assert result["diff"] == pytest.approx(0.0)
    assert result["svg"].startswith("<svg")
    texts = "".join(_svg_texts(result["svg"]))
    assert "up" in texts and "down" in texts


def test_waterfall_open_steps_still_draw_and_return_diff():
    steps = [{"label": "up", "value": 10.0}, {"label": "more", "value": 5.0}]
    result = render_waterfall_svg(steps, base=100.0, current=120.0, title="wf")
    assert result["missing_columns"] == []
    assert result["svg"].startswith("<svg")
    assert result["steps_sum"] == pytest.approx(15.0)
    assert result["net_change"] == pytest.approx(20.0)
    assert result["diff"] == pytest.approx(-5.0)
    _no_block_language(result["svg"])


def test_waterfall_residual_flag_changes_fill_only():
    plain = render_waterfall_svg(
        [{"label": "rest", "value": 3.0, "is_residual": False}],
        base=10.0, current=13.0, title="wf",
    )
    residual = render_waterfall_svg(
        [{"label": "rest", "value": 3.0, "is_residual": True}],
        base=10.0, current=13.0, title="wf",
    )
    assert plain["svg"] != residual["svg"]
    assert set(_svg_fills(plain["svg"])) != set(_svg_fills(residual["svg"]))
    assert "rest" in "".join(_svg_texts(plain["svg"]))
    assert "rest" in "".join(_svg_texts(residual["svg"]))


# ---- daily ----------------------------------------------------------------------------------------

def test_daily_missing_day_returns_only_missing_columns():
    result = render_daily_svg(
        [{"series": "current", "value": 1.0}],
        title="days",
    )
    _assert_only_missing(result, ["day"])


def test_daily_missing_series_returns_only_missing_columns():
    result = render_daily_svg(
        [{"day": "2026-01-01", "value": 1.0}],
        title="days",
    )
    _assert_only_missing(result, ["series"])


def test_daily_missing_value_column_returns_only_missing_columns():
    result = render_daily_svg(
        [{"day": "2026-01-01", "series": "current"}],
        title="days",
    )
    _assert_only_missing(result, ["value"])


def test_daily_null_value_is_allowed_and_counted():
    series = [
        {"day": "2026-01-01", "series": "base", "value": 10.0},
        {"day": "2026-01-01", "series": "current", "value": None},
        {"day": "2026-01-02", "series": "base", "value": 11.0},
        {"day": "2026-01-02", "series": "current", "value": 12.0},
    ]
    result = render_daily_svg(series, title="days", lang="en")
    assert result["missing_columns"] == []
    assert result["point_count"] == 4
    assert result["svg"].startswith("<svg")
    texts = "".join(_svg_texts(result["svg"]))
    assert "days" in texts


def test_daily_does_not_guess_alias_columns():
    result = render_daily_svg(
        [{"date": "2026-01-01", "kind": "current", "amount": 1.0}],
        title="days",
    )
    _assert_only_missing(result, ["day", "series", "value"])


# ---- markdown layout ------------------------------------------------------------------------------

def test_report_missing_section_title_returns_only_missing_columns():
    result = render_report_md([{"body_md": "body"}], title="Report")
    _assert_only_missing(result, ["title"])


def test_report_missing_body_md_returns_only_missing_columns():
    result = render_report_md([{"title": "One"}], title="Report")
    _assert_only_missing(result, ["body_md"])


def test_report_missing_check_returns_only_missing_columns():
    result = render_report_md(
        [{"title": "One", "body_md": "body"}],
        title="Report",
        checks=[{"got": 1.0, "want": 1.0, "gap": 0.0, "closed": True}],
    )
    _assert_only_missing(result, ["check"])


def test_report_missing_closed_returns_only_missing_columns():
    result = render_report_md(
        [{"title": "One", "body_md": "body"}],
        title="Report",
        checks=[{"check": "sum", "got": 1.0, "want": 1.0, "gap": 0.0}],
    )
    _assert_only_missing(result, ["closed"])


def test_report_unmatched_check_is_listed_without_a_block_banner():
    result = render_report_md(
        [{"title": "Findings", "body_md": "The parts are listed below."}],
        title="Report",
        checks=[{
            "check": "parts add up",
            "got": 9.0,
            "want": 10.0,
            "gap": -1.0,
            "closed": False,
        }],
        lang="en",
    )
    assert result["missing_columns"] == []
    md = result["markdown"]
    assert result["section_count"] == 1
    assert "parts add up" in md
    assert "10" in md and "9" in md
    assert "-1" in md or "\u22121" in md
    assert "False" in md or "false" in md or "未对上" in md or "no" in md.lower()
    _no_block_language(md)
    assert "Findings" in md
    assert "The parts are listed below." in md


def test_report_matched_check_is_listed_as_evidence():
    result = render_report_md(
        [{"title": "Findings", "body_md": "Closed."}],
        title="Report",
        checks=[{
            "check": "parts add up",
            "got": 10.0,
            "want": 10.0,
            "gap": 0.0,
            "closed": True,
        }],
        lang="en",
    )
    md = result["markdown"]
    assert "parts add up" in md
    assert "True" in md or "true" in md or "对上" in md or "yes" in md.lower()
    _no_block_language(md)


def test_report_prints_four_combination_sections_without_truncation():
    sections = [
        {"title": f"block {i}", "body_md": f"text {i}"}
        for i in range(1, 5)
    ]
    result = render_report_md(sections, title="Report", lang="en")
    assert result["section_count"] == 4
    md = result["markdown"]
    for i in range(1, 5):
        assert f"block {i}" in md
        assert f"text {i}" in md


def test_report_keeps_near_equal_base_and_current_as_written():
    body = "base 1000, current 1000.4"
    result = render_report_md(
        [{"title": "Change", "body_md": body}],
        title="Report",
        lang="en",
    )
    md = result["markdown"]
    assert "1000" in md
    assert "1000.4" in md
    assert "看不出变化" not in md
    assert "no change" not in md.lower()


def test_report_renders_tables_and_charts_from_the_given_blocks():
    result = render_report_md(
        [{
            "title": "Breakdown",
            "body_md": "See the table.",
            "tables": [{
                "headers": ["label", "value"],
                "rows": [["alpha", "4"], ["beta", "-2"]],
            }],
            "charts": [{"alt": "bars", "path": "charts/bars.svg"}],
        }],
        title="Report",
    )
    md = result["markdown"]
    assert "| label | value |" in md
    assert "| alpha | 4 |" in md
    assert "![bars](charts/bars.svg)" in md


def test_report_does_not_guess_section_alias_columns():
    result = render_report_md(
        [{"heading": "One", "text": "body"}],
        title="Report",
    )
    _assert_only_missing(result, ["title", "body_md"])


# ---- combination overlap --------------------------------------------------------------------------

def test_overlap_missing_id_returns_only_missing_columns():
    result = pairwise_jaccard_overlap([{"members": ["a", "b"]}])
    _assert_only_missing(result, ["id"])


def test_overlap_missing_members_returns_only_missing_columns():
    result = pairwise_jaccard_overlap([{"id": "g1"}])
    _assert_only_missing(result, ["members"])


def test_overlap_returns_every_pair_ratio_and_does_not_drop_groups():
    groups = [
        {"id": "g1", "members": ["r1", "r2", "r3"]},
        {"id": "g2", "members": ["r2", "r3", "r4"]},
        {"id": "g3", "members": ["r9"]},
        {"id": "g4", "members": ["r1", "r2", "r3"]},
    ]
    result = pairwise_jaccard_overlap(groups)
    assert result["missing_columns"] == []
    pairs = {(p["left"], p["right"]): p["jaccard"] for p in result["pairs"]}
    assert len(result["pairs"]) == 6
    assert pairs[("g1", "g2")] == pytest.approx(2 / 4)
    assert pairs[("g1", "g3")] == pytest.approx(0.0)
    assert pairs[("g1", "g4")] == pytest.approx(1.0)
    assert "dropped" not in result
    assert math.isfinite(pairs[("g2", "g4")])
