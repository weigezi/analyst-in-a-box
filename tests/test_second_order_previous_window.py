"""Second-order time with caller-specified earlier window via neutral ops.second_order.decompose_time.

Fictional daily revenue only (generic English names). Expected numbers are derived in
each test from that input. No expected.yaml / fixture expected values.
"""

from __future__ import annotations

import datetime as dt
import math
import sys
from pathlib import Path

import pandas as pd

from aib.ops import second_order
from aib.workspace import Workspace, window

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

CUR = ["2026-10-19", "2026-10-25"]
SPECIFIED_PREV = ["2026-10-05", "2026-10-11"]


def _approx(a, b):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def _yoy(w: tuple[dt.date, dt.date]) -> tuple[dt.date, dt.date]:
    d = dt.timedelta(days=364)
    return (w[0] - d, w[1] - d)


def _daily_rows():
    rows = []
    for d in pd.date_range("2025-09-01", "2026-10-31", freq="D"):
        day = d.date()
        east, west = 10.0, 20.0
        if dt.date(2026, 10, 19) <= day <= dt.date(2026, 10, 25):
            east = 40.0
        elif dt.date(2026, 10, 12) <= day <= dt.date(2026, 10, 18):
            east = 25.0
        elif dt.date(2026, 10, 5) <= day <= dt.date(2026, 10, 11):
            east = 10.0
        if dt.date(2026, 9, 1) <= day <= dt.date(2026, 9, 7):
            continue
        for ch, rev in (("east", east), ("west", west)):
            rows.append({
                "order_id": f"{day}-{ch}",
                "order_date": day.isoformat(),
                "channel": ch,
                "revenue": rev,
                "region": "x",
            })
    return pd.DataFrame(rows)


def _ws(tmp_path) -> Workspace:
    root = synth.workspace(tmp_path / "ws", _daily_rows(), dims=["channel"])
    return Workspace(root)


def _week_total(east_per_day: float, west_per_day: float) -> float:
    return 7.0 * (east_per_day + west_per_day)


def _growth(cur_east, cur_west, base_east, base_west):
    y0 = _week_total(base_east, base_west)
    y1 = _week_total(cur_east, cur_west)
    return (y1 - y0) / y0, {
        "east": (7.0 * cur_east - 7.0 * base_east) / y0,
        "west": (7.0 * cur_west - 7.0 * base_west) / y0,
    }


def _run_second_order(ws: Workspace, prev_span: list[str]):
    w2 = window(*CUR)
    b2 = _yoy(w2)
    w1 = window(*prev_span)
    b1 = _yoy(w1)
    segs1 = ws.segments("revenue", "channel", b1, w1)
    segs2 = ws.segments("revenue", "channel", b2, w2)
    return second_order.across_time(segs1, segs2), (w1, b1, w2, b2)


def test_specified_previous_window_is_used(tmp_path):
    """With specified previous_window, neutral second_order.decompose_time matches hand numbers."""
    ws = _ws(tmp_path)
    res, (w1, b1, _, _) = _run_second_order(ws, SPECIFIED_PREV)
    assert [str(w1[0]), str(w1[1])] == SPECIFIED_PREV
    assert [str(b1[0]), str(b1[1])] == [str(x) for x in _yoy(window(*SPECIFIED_PREV))]

    g1, c1 = _growth(10.0, 20.0, 10.0, 20.0)
    g2, c2 = _growth(40.0, 20.0, 10.0, 20.0)
    dg = g2 - g1
    assert _approx(res["growth_w1"], g1) and _approx(res["growth_w2"], g2)
    assert _approx(res["growth_change"], dg)
    by_key = {row["key"]: row for row in res["segments"]}
    assert _approx(by_key["east"]["change"], c2["east"] - c1["east"])
    assert _approx(by_key["west"]["change"], c2["west"] - c1["west"])
    g1_default, _ = _growth(25.0, 20.0, 10.0, 20.0)
    assert not _approx(dg, g2 - g1_default), "test data must distinguish specified vs default"


def test_components_sum_to_total_with_specified_previous_window(tmp_path):
    ws = _ws(tmp_path)
    res, (w1, _, _, _) = _run_second_order(ws, SPECIFIED_PREV)
    assert [str(w1[0]), str(w1[1])] == SPECIFIED_PREV
    g1, _ = _growth(10.0, 20.0, 10.0, 20.0)
    g2, _ = _growth(40.0, 20.0, 10.0, 20.0)
    assert _approx(res["growth_change"], g2 - g1)
    parts = [row["change"] for row in res["segments"]]
    assert res["closed"] is True
    assert _approx(math.fsum(parts), res["growth_change"])
    assert _approx(res["closure_gap"], 0.0)
