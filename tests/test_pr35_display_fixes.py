"""Display honesty for the layout tools (successor of the old P5 display-fix tests).

The old tests asserted verdict, skip-notice, sign and de-duplication choices made by the
retired report render. The tools now lay out what they are given, so these neutral tests
check that nothing is added, hidden, de-duplicated, re-signed or rewritten.
Fictional rows only.
"""

from __future__ import annotations

from aib.report import pct, render_report_md


# ======================================================================================
# Neutral replacements (display only). Fictional rows. The layout tools lay out what they
# are given: nothing is added, hidden, de-duplicated, re-signed or rewritten.
# ======================================================================================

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
