"""A unit that is not usable is refused with a message that names the field and shows what was received.

Refused (主管定: the three kinds stay refused because the argument format is wrong): an empty text, a text of only
whitespace, a value that is not text. Added by Judge review 3: a text that holds a character XML does not allow
(for example \\x08), which would make the svg unreadable. The message is in the language of the chart:
zh: 单位（unit）参数格式不对：收到 <repr>      en: unit: bad argument format, got <repr>
The error is still a ValueError. Tab, newline and carriage return are allowed inside a unit. Fictional values only.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from aib.report import render_daily_svg, render_waterfall_svg

NS = "{http://www.w3.org/2000/svg}"
BAD = ["", "   ", "\t\n ", 3, 1.5, True, ["GBP"], {"u": "GBP"}, ("GBP",),
       "GB\x08P", "\x00", "a\x1fb", "x\x0by", "x\x0cy", "\ufffe", "\uffff", "\ud800"]
ROWS = [{"day": "2026-05-01", "series": "current", "value": 2.0}, {"day": "2026-05-01", "series": "base", "value": 1.0}]


def _call(kind, unit, lang):
    if kind == "waterfall":
        return render_waterfall_svg([{"label": "a", "value": 1.0}], base=1.0, current=2.0, title="t", unit=unit,
                                    lang=lang)
    return render_daily_svg(ROWS, title="t", unit=unit, lang=lang)


@pytest.mark.parametrize("kind", ["waterfall", "daily"])
@pytest.mark.parametrize("unit", BAD, ids=[repr(u) for u in BAD])
def test_a_bad_unit_error_names_the_field_and_the_received_value_in_chinese(kind, unit):
    with pytest.raises(ValueError) as caught:
        _call(kind, unit, "zh")
    assert str(caught.value) == f"单位（unit）参数格式不对：收到 {unit!r}"


@pytest.mark.parametrize("kind", ["waterfall", "daily"])
@pytest.mark.parametrize("unit", BAD, ids=[repr(u) for u in BAD])
def test_a_bad_unit_error_names_the_field_and_the_received_value_in_english(kind, unit):
    with pytest.raises(ValueError) as caught:
        _call(kind, unit, "en")
    assert str(caught.value) == f"unit: bad argument format, got {unit!r}"


@pytest.mark.parametrize("unit", ["", 3, "GB\x08P"])
def test_the_error_carries_the_field_value_and_both_messages_so_a_caller_can_pick_the_language(unit):
    with pytest.raises(ValueError) as caught:
        _call("daily", unit, "zh")
    err = caught.value
    assert err.field == "unit" and err.got == repr(unit)
    assert err.zh == f"单位（unit）参数格式不对：收到 {unit!r}"
    assert err.en == f"unit: bad argument format, got {unit!r}"


@pytest.mark.parametrize("kind", ["waterfall", "daily"])
@pytest.mark.parametrize("unit", ["万\t元", "a\nb", "line\rbreak", "GBP\u00a0m", "\u2603", "\U0001f600"])
def test_tab_newline_and_ordinary_symbols_are_still_a_valid_unit_and_the_svg_stays_readable(kind, unit):
    svg = _call(kind, unit, "zh")["svg"]
    ET.fromstring(svg)                                        # well-formed XML
    assert any(unit in (t.text or "") for t in ET.fromstring(svg).iter(NS + "text"))


@pytest.mark.parametrize("kind", ["waterfall", "daily"])
def test_none_is_still_no_unit(kind):
    assert _call(kind, None, "zh")["svg"].startswith("<svg")
