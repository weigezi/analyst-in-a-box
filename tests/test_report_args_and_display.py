"""Judge review suggestions: bad arguments are errors, a number that rounds to zero is not written with a
minus, and there is one number formatter. Fictional values only."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from aib import report
from aib.report import render_bar_svg, render_daily_svg, render_waterfall_svg

NS = "{http://www.w3.org/2000/svg}"


def _texts(svg):
    return [(t.text or "") for t in ET.fromstring(svg).iter(NS + "text")]


ROWS = [{"label": c, "value": float(v)} for c, v in zip("abcde", (5, 4, 3, 2, 1))]


# ---- top_k: a bad value is an error, never "no merge" ----------------------------------------------

@pytest.mark.parametrize("top_k", [0, -1, "3", True, False, 3.0, 2.5])
def test_top_k_that_is_not_a_positive_integer_is_an_error(top_k):
    with pytest.raises(ValueError):
        render_bar_svg(ROWS, title="t", top_k=top_k)


def test_top_k_none_draws_every_row_and_a_good_top_k_still_merges():
    assert render_bar_svg(ROWS, title="t")["row_count"] == 5
    assert render_bar_svg(ROWS, title="t", top_k=2)["row_count"] == 3
    assert render_bar_svg(ROWS, title="t", top_k=9)["row_count"] == 5


# ---- unit: only the units the tools know ------------------------------------------------------------

@pytest.mark.parametrize("unit", ["percent", "pct", "Ratio", "", "dollars", 3])
def test_waterfall_with_an_unknown_unit_is_an_error(unit):
    with pytest.raises(ValueError):
        render_waterfall_svg([{"label": "a", "value": 1.0}], base=1.0, current=2.0, title="t", unit=unit)


@pytest.mark.parametrize("unit", ["percent", "pct", "Ratio", "", "dollars", 3])
def test_daily_with_an_unknown_unit_is_an_error(unit):
    rows = [{"day": "2026-03-01", "series": "current", "value": 1.0},
            {"day": "2026-03-01", "series": "base", "value": 2.0}]
    with pytest.raises(ValueError):
        render_daily_svg(rows, title="t", unit=unit)


@pytest.mark.parametrize("unit", [None, "ratio", "count", "currency"])
def test_the_known_units_still_draw(unit):
    wf = render_waterfall_svg([{"label": "a", "value": 1.0}], base=1.0, current=2.0, title="t", unit=unit)
    assert wf["missing_columns"] == [] and wf["svg"].startswith("<svg")


# ---- a value that rounds to zero is written without a sign ------------------------------------------

@pytest.mark.parametrize("unit", ["ratio", "count", None])
@pytest.mark.parametrize("signed", [True, False])
def test_fmt_writes_no_sign_on_a_value_that_rounds_to_zero(unit, signed):
    small = report.fmt(-1e-9, unit, signed)
    assert "\u2212" not in small and "-" not in small
    assert report.fmt(1e-9, unit, signed).lstrip("+") == small


def test_fmt_keeps_the_sign_on_values_that_do_not_round_to_zero():
    assert report.fmt(-0.5, "ratio") == "\u221250.00%"
    assert report.fmt(0.5, "ratio", True) == "+50.00%"
    assert report.fmt(-1234.6) == "\u22121,235"


def test_waterfall_with_tiny_ratios_never_writes_a_minus_zero():
    result = render_waterfall_svg([{"label": "a", "value": -0.1133e-6}], base=1e-6, current=0.8867e-6,
                                  title="t", unit="ratio")
    shown = _texts(result["svg"])
    assert not any("\u22120.00%" in s for s in shown)
    assert "0.00%" in shown
    assert result["net_change"] == pytest.approx(-0.1133e-6)        # the exact number is still returned


def test_daily_gap_label_for_a_tiny_negative_gap_has_no_minus_zero():
    rows = [{"day": "2026-03-01", "series": "current", "value": 1e-6},
            {"day": "2026-03-01", "series": "base", "value": 1e-6 + 1e-9},
            {"day": "2026-03-02", "series": "current", "value": 2e-6},
            {"day": "2026-03-02", "series": "base", "value": 1e-6}]
    result = render_daily_svg(rows, title="t", unit="ratio", label_days=["2026-03-01"])
    shown = _texts(result["svg"])
    assert not any("\u22120.00%" in s for s in shown)
    assert "0.00%" in shown
    assert result["gaps"][0]["gap"] == pytest.approx(-1e-9)


# ---- one formatter -----------------------------------------------------------------------------------

def test_there_is_one_number_formatter_not_two_copies():
    assert not hasattr(report, "_fmt")
    assert report.fmt(1234.6) == "1,235"
