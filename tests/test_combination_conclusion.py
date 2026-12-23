"""Combination landing and share text: display only.

The old tests here asserted that the report chose and wrote combination conclusions. That
judgement was removed from report.py, so they were removed. These neutral tests check
only that the layout tools print the landing and share text they are given as given:
nothing is added, hidden, re-ordered or rewritten. Fictional rows only.
"""

from __future__ import annotations

from aib.report import pct, render_report_md


# ======================================================================================
# Neutral replacements (display only). Fictional rows. The layout tools show what they are
# given: they do not choose a landing, add a reason line, or decide what is a combination.
# ======================================================================================

_COMBO_ADDED = ("组合落点", "Combination landing", "业务原因还没证实", "business reason not yet confirmed",
                "过线的解释格", "explanation cell that clears")


def _render(sections, checks=None, lang="zh"):
    return render_report_md(sections, title="T", checks=checks, lang=lang)


def test_neutral_given_landing_and_shares_print_exactly_as_given():
    """Successor of test_standalone_combination_cut_writes_landing_and_shares."""
    shares = {"cross": 0.4234, "sides": [0.6102, 0.7489]}
    for lang in ("zh", "en"):
        body = (f"alpha=a, late=m; cross {pct(shares['cross'], signed=False)}; "
                f"sides {pct(shares['sides'][0], signed=False)} / {pct(shares['sides'][1], signed=False)}")
        out = _render([{"title": "Landing", "body_md": body}], lang=lang)
        assert out["missing_columns"] == []
        assert body in out["markdown"]
        assert "42.3%" in out["markdown"] and "61.0%" in out["markdown"] and "74.9%" in out["markdown"]


def test_neutral_table_cells_of_a_landing_record_print_in_their_given_cells():
    """Successor of test_nested_combination_record_writes_landing_and_shares."""
    table = {"headers": ["landing", "cross share", "side share"],
             "rows": [["alpha=c, late=p", "33.3%", "71.0%"], ["alpha=a, late=m", "12.5%", "40.2%"]]}
    out = _render([{"title": "Landing", "body_md": "b", "tables": [table]}])
    lines = out["markdown"].splitlines()
    assert "| landing | cross share | side share |" in lines
    assert "| alpha=c, late=p | 33.3% | 71.0% |" in lines
    assert "| alpha=a, late=m | 12.5% | 40.2% |" in lines
    assert lines.index("| alpha=c, late=p | 33.3% | 71.0% |") < lines.index("| alpha=a, late=m | 12.5% | 40.2% |")


def test_neutral_sections_come_out_in_the_order_given_not_a_sorted_order():
    """Successor of test_offset_combination_writes_landing_and_shares."""
    titles = ["offset block", "main block", "another block"]
    md = _render([{"title": t, "body_md": f"{t} body"} for t in titles])["markdown"]
    positions = [md.index(f"## {t}") for t in titles]
    assert positions == sorted(positions)
    flipped = _render([{"title": t, "body_md": f"{t} body"} for t in reversed(titles)])["markdown"]
    flipped_positions = [flipped.index(f"## {t}") for t in reversed(titles)]
    assert flipped_positions == sorted(flipped_positions)


def test_neutral_single_side_text_gets_no_combination_wording_added():
    """Successor of test_one_side_only_stays_single_side_not_combination."""
    for lang in ("zh", "en"):
        md = _render([{"title": "Conclusion", "body_md": "alpha=a carries the change."}], lang=lang)["markdown"]
        assert "alpha=a carries the change." in md
        for added in _COMBO_ADDED:
            assert added not in md


def test_neutral_report_adds_no_reason_status_line_to_a_body():
    """Successor of test_no_hypothesis_writes_cell_and_marks_reason_unconfirmed."""
    body = "cell alpha=a, late=m moved most."
    for lang in ("zh", "en"):
        md = _render([{"title": "Conclusion", "body_md": body}], lang=lang)["markdown"]
        assert md.count(body) == 1
        for added in _COMBO_ADDED:
            assert added.lower() not in md.lower()


def test_neutral_every_section_given_is_kept_even_a_later_one_named_secondary():
    """Successor of test_leaf_adopted_secondary_combination_still_in_conclusion."""
    sections = [{"title": "main", "body_md": "m"}, {"title": "deeper leaf", "body_md": "l"},
                {"title": "secondary", "body_md": "s"}]
    out = _render(sections)
    assert out["section_count"] == 3
    for section in sections:
        assert f"## {section['title']}" in out["markdown"]


def test_neutral_missing_fields_are_listed_and_nothing_is_drawn():
    """Successor of test_no_combination_record_keeps_prior_conclusion_shape."""
    out = _render([{"title": "No body here"}])
    assert out == {"missing_columns": ["body_md"]}
    both = _render([{"body_md": "x"}, {"title": "y"}])
    assert both["missing_columns"] == ["title", "body_md"]
    assert "markdown" not in both
