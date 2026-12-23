"""Judge review 3, item 3: a finite number that is too large to scale never turns into nan or inf in the drawing.

Two finite values such as 1e308 and -1e308 make the chart range overflow to inf, which used to write y="nan" and
gap=inf. A row whose number is larger than a quarter of the biggest float (about 4.5e307) in size is not drawn;
it is returned row by row in scale_overflow (value as text, like non_finite) and counted in the same
reconciliation: len(series) == drawn_count + overwritten + empty_rows + non_finite + scale_overflow + unknown_rows.
The rule looks at the row's own number only, so nothing is picked among the others. Fictional values only.
"""

from __future__ import annotations

import json

import pytest

from aib.report import render_daily_svg

D = [f"2026-04-{i:02d}" for i in range(1, 6)]


def _row(day, series, value):
    return {"day": day, "series": series, "value": value}


def _balance(result):
    return (result["drawn_count"] + len(result["overwritten"]) + len(result["empty_rows"])
            + len(result["non_finite"]) + len(result["scale_overflow"]) + len(result["unknown_rows"]))


ROWS = [_row(D[0], "current", 1e308), _row(D[0], "base", -1e308),
        _row(D[1], "current", 12.0), _row(D[1], "base", 9.0),
        _row(D[2], "current", 15.0), _row(D[2], "base", 10.0)]


def test_two_huge_finite_values_are_listed_not_drawn_and_nothing_turns_into_nan_or_inf():
    result = render_daily_svg(ROWS, title="t", unit="count", label_days=D[:3])
    assert result["scale_overflow"] == [
        {"day": D[0], "series": "current", "value": "1e+308"},
        {"day": D[0], "series": "base", "value": "-1e+308"},
    ]
    svg = result["svg"].lower()
    assert "nan" not in svg and "inf" not in svg
    assert result["drawn_count"] == 4 and _balance(result) == len(ROWS)
    assert [g["day"] for g in result["gaps"]] == D[1:3]
    assert D[0] in result["unmatched_days"] and D[0] in result["label_days_without_gap"]


def test_one_day_with_current_and_base_at_opposite_extremes_does_not_make_an_infinite_gap():
    rows = [_row(D[0], "current", 1.7e308), _row(D[0], "base", -1.7e308), _row(D[1], "current", 3.0),
            _row(D[1], "base", 2.0)]
    result = render_daily_svg(rows, title="t")
    assert len(result["scale_overflow"]) == 2
    assert result["gaps"] == [{"day": D[1], "current": 3.0, "base": 2.0, "gap": 1.0}]
    assert "nan" not in result["svg"].lower() and "inf" not in result["svg"].lower()


def test_the_rule_looks_at_each_row_alone():
    rows = [_row(D[0], "current", 1e308), _row(D[0], "base", 5.0), _row(D[1], "current", 4.0)]
    result = render_daily_svg(rows, title="t")
    assert result["scale_overflow"] == [{"day": D[0], "series": "current", "value": "1e+308"}]
    assert result["drawn_count"] == 2 and _balance(result) == len(rows)


@pytest.mark.parametrize("big", [1e300, -1e300, 4e307, -4e307])
def test_large_but_scalable_numbers_are_still_drawn(big):
    rows = [_row(D[0], "current", big), _row(D[0], "base", 1.0), _row(D[1], "current", 2.0), _row(D[1], "base", 1.0)]
    result = render_daily_svg(rows, title="t")
    assert result["scale_overflow"] == []
    assert result["drawn_count"] == 4
    assert "nan" not in result["svg"].lower() and "inf" not in result["svg"].lower()


def test_when_every_number_overflows_a_plain_title_svg_is_returned():
    rows = [_row(D[0], "current", 1e308), _row(D[0], "base", -1e308)]
    result = render_daily_svg(rows, title="t")
    assert result["drawn_count"] == 0 and len(result["scale_overflow"]) == 2 and _balance(result) == 2
    assert "nan" not in result["svg"].lower() and "inf" not in result["svg"].lower()


def test_a_row_that_overflows_does_not_erase_an_earlier_real_value():
    rows = [_row(D[0], "current", 10.0), _row(D[0], "current", 1e308), _row(D[0], "base", 4.0)]
    result = render_daily_svg(rows, title="t")
    assert result["gaps"] == [{"day": D[0], "current": 10.0, "base": 4.0, "gap": 6.0}]
    assert result["scale_overflow"] == [{"day": D[0], "series": "current", "value": "1e+308"}]
    assert _balance(result) == len(rows)


def test_the_list_is_present_and_empty_on_clean_input():
    rows = [_row(D[0], "current", 1.0), _row(D[0], "base", 2.0)]
    assert render_daily_svg(rows, title="t")["scale_overflow"] == []


def test_the_result_with_an_overflow_row_is_strict_json():
    json.dumps(render_daily_svg(ROWS, title="t"), allow_nan=False)
