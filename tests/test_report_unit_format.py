"""Judge review 3: the result says which format the unit used, so a caller can see how it was read.

unit_format is 'ratio', 'count' or 'currency' for those words, 'text' for any other text (so a unit such as
'percent' is visibly plain text and not a ratio), and 'none' when no unit was given. It only describes; nothing is
judged and nothing is warned. Fictional values only.
"""

from __future__ import annotations

import pytest

from aib.report import render_daily_svg, render_waterfall_svg

ROWS = [{"day": "2026-05-01", "series": "current", "value": 0.2}, {"day": "2026-05-01", "series": "base", "value": 0.1}]
CASES = [("ratio", "ratio"), ("count", "count"), ("currency", "currency"), ("GBP", "text"), ("元", "text"),
         ("percent", "text"), ("Ratio", "text"), (None, "none")]


@pytest.mark.parametrize("unit, expected", CASES)
def test_waterfall_says_which_unit_format_it_used(unit, expected):
    result = render_waterfall_svg([{"label": "a", "value": 0.1}], base=0.1, current=0.2, title="t", unit=unit)
    assert result["unit_format"] == expected


@pytest.mark.parametrize("unit, expected", CASES)
def test_daily_says_which_unit_format_it_used(unit, expected):
    assert render_daily_svg(ROWS, title="t", unit=unit)["unit_format"] == expected


def test_daily_with_nothing_drawable_still_says_it():
    rows = [{"day": "2026-05-01", "series": "current", "value": None}]
    assert render_daily_svg(rows, title="t", unit="percent")["unit_format"] == "text"


def test_the_note_is_only_a_description_no_warning_keys_are_added():
    result = render_daily_svg(ROWS, title="t", unit="percent")
    assert not [key for key in result if "warn" in key or "problem" in key or "alert" in key]
    assert "0.20 percent" in result["svg"] or "0.10 percent" in result["svg"]   # still printed as written
