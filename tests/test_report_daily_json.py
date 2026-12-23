"""Judge review 3, item 4: the lists render_daily_svg returns are strict JSON.

A NaN or an infinity is always written as the text "NaN", "Infinity" or "-Infinity" (same spelling in
unknown_rows and non_finite), so json.dumps(result, allow_nan=False) never fails. A finite value is returned as
it was given. Fictional values only.
"""

from __future__ import annotations

import json

import pytest

from aib.report import render_daily_svg

D = [f"2026-04-{i:02d}" for i in range(1, 4)]


def _row(day, series, value):
    return {"day": day, "series": series, "value": value}


@pytest.mark.parametrize("bad, text", [(float("nan"), "NaN"), (float("inf"), "Infinity"), (float("-inf"), "-Infinity")])
def test_an_unknown_series_row_with_a_non_finite_value_is_written_as_text(bad, text):
    rows = [_row(D[0], "current", 1.0), _row(D[0], "base", 2.0), _row(D[1], "Other", bad)]
    result = render_daily_svg(rows, title="t")
    assert result["unknown_rows"] == [{"day": D[1], "series": "Other", "value": text}]
    json.dumps(result, allow_nan=False)


def test_the_whole_result_is_strict_json_with_every_kind_of_bad_row_at_once():
    rows = [_row(D[0], "current", 1.0), _row(D[0], "base", 2.0),
            _row(D[1], "x", float("nan")), _row(D[1], "y", float("inf")), _row(D[1], "z", float("-inf")),
            _row(D[2], "current", float("nan")), _row(D[2], "base", float("-inf")),
            _row(D[2], "current", None)]
    result = render_daily_svg(rows, title="t")
    assert [r["value"] for r in result["unknown_rows"]] == ["NaN", "Infinity", "-Infinity"]
    assert [r["value"] for r in result["non_finite"]] == ["NaN", "-Infinity"]
    json.dumps(result, allow_nan=False)


def test_a_finite_value_on_an_unknown_series_is_returned_as_given():
    rows = [_row(D[0], "Other", 2.5), _row(D[0], "Other", 7), _row(D[0], "current", 1.0)]
    result = render_daily_svg(rows, title="t")
    assert [r["value"] for r in result["unknown_rows"]] == [2.5, 7]
    assert isinstance(result["unknown_rows"][0]["value"], float)
    assert isinstance(result["unknown_rows"][1]["value"], int)


def test_an_empty_value_on_an_unknown_series_stays_none():
    result = render_daily_svg([_row(D[0], "Other", None), _row(D[0], "current", 1.0)], title="t")
    assert result["unknown_rows"] == [{"day": D[0], "series": "Other", "value": None}]
    json.dumps(result, allow_nan=False)
