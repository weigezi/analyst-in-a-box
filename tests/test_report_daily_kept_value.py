"""Judge review 3, item 5: every row in empty_rows says which real value was kept for that day and series.

kept_value is the number that is drawn for the same day and series (None when there is none). Nothing is judged:
the tool only shows the reader what stayed. Fictional values only.
"""

from __future__ import annotations

from aib.report import render_daily_svg

D = [f"2026-04-{i:02d}" for i in range(1, 4)]


def _row(day, series, value):
    return {"day": day, "series": series, "value": value}


def test_an_empty_row_after_a_real_value_names_the_value_that_was_kept():
    rows = [_row(D[0], "current", 20.0), _row(D[0], "current", None), _row(D[0], "base", 10.0)]
    result = render_daily_svg(rows, title="t")
    assert result["empty_rows"] == [{"day": D[0], "series": "current", "kept_value": 20.0}]


def test_an_empty_row_before_a_real_value_names_the_value_that_came_later():
    rows = [_row(D[0], "base", None), _row(D[0], "base", 6.5), _row(D[0], "current", 1.0)]
    result = render_daily_svg(rows, title="t")
    assert result["empty_rows"] == [{"day": D[0], "series": "base", "kept_value": 6.5}]


def test_an_empty_row_with_nothing_else_for_that_day_and_series_has_no_kept_value():
    rows = [_row(D[0], "current", None), _row(D[0], "base", 4.0)]
    result = render_daily_svg(rows, title="t")
    assert result["empty_rows"] == [{"day": D[0], "series": "current", "kept_value": None}]


def test_kept_value_is_the_one_that_is_drawn_when_there_are_several_real_rows():
    rows = [_row(D[0], "current", 5.0), _row(D[0], "current", None), _row(D[0], "current", 9.0),
            _row(D[0], "base", 1.0)]
    result = render_daily_svg(rows, title="t")
    assert result["empty_rows"] == [{"day": D[0], "series": "current", "kept_value": 9.0}]
    assert result["gaps"][0]["current"] == 9.0


def test_each_empty_row_gets_its_own_entry_with_its_own_series_value():
    rows = [_row(D[0], "current", 3.0), _row(D[0], "current", None), _row(D[0], "base", 2.0),
            _row(D[0], "base", None), _row(D[1], "current", None), _row(D[1], "current", None)]
    result = render_daily_svg(rows, title="t")
    assert result["empty_rows"] == [
        {"day": D[0], "series": "current", "kept_value": 3.0},
        {"day": D[0], "series": "base", "kept_value": 2.0},
        {"day": D[1], "series": "current", "kept_value": None},
        {"day": D[1], "series": "current", "kept_value": None},
    ]


def test_a_non_finite_row_for_the_same_day_does_not_become_the_kept_value():
    rows = [_row(D[0], "current", 8.0), _row(D[0], "current", float("nan")), _row(D[0], "current", None),
            _row(D[0], "base", 1.0)]
    result = render_daily_svg(rows, title="t")
    assert result["empty_rows"] == [{"day": D[0], "series": "current", "kept_value": 8.0}]
