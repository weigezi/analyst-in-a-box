"""Judge review item 4: chart geometry tests on the new render_*_svg tools.

These replace the old test_charts geometry tests, which called the removed bar_svg / waterfall_svg / daily_svg.
They check that bars are drawn at true size, that the zero line is honest, and that labels do not collide.
Fictional values only.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

from aib.report import DOWN, NEUTRAL, UP, render_bar_svg, render_daily_svg, render_waterfall_svg

NS = "{http://www.w3.org/2000/svg}"


def parse(svg):
    root = ET.fromstring(svg)
    rects = [(float(r.get("x")), float(r.get("y")), float(r.get("width")), float(r.get("height")), r.get("fill"))
             for r in root.iter(NS + "rect")]
    texts = [(float(t.get("x")), float(t.get("y")), t.get("text-anchor") or "start", t.text or "")
             for t in root.iter(NS + "text")]
    return rects, texts


def wf(base, steps, unit=None):
    return render_waterfall_svg([{"label": k, "value": v} for k, v in steps],
                                base=base, current=base + sum(v for _, v in steps), title="t", unit=unit, lang="en")


def daily_rows(n, base=100.0, cur=130.0):
    days = [f"2026-08-{i + 1:02d}" for i in range(n)]
    rows = []
    for i, day in enumerate(days):
        rows.append({"day": day, "series": "current", "value": cur + (i % 5) * 7 - (20 if i == 9 else 0)})
        rows.append({"day": day, "series": "base", "value": base + (i % 3) * 5})
    return days, rows


def overlaps(texts):
    """Pairs of labels on one row whose estimated widths (7 px a character) overlap."""
    rows = {}
    for x, y, anchor, s in texts:
        w = 7 * len(s)
        a = x - w / 2 if anchor == "middle" else x - w if anchor == "end" else x
        rows.setdefault(round(y), []).append((a, a + w, s))
    bad = 0
    for items in rows.values():
        items.sort()
        bad += sum(1 for p, q in zip(items, items[1:]) if q[0] < p[1])
    return bad


# ---- every chart is a scalable document --------------------------------------------------------------

def test_every_svg_tool_writes_a_viewbox():
    bar = render_bar_svg([{"label": "a", "value": 10.0}, {"label": "b", "value": -4.0}], title="t")["svg"]
    waterfall = wf(100.0, [("a", 20.0)])["svg"]
    _, rows = daily_rows(7)
    daily = render_daily_svg(rows, title="t")["svg"]
    for svg in (bar, waterfall, daily):
        assert re.search(r'viewBox="0 0 \d+ \d+"', svg)


# ---- waterfall: bar heights are in proportion to the real values --------------------------------------

def test_waterfall_total_bars_keep_the_real_ratio():
    result = wf(1_137_653.0, [("a", 607_748.0), ("b", 62_725.0), ("c", 50_394.0), ("d", -50_223.0), ("e", 1_028.0)])
    rects, _ = parse(result["svg"])
    totals = [r for r in rects if r[4] == NEUTRAL]
    assert len(totals) == 2
    assert totals[1][3] / totals[0][3] == pytest.approx(result["current"] / result["base"], rel=0.01)


def test_waterfall_axis_starts_at_zero_and_both_totals_stand_on_it():
    result = wf(1_137_653.0, [("a", 607_748.0), ("d", -50_223.0)])
    rects, texts = parse(result["svg"])
    totals = [r for r in rects if r[4] == NEUTRAL]
    assert totals[0][1] + totals[0][3] == pytest.approx(totals[1][1] + totals[1][3])
    shown = [t[3] for t in texts]
    assert "0" in shown
    zero_y = [t[1] for t in texts if t[3] == "0"][0] - 4
    assert totals[0][1] + totals[0][3] == pytest.approx(zero_y, abs=0.2)


def test_waterfall_step_bars_share_the_scale_of_the_total_bars():
    rects, _ = parse(wf(1000.0, [("a", 500.0), ("b", -250.0)])["svg"])
    unit_px = [r for r in rects if r[4] == NEUTRAL][0][3] / 1000.0
    up = [r for r in rects if r[4] == UP][0]
    down = [r for r in rects if r[4] == DOWN][0]
    assert up[3] == pytest.approx(500 * unit_px, rel=0.01)
    assert down[3] == pytest.approx(250 * unit_px, rel=0.01)


def test_waterfall_ratio_with_a_negative_total_still_draws_from_zero():
    result = wf(-0.02, [("a", 0.05), ("b", -0.01)], unit="ratio")
    rects, _ = parse(result["svg"])
    totals = [r for r in rects if r[4] == NEUTRAL]
    assert len(totals) == 2
    assert totals[0][3] > 0 and totals[1][3] > 0
    zero_line = totals[1][1] + totals[1][3]                # the positive current bar stands on the zero line
    assert totals[0][1] == pytest.approx(zero_line)        # the negative base hangs from it
    assert totals[0][1] + totals[0][3] > zero_line
    assert totals[0][3] / totals[1][3] == pytest.approx(abs(result["base"]) / abs(result["current"]), rel=0.01)


# ---- daily: labels do not sit on top of each other ---------------------------------------------------

def test_daily_thirty_one_days_do_not_overlap():
    days, rows = daily_rows(31)
    result = render_daily_svg(rows, title="t", lang="en", label_days=[days[3], days[10], days[20], days[30]])
    _, texts = parse(result["svg"])
    assert overlaps(texts) == 0
    dates = [s for *_, s in texts if re.fullmatch(r"\d\d-\d\d", s)]
    assert 4 <= len(dates) <= 12
    assert dates[0] == "08-01"
    joined = "".join(s for *_, s in texts)
    assert "Current" in joined and "Base" in joined


def test_daily_a_week_with_every_day_named_marks_every_day_and_overlaps_nowhere():
    days, rows = daily_rows(7)
    result = render_daily_svg(rows, title="t", lang="en", label_days=days)
    _, texts = parse(result["svg"])
    assert len([s for *_, s in texts if re.fullmatch(r"\d\d-\d\d", s)]) == 7
    assert len([s for *_, s in texts if re.match(r"[+\u2212]\d", s)]) == 7
    assert overlaps(texts) == 0


# ---- bar: a label never contradicts the bar -----------------------------------------------------------

def label_of_bar(svg):
    rects, texts = parse(svg)
    out = []
    for x, y, w, h, fill in rects:
        row = [t for t in texts if abs(t[1] - (y - 5 + 17)) < 1 and t[2] in ("start", "end") and not t[3].isalpha()
               and re.search(r"\d", t[3])]
        out.append((fill, row[0][3] if row else ""))
    return out


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_a_falling_bar_never_carries_a_plus_sign(lang):
    rows = [{"label": "Online", "value": 275_300.0, "share": 0.738},
            {"label": "Groups", "value": -52_078.0, "share": 0.140},
            {"label": "Direct", "value": 35_770.0, "share": 0.096}]
    svg = render_bar_svg(rows, title="t", lang=lang)["svg"]
    labelled = label_of_bar(svg)
    assert len(labelled) == 3
    for fill, text in labelled:
        assert text, "every bar has a label"
        assert (fill == DOWN) == text.startswith("\u2212")
        if fill == DOWN:
            assert "+" not in text
    assert any("52,078" in t and "14.0%" in t and "+14" not in t for _, t in labelled)
