"""Judge review 2, items A and B: render_daily_svg accounts for every input row, and a NaN or inf value never
reaches the drawing.

Every input row ends up in exactly one place: drawn, overwritten by a later finite row for the same day and
series, empty (value None), non-finite (NaN or inf), or on an unknown series. So
len(series) == drawn_count + len(overwritten) + len(empty_rows) + len(non_finite) + len(unknown_rows).
A later empty row never replaces an earlier real value. Fictional values only.
"""

from __future__ import annotations

import math

import pytest

from aib.report import render_daily_svg

D = [f"2026-04-{i:02d}" for i in range(1, 9)]


def _row(day, series, value):
    return {"day": day, "series": series, "value": value}


def _balance(rows, result):
    return (result["drawn_count"] + len(result["overwritten"]) + len(result["empty_rows"])
            + len(result["non_finite"]) + len(result["unknown_rows"]))


MIXED = [
    _row(D[0], "current", 10.0), _row(D[0], "base", 8.0),
    _row(D[1], "current", 5.0), _row(D[1], "current", 50.0), _row(D[1], "current", 777.0), _row(D[1], "base", 8.0),
    _row(D[2], "current", 20.0), _row(D[2], "current", None), _row(D[2], "base", 10.0),
    _row(D[3], "current", 1.0), _row(D[3], "Base", 2.0), _row(D[3], "BASE", 3.0),
    _row(D[4], "current", 7.0),
]


def test_input_rows_equal_drawn_plus_every_kind_of_exclusion():
    result = render_daily_svg(MIXED, title="t")
    assert len(MIXED) == 13 and result["point_count"] == 13
    assert result["drawn_count"] == 8
    assert _balance(MIXED, result) == len(MIXED)


def test_unknown_series_rows_are_returned_not_only_counted():
    result = render_daily_svg(MIXED, title="t")
    assert result["unknown_rows"] == [
        {"day": D[3], "series": "Base", "value": 2.0},
        {"day": D[3], "series": "BASE", "value": 3.0},
    ]
    assert result["unknown_series"] == ["Base", "BASE"]


def test_overwritten_rows_are_returned_with_their_values_and_the_value_that_won():
    result = render_daily_svg(MIXED, title="t")
    assert result["overwritten"] == [
        {"day": D[1], "series": "current", "value": 5.0, "kept_value": 777.0},
        {"day": D[1], "series": "current", "value": 50.0, "kept_value": 777.0},
    ]
    assert [g for g in result["gaps"] if g["day"] == D[1]] == [
        {"day": D[1], "current": 777.0, "base": 8.0, "gap": 769.0}
    ]


def test_a_later_empty_row_does_not_erase_an_earlier_real_value():
    result = render_daily_svg(MIXED, title="t")
    assert result["empty_rows"] == [{"day": D[2], "series": "current", "kept_value": 20.0}]
    assert [g for g in result["gaps"] if g["day"] == D[2]] == [
        {"day": D[2], "current": 20.0, "base": 10.0, "gap": 10.0}
    ]
    assert not any(item["day"] == D[2] for item in result["overwritten"])
    assert {"day": D[2], "series": "current"} in result["duplicate_days"]


def test_an_empty_row_alone_is_listed_and_draws_nothing():
    rows = [_row(D[0], "current", None), _row(D[0], "base", 4.0)]
    result = render_daily_svg(rows, title="t")
    assert result["empty_rows"] == [{"day": D[0], "series": "current", "kept_value": None}]
    assert result["drawn_count"] == 1 and result["unmatched_days"] == [D[0]]
    assert _balance(rows, result) == len(rows)


def test_clean_input_has_empty_exclusion_lists_and_balances():
    rows = [_row(d, s, 1.0 + i) for i, d in enumerate(D[:4]) for s in ("current", "base")]
    result = render_daily_svg(rows, title="t")
    for key in ("unknown_rows", "overwritten", "empty_rows", "non_finite"):
        assert result[key] == []
    assert result["drawn_count"] == len(rows)


def test_the_lists_are_present_even_when_nothing_is_drawable():
    rows = [_row(D[0], "Current", 1.0), _row(D[1], "current", None), _row(D[2], "current", float("nan"))]
    result = render_daily_svg(rows, title="t")
    assert result["drawn_count"] == 0
    assert _balance(rows, result) == len(rows)
    assert len(result["unknown_rows"]) == 1 and len(result["empty_rows"]) == 1 and len(result["non_finite"]) == 1


# ---- NaN and inf never reach the drawing ------------------------------------------------------------

@pytest.mark.parametrize("bad, shown", [(float("nan"), "NaN"), (float("inf"), "Infinity"), (float("-inf"), "-Infinity")])
@pytest.mark.parametrize("series", ["current", "base"])
def test_a_non_finite_value_is_listed_and_not_written_into_the_svg(bad, shown, series):
    rows = [_row(D[0], "current", 10.0), _row(D[0], "base", 8.0),
            _row(D[1], "current", 12.0), _row(D[1], "base", 9.0),
            _row(D[2], series, bad), _row(D[2], "base" if series == "current" else "current", 5.0)]
    result = render_daily_svg(rows, title="t", unit="count", label_days=[D[0], D[1], D[2]])
    assert result["non_finite"] == [{"day": D[2], "series": series, "value": shown}]
    svg = result["svg"].lower()
    assert "nan" not in svg and "inf" not in svg
    assert result["drawn_count"] == 5
    assert _balance(rows, result) == len(rows)
    assert D[2] in result["unmatched_days"]
    for gap in result["gaps"]:
        assert all(math.isfinite(gap[k]) for k in ("current", "base", "gap"))
    assert D[2] in result["label_days_without_gap"]


def test_a_non_finite_row_does_not_erase_an_earlier_real_value():
    rows = [_row(D[0], "current", 10.0), _row(D[0], "current", float("nan")), _row(D[0], "base", 4.0)]
    result = render_daily_svg(rows, title="t")
    assert result["gaps"] == [{"day": D[0], "current": 10.0, "base": 4.0, "gap": 6.0}]
    assert result["non_finite"] == [{"day": D[0], "series": "current", "value": "NaN"}]
    assert _balance(rows, result) == len(rows)


def test_only_non_finite_values_draw_a_plain_title_svg_without_nan_or_inf():
    rows = [_row(D[0], "current", float("nan")), _row(D[0], "base", float("inf"))]
    result = render_daily_svg(rows, title="t")
    assert result["drawn_count"] == 0 and len(result["non_finite"]) == 2
    assert "nan" not in result["svg"].lower() and "inf" not in result["svg"].lower()
