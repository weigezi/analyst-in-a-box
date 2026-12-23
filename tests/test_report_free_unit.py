"""A unit the AI writes is free text: any non-empty string is accepted and printed as given.

ratio, count and currency keep their formats. Any other text is shown after the number, one space between,
exactly as written: no translation, no conversion, no guess at which currency it is. The number itself uses the
general format (so the zero and sign protections of fmt still apply). Fictional values only.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from aib.report import render_daily_svg, render_waterfall_svg

NS = "{http://www.w3.org/2000/svg}"
UNITS = ["GBP", "英镑", "元", "CNY", " 万元 ", "万 元"]


def _texts(svg):
    return [(t.text or "") for t in ET.fromstring(svg).iter(NS + "text")]


def _wf(unit, base=1200000.0, steps=((" East", -42300.0), ("South", -31900.0), ("Other", 8700.0))):
    rows = [{"label": k, "value": v} for k, v in steps]
    return render_waterfall_svg(rows, base=base, current=base + sum(v for _, v in steps), title="t", unit=unit)


def _daily_rows():
    out = []
    for i, (c, b) in enumerate([(10.0, 8.0), (12.5, 12.0), (9.0, 10.0)]):
        day = f"2026-05-0{i + 1}"
        out.append({"day": day, "series": "current", "value": c})
        out.append({"day": day, "series": "base", "value": b})
    return out


# ---- every free text unit passes and is printed as given --------------------------------------------

@pytest.mark.parametrize("unit", UNITS)
def test_waterfall_accepts_a_free_text_unit_and_prints_it_after_each_number(unit):
    result = _wf(unit)
    assert result["missing_columns"] == []
    shown = _texts(result["svg"])
    assert f"1,200,000 {unit}" in shown          # base
    assert f"1,134,500 {unit}" in shown          # current
    assert f"\u221242,300 {unit}" in shown       # a step: true minus, general number format, then the text
    assert f"+8,700 {unit}" in shown


@pytest.mark.parametrize("unit", UNITS)
def test_daily_accepts_a_free_text_unit_in_gap_labels_and_axis_numbers(unit):
    result = render_daily_svg(_daily_rows(), title="t", unit=unit, label_days=["2026-05-01", "2026-05-03"])
    shown = _texts(result["svg"])
    assert f"+2.00 {unit}" in shown and f"\u22121.00 {unit}" in shown     # the two named days
    assert f"12.50 {unit}" in shown and f"8.00 {unit}" in shown            # axis top and bottom
    assert result["labeled_days"] == ["2026-05-01", "2026-05-03"]


@pytest.mark.parametrize("unit", ["percent", "pct", "Ratio", "dollars"])
def test_waterfall_prints_a_word_that_looks_like_a_unit_as_plain_text(unit):
    shown = _texts(_wf(unit)["svg"])
    assert f"1,200,000 {unit}" in shown and f"\u221242,300 {unit}" in shown


@pytest.mark.parametrize("unit", ["percent", "pct", "Ratio", "dollars"])
def test_daily_prints_a_word_that_looks_like_a_unit_as_plain_text(unit):
    result = render_daily_svg(_daily_rows(), title="t", unit=unit, label_days=["2026-05-01"])
    assert f"+2.00 {unit}" in _texts(result["svg"])


def test_the_unit_text_is_not_translated_or_changed_in_either_language():
    for lang in ("zh", "en"):
        shown = _texts(render_waterfall_svg([{"label": "a", "value": 5.0}], base=100.0, current=105.0,
                                            title="t", unit="GBP", lang=lang)["svg"])
        assert "100.00 GBP" in shown and "+5.00 GBP" in shown and "105.00 GBP" in shown


def test_a_unit_with_markup_characters_is_escaped_and_still_read_back_as_written():
    unit = "<万元>&"
    shown = _texts(_wf(unit)["svg"])
    assert f"1,200,000 {unit}" in shown


# ---- the number keeps fmt's protections -------------------------------------------------------------

def test_a_value_that_rounds_to_zero_is_written_without_a_sign_before_the_unit():
    result = render_waterfall_svg([{"label": "a", "value": -0.1133e-6}], base=1e-6, current=0.8867e-6,
                                  title="t", unit="GBP")
    shown = _texts(result["svg"])
    assert not any(s.startswith("\u22120.00") or s.startswith("-0.00") for s in shown)
    assert "0.00 GBP" in shown


def test_the_sign_is_the_sign_of_the_number_not_of_the_unit_text():
    shown = _texts(_wf("-GBP")["svg"])
    assert f"\u221242,300 -GBP" in shown and "+8,700 -GBP" in shown


def test_a_missing_number_prints_a_dash_without_the_unit():
    result = render_daily_svg([{"day": "2026-05-01", "series": "current", "value": 1.0},
                               {"day": "2026-05-01", "series": "base", "value": 3.0}],
                              title="t", unit="GBP", label_days=["2026-05-01"])
    assert "\u22122.00 GBP" in _texts(result["svg"])


# ---- known units keep their old format, no extra text -------------------------------------------------

@pytest.mark.parametrize("unit, base_text", [(None, "1,200,000"), ("count", "1,200,000"), ("currency", "1,200,000")])
def test_known_units_and_none_add_no_unit_text(unit, base_text):
    shown = _texts(_wf(unit)["svg"])
    assert base_text in shown
    assert not any(("count" in s or "currency" in s) for s in shown)


def test_ratio_keeps_the_percent_format_and_adds_no_text():
    shown = _texts(render_waterfall_svg([{"label": "a", "value": 0.01}], base=0.05, current=0.06,
                                        title="t", unit="ratio")["svg"])
    assert "5.00%" in shown and "+1.00%" in shown and "6.00%" in shown
    assert not any("ratio" in s for s in shown)


# ---- the only refusals --------------------------------------------------------------------------------

@pytest.mark.parametrize("unit", ["", "   ", "\t\n", 3, 1.5, True, ["GBP"], {"unit": "GBP"}, ("GBP",)])
def test_a_unit_that_is_not_readable_text_is_still_an_error(unit):
    with pytest.raises(ValueError):
        _wf(unit)
    with pytest.raises(ValueError):
        render_daily_svg(_daily_rows(), title="t", unit=unit)
