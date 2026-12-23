"""Judge review items 2 and 3: render_daily_svg reports what it could not draw, marks only the days it is told
to mark, and returns the per-day gap table.

Fictional values only. A row it cannot place is never dropped without a trace.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

from aib.report import render_daily_svg

NS = "{http://www.w3.org/2000/svg}"
D = [f"2026-03-{i:02d}" for i in range(1, 8)]


def _rows(days, cur, base):
    out = []
    for day, c, b in zip(days, cur, base):
        out.append({"day": day, "series": "current", "value": c})
        out.append({"day": day, "series": "base", "value": b})
    return out


def _texts(svg):
    return [(t.text or "") for t in ET.fromstring(svg).iter(NS + "text")]


def _gap_texts(svg):
    return [s for s in _texts(svg) if re.match(r"[+\u2212]\d", s)]


def _circles(svg):
    return len(list(ET.fromstring(svg).iter(NS + "circle")))


CUR7 = [10.0, 12.0, 9.0, 14.0, 20.0, 11.0, 13.0]
BASE7 = [8.0, 12.0, 10.0, 15.0, 10.0, 11.0, 12.5]


# ---- nothing is dropped without a trace -----------------------------------------------------------

def test_clean_input_reports_nothing_unplaced():
    result = render_daily_svg(_rows(D, CUR7, BASE7), title="t")
    assert result["unknown_series"] == []
    assert result["duplicate_days"] == []
    assert result["unmatched_days"] == []
    assert result["drawn_count"] == 14 and result["point_count"] == 14


def test_series_other_than_current_or_base_are_named_not_dropped_silently():
    rows = _rows(D[:3], CUR7[:3], BASE7[:3])
    rows += [{"day": D[3], "series": "Current", "value": 5.0},
             {"day": D[4], "series": "cur", "value": 6.0},
             {"day": D[5], "series": "cur", "value": 7.0}]
    result = render_daily_svg(rows, title="t")
    assert result["unknown_series"] == ["Current", "cur"]
    assert result["point_count"] == 9          # rows received
    assert result["drawn_count"] == 6          # rows that reached the chart: the six real ones


def test_only_unknown_series_draws_nothing_and_says_so():
    rows = [{"day": d, "series": "Current", "value": 1.0} for d in D[:4]]
    result = render_daily_svg(rows, title="t")
    assert result["unknown_series"] == ["Current"]
    assert result["drawn_count"] == 0
    assert result["gaps"] == []


def test_two_rows_for_one_day_and_series_are_named_not_overwritten_silently():
    rows = _rows(D[:3], [10.0, 30.0, 9.0], [8.0, 8.0, 8.0])
    rows.append({"day": D[1], "series": "current", "value": 50.0})
    rows.append({"day": D[1], "series": "current", "value": 60.0})
    result = render_daily_svg(rows, title="t")
    assert result["duplicate_days"] == [{"day": D[1], "series": "current"}]
    assert result["point_count"] == 8


def test_the_same_day_in_both_series_is_not_a_duplicate():
    result = render_daily_svg(_rows(D[:3], CUR7[:3], BASE7[:3]), title="t")
    assert result["duplicate_days"] == []


def test_current_and_base_on_different_dates_return_unmatched_days_and_no_dots():
    rows = [{"day": d, "series": "current", "value": 1.0 + i} for i, d in enumerate(D[:3])]
    rows += [{"day": d, "series": "base", "value": 2.0 + i} for i, d in enumerate(D[3:6])]
    result = render_daily_svg(rows, title="t")
    assert result["unmatched_days"] == D[:6]
    assert result["gaps"] == []
    assert _circles(result["svg"]) == 0
    assert result["drawn_count"] == 6


def test_a_day_with_a_missing_value_on_one_side_is_unmatched_and_has_no_gap():
    rows = _rows(D[:3], [10.0, None, 9.0], [8.0, 8.0, 10.0])
    result = render_daily_svg(rows, title="t")
    assert result["unmatched_days"] == [D[1]]
    assert [g["day"] for g in result["gaps"]] == [D[0], D[2]]


# ---- the gap table ----------------------------------------------------------------------------------

def test_result_carries_a_gaps_table_with_every_matched_day():
    result = render_daily_svg(_rows(D, CUR7, BASE7), title="t")
    assert result["gaps"] == [
        {"day": d, "current": c, "base": b, "gap": c - b} for d, c, b in zip(D, CUR7, BASE7)
    ]


def test_gaps_table_keeps_the_given_day_order_and_exact_numbers():
    days = [D[2], D[0], D[1]]
    result = render_daily_svg(_rows(days, [1.0, 2.0, 3.5], [0.5, 2.5, 3.0]), title="t")
    assert [g["day"] for g in result["gaps"]] == days
    assert [g["gap"] for g in result["gaps"]] == [0.5, -0.5, 0.5]


def test_gaps_table_is_present_when_nothing_is_drawable():
    result = render_daily_svg([{"day": D[0], "series": "current", "value": None}], title="t")
    assert result["gaps"] == [] and result["unmatched_days"] == [D[0]]


# ---- only the days the caller names are marked ------------------------------------------------------

@pytest.mark.parametrize("n", [3, 7, 31])
def test_without_label_days_no_day_carries_a_gap_label(n):
    days = [f"2026-03-{i + 1:02d}" for i in range(n)]
    cur = [100.0 + (i % 5) * 7 for i in range(n)]
    base = [90.0 + (i % 3) * 5 for i in range(n)]
    result = render_daily_svg(_rows(days, cur, base), title="t")
    assert _gap_texts(result["svg"]) == []
    assert result["labeled_days"] == []
    assert _circles(result["svg"]) == n          # the dots stay


def test_label_days_marks_exactly_the_named_days_and_nothing_else():
    result = render_daily_svg(_rows(D, CUR7, BASE7), title="t", label_days=[D[4], D[0]])
    assert sorted(_gap_texts(result["svg"])) == sorted(["+10.00", "+2.00"])
    assert result["labeled_days"] == [D[4], D[0]]


def test_label_days_for_a_day_without_a_gap_is_named_not_dropped_silently():
    rows = _rows(D[:3], [10.0, None, 9.0], [8.0, 8.0, 10.0])
    result = render_daily_svg(rows, title="t", label_days=[D[0], D[1], "2030-01-01"])
    assert result["labeled_days"] == [D[0]]
    assert result["label_days_without_gap"] == [D[1], "2030-01-01"]


def test_label_days_given_as_a_bare_string_is_an_error():
    with pytest.raises(ValueError):
        render_daily_svg(_rows(D, CUR7, BASE7), title="t", label_days="2026-03-01")


def test_label_days_has_no_default_value():
    import inspect

    assert inspect.signature(render_daily_svg).parameters["label_days"].default is None
