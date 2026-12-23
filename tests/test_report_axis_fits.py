"""Judge review 3 (37c2a5f): the numbers written on the daily chart fit inside the picture.

The widths below were measured in headless Chrome (getBBox().width of each <text>, 12px sans-serif) on the
fictional charts built here; the raw output is in 证据_卡7/judge复审3/浏览器/. A text is checked by its anchor: an
end-anchored text ends at x, a middle-anchored text is centred on x. Its left end must be at 0 or more and its
right end at the picture width or less. On 37c2a5f the left axis numbers start below 0 (for example -4.7 for
"171,000 元", -18 for "171,000 CNY") and the last day's gap label ends past the right edge. Fictional values only.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from aib.report import render_daily_svg

NS = "{http://www.w3.org/2000/svg}"
WIDTH = 680
DAY_LABEL = 31.0
# px width in Chrome of every number label these charts write (hi 171,000, lo 11,970, two labelled gaps)
MEASURED = {
    None: {"171,000": 43.7, "11,970": 36.1, "+99,173": 44.0, "+150,479": 50.7},
    "元": {"171,000 元": 58.7, "11,970 元": 51.2, "+99,173 元": 59.0, "+150,479 元": 65.7},
    "CNY": {"171,000 CNY": 72.0, "11,970 CNY": 64.5, "+99,173 CNY": 72.4, "+150,479 CNY": 79.1},
    "人次": {"171,000 人次": 70.7, "11,970 人次": 63.2, "+99,173 人次": 71.0, "+150,479 人次": 77.7},
    "WWWW": {"171,000 WWWW": 92.7, "11,970 WWWW": 85.1, "+99,173 WWWW": 93.0, "+150,479 WWWW": 99.7},
    "percent": {"171,000 percent": 87.4, "11,970 percent": 79.8, "+99,173 percent": 87.7, "+150,479 percent": 94.4},
    "count": {"171,000": 43.7, "11,970": 36.1, "+99,173": 44.0, "+150,479": 50.7},
}
RATIO = {"100.00%": 47.7, "7.00%": 34.4, "+58.00%": 48.0, "+88.00%": 48.0}


def _rows(scale=1.0):
    rows = []
    for i in range(8):
        day = f"2026-05-0{i + 1}"
        rows.append({"day": day, "series": "current", "value": 171000.0 * (1 - 0.05 * i) * scale})
        rows.append({"day": day, "series": "base", "value": (171000.0 * 0.07 + i) * scale})
    return rows


def _edges(svg, widths):
    out = []
    for t in ET.fromstring(svg).iter(NS + "text"):
        text, x = t.text or "", float(t.get("x"))
        if text in widths:
            w = widths[text]
        elif len(text) == 5 and text[2] == "-" and text[:2].isdigit():
            w = DAY_LABEL
        else:
            continue
        anchor = t.get("text-anchor")
        left = x - w if anchor == "end" else x - w / 2 if anchor == "middle" else x
        out.append((text, left, left + w))
    return out


@pytest.mark.parametrize("unit", list(MEASURED))
def test_every_number_on_the_daily_chart_fits_inside_the_picture(unit):
    svg = render_daily_svg(_rows(), title="fictional daily", unit=unit, label_days=["2026-05-02", "2026-05-08"])["svg"]
    edges = _edges(svg, MEASURED[unit])
    assert {text for text, _l, _r in edges} >= set(MEASURED[unit])          # every measured label was found
    for text, left, right in edges:
        assert left >= 0, (text, left)
        assert right <= WIDTH, (text, right)


def test_ratio_labels_fit_too():
    svg = render_daily_svg(_rows(1 / 171000.0), title="fictional daily", unit="ratio",
                           label_days=["2026-05-02", "2026-05-08"])["svg"]
    edges = _edges(svg, RATIO)
    assert {text for text, _l, _r in edges} >= set(RATIO)
    for text, left, right in edges:
        assert left >= 0 and right <= WIDTH, (text, left, right)


def test_a_chart_without_a_unit_and_short_numbers_keeps_the_plot_where_it_was():
    rows = [{"day": f"2026-05-0{i}", "series": s, "value": v} for i, (c, b) in enumerate([(10.0, 8.0), (12.0, 9.0)], 1)
            for s, v in (("current", c), ("base", b))]
    svg = render_daily_svg(rows, title="t")["svg"]
    first = [t for t in ET.fromstring(svg).iter(NS + "polyline")][0].get("points").split()[0]
    assert float(first.split(",")[0]) == 60.0                                # the plot still starts at x = 60
