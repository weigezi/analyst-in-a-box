"""Judge review 3, item 1: a number that rounds to zero is written with no sign at all, neither a minus nor a plus.

The older test compared with lstrip("+"), so it let "+0.00%" through. These tests look for the plus itself, in fmt
and in the labels that the daily chart and the waterfall draw. Fictional values only.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from aib import report
from aib.report import render_daily_svg, render_waterfall_svg

NS = "{http://www.w3.org/2000/svg}"
SIGNS = ("+", "-", "\u2212")


def _texts(svg):
    return [(t.text or "") for t in ET.fromstring(svg).iter(NS + "text")]


@pytest.mark.parametrize("unit, zero", [("ratio", "0.00%"), ("count", "0"), (None, "0.00"), ("currency", "0.00")])
@pytest.mark.parametrize("tiny", [1e-9, -1e-9, 0.0, -0.0])
def test_fmt_writes_no_plus_and_no_minus_on_a_value_that_rounds_to_zero(unit, zero, tiny):
    assert report.fmt(tiny, unit, True) == zero
    assert not any(sign in report.fmt(tiny, unit, True) for sign in SIGNS)


def test_fmt_still_writes_the_plus_on_a_small_value_that_does_not_round_to_zero():
    assert report.fmt(0.0001, "ratio", True) == "+0.01%"
    assert report.fmt(0.004, None, True) == "0.00"        # rounds to zero: no sign
    assert report.fmt(0.006, None, True) == "+0.01"


def _daily(unit, gap, label_days):
    rows = [{"day": "2026-03-01", "series": "current", "value": 1e-6 + gap},
            {"day": "2026-03-01", "series": "base", "value": 1e-6},
            {"day": "2026-03-02", "series": "current", "value": 2e-6},
            {"day": "2026-03-02", "series": "base", "value": 1e-6}]
    return render_daily_svg(rows, title="t", unit=unit, label_days=label_days)


@pytest.mark.parametrize("unit, zero", [("ratio", "0.00%"), ("GBP", "0.00 GBP"), (None, "0.00")])
def test_daily_gap_label_for_a_tiny_positive_gap_has_no_plus(unit, zero):
    result = _daily(unit, 1e-9, ["2026-03-01"])
    assert result["gaps"][0]["gap"] == pytest.approx(1e-9)      # the exact number is still returned
    shown = _texts(result["svg"])
    assert zero in shown
    assert not any(text.startswith("+0.00") for text in shown)


@pytest.mark.parametrize("unit, zero", [("ratio", "0.00%"), ("GBP", "0.00 GBP"), (None, "0.00")])
def test_daily_gap_label_for_a_tiny_negative_gap_has_no_sign(unit, zero):
    result = _daily(unit, -1e-9, ["2026-03-01"])
    shown = _texts(result["svg"])
    assert zero in shown
    assert not any(text.startswith(("+0.00", "\u22120.00", "-0.00")) for text in shown)


@pytest.mark.parametrize("step", [3e-9, -3e-9])
def test_waterfall_step_that_rounds_to_zero_has_no_sign(step):
    result = render_waterfall_svg([{"label": "a", "value": step}], base=0.5, current=0.5 + step, title="t",
                                  unit="ratio")
    shown = _texts(result["svg"])
    assert "0.00%" in shown
    assert not any(text.startswith(("+0.00", "\u22120.00", "-0.00")) for text in shown)
