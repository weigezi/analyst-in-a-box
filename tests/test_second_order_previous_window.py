"""Second-order time: caller may set previous_window; absent => same as product default.

Fictional daily revenue only (generic English names). Expected numbers are derived in
each test from that input. No expected.yaml / fixture expected values.
"""

from __future__ import annotations

import datetime as dt
import math
import sys
from pathlib import Path

import pandas as pd
import pytest

from aib import run as run_mod
from aib.run import run
from aib.workspace import Workspace, shift_window, window

# Resolved at test time so a missing class is an assertion failure, not ImportError on collect.
PreviousWindowError = getattr(run_mod, "PreviousWindowError", None)

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

CUR = ["2026-10-19", "2026-10-25"]
# User-specified earlier window (two weeks before current; product default is one week before).
SPECIFIED_PREV = ["2026-10-05", "2026-10-11"]


def _approx(a, b):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def _daily_rows():
    """Deterministic east/west revenue per day. Hand-tunable by week.

    Default rate: east=10, west=20 every day in range.
    Overrides (east only) make growth differ between the product-default previous
    week and a user-specified earlier week, so a wrong window cannot accidentally match.
    """
    rows = []
    for d in pd.date_range("2025-09-01", "2026-10-31", freq="D"):
        day = d.date()
        east, west = 10.0, 20.0
        if dt.date(2026, 10, 19) <= day <= dt.date(2026, 10, 25):
            east = 40.0  # current week
        elif dt.date(2026, 10, 12) <= day <= dt.date(2026, 10, 18):
            east = 25.0  # product-default previous week
        elif dt.date(2026, 10, 5) <= day <= dt.date(2026, 10, 11):
            east = 10.0  # specified previous: flat vs its yoy base
        # Hole used by the empty-window test (still inside the calendar span of the CSV).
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


def _second_cut(s):
    return s["cuts"][0]["result"]


# ---------- red on 2580dc4: specified window is used ----------

def test_specified_previous_window_is_used(tmp_path):
    """With previous_window set, result uses that window (not product pop) and hand numbers match."""
    ws = _ws(tmp_path)
    s = run(ws, {
        "metric": "revenue",
        "current": CUR,
        "base": "yoy",
        "previous": True,
        "previous_window": SPECIFIED_PREV,
        "dimensions": ["channel"],
    }, write=False)
    res = _second_cut(s)

    assert [str(x) for x in res["previous_window"]] == SPECIFIED_PREV
    # Derived previous_base = yoy of the specified window (same_weekdays_364_days).
    w1 = window(*SPECIFIED_PREV)
    b1 = shift_window(w1, "yoy")
    assert [str(x) for x in res["previous_base"]] == [str(b1[0]), str(b1[1])]

    # Hand growth: specified previous flat vs yoy; current east 40 vs base 10.
    g1, c1 = _growth(10.0, 20.0, 10.0, 20.0)
    g2, c2 = _growth(40.0, 20.0, 10.0, 20.0)
    dg = g2 - g1
    assert _approx(res["growth_w1"], g1) and _approx(res["growth_w2"], g2)
    assert _approx(res["growth_change"], dg)
    by_key = {row["key"]: row for row in res["segments"]}
    assert _approx(by_key["east"]["change"], c2["east"] - c1["east"])
    assert _approx(by_key["west"]["change"], c2["west"] - c1["west"])
    # Default product previous (Oct 12-18, east=25) would give a different growth_change.
    g1_default, _ = _growth(25.0, 20.0, 10.0, 20.0)
    assert not _approx(dg, g2 - g1_default), "test data must distinguish specified vs default"


def test_components_sum_to_total_with_specified_previous_window(tmp_path):
    ws = _ws(tmp_path)
    s = run(ws, {
        "metric": "revenue",
        "current": CUR,
        "base": "yoy",
        "previous": True,
        "previous_window": SPECIFIED_PREV,
        "dimensions": ["channel"],
    }, write=False)
    res = _second_cut(s)
    # Must be the specified window (default also closes; that alone is not the capability).
    assert [str(x) for x in res["previous_window"]] == SPECIFIED_PREV
    g1, _ = _growth(10.0, 20.0, 10.0, 20.0)
    g2, _ = _growth(40.0, 20.0, 10.0, 20.0)
    assert _approx(res["growth_change"], g2 - g1)
    parts = [row["change"] for row in res["segments"]]
    assert res["closed"] is True
    assert _approx(math.fsum(parts), res["growth_change"])
    assert _approx(res["closure_gap"], 0.0)


def test_traceability_previous_window_via_config_and_existing_fields(tmp_path):
    """User-specified vs default is visible via config key presence; dates in existing fields."""
    ws = _ws(tmp_path)
    cfg = {
        "metric": "revenue",
        "current": CUR,
        "base": "yoy",
        "previous": True,
        "previous_window": SPECIFIED_PREV,
        "dimensions": ["channel"],
    }
    s = run(ws, cfg, write=False)
    res = _second_cut(s)
    assert "previous_window" in s["config"]
    assert s["config"]["previous_window"] == SPECIFIED_PREV
    assert [str(x) for x in res["previous_window"]] == SPECIFIED_PREV
    w1 = window(*SPECIFIED_PREV)
    b1 = shift_window(w1, "yoy")
    assert [str(x) for x in res["previous_base"]] == [str(b1[0]), str(b1[1])]
    # No new provenance field on the cut / notes / top-level record.
    assert "previous_window_source" not in res
    assert "previous_window_source" not in s
    assert not any(isinstance(n, dict) and "previous_window_source" in n for n in s.get("notes") or [])


# ---------- invalid windows: dedicated PreviousWindowError, bilingual zh / en ----------

def _assert_bilingual_previous_window_error(exc_info, *needles_zh_en):
    """Must be PreviousWindowError; message carries each Chinese and English needle."""
    assert PreviousWindowError is not None, "PreviousWindowError is not defined on aib.run"
    assert exc_info.type is PreviousWindowError
    msg = str(exc_info.value)
    assert " / " in msg, "bilingual errors use ' / ' between Chinese and English"
    for needle in needles_zh_en:
        assert needle in msg, f"missing {needle!r} in {msg!r}"


def test_previous_window_overlapping_current_raises(tmp_path):
    assert PreviousWindowError is not None, "PreviousWindowError is not defined on aib.run"
    ws = _ws(tmp_path)
    with pytest.raises(PreviousWindowError) as ei:
        run(ws, {
            "metric": "revenue",
            "current": CUR,
            "base": "yoy",
            "previous": True,
            "previous_window": ["2026-10-20", "2026-10-26"],  # overlaps current
            "dimensions": ["channel"],
        }, write=False)
    _assert_bilingual_previous_window_error(
        ei,
        "重叠",
        "请选一个在",
        "之前结束",
        "overlaps comparison window",
        "pick an earlier window that ends before",
    )


def test_previous_window_outside_data_range_raises(tmp_path):
    assert PreviousWindowError is not None, "PreviousWindowError is not defined on aib.run"
    ws = _ws(tmp_path)
    lo, hi = ws.data_range("revenue")
    assert lo == dt.date(2025, 9, 1) and hi == dt.date(2026, 10, 31)
    with pytest.raises(PreviousWindowError) as ei:
        run(ws, {
            "metric": "revenue",
            "current": CUR,
            "base": "yoy",
            "previous": True,
            "previous_window": ["2024-01-01", "2024-01-07"],  # before data
            "dimensions": ["channel"],
        }, write=False)
    _assert_bilingual_previous_window_error(
        ei,
        "超出数据范围",
        "请选落在",
        "内的日期",
        "outside data range",
        "pick dates inside",
        str(lo),
        str(hi),
    )


def test_previous_window_empty_raises(tmp_path):
    """Hole 2026-09-01..07 has no rows; specifying it must raise, not fall back to default."""
    assert PreviousWindowError is not None, "PreviousWindowError is not defined on aib.run"
    ws = _ws(tmp_path)
    with pytest.raises(PreviousWindowError) as ei:
        run(ws, {
            "metric": "revenue",
            "current": CUR,
            "base": "yoy",
            "previous": True,
            "previous_window": ["2026-09-01", "2026-09-07"],
            "dimensions": ["channel"],
        }, write=False)
    _assert_bilingual_previous_window_error(
        ei,
        "没有数据",
        "请另选有数据的窗口",
        "is empty",
        "pick a window that has data",
    )


def test_previous_window_malformed_raises(tmp_path):
    assert PreviousWindowError is not None, "PreviousWindowError is not defined on aib.run"
    ws = _ws(tmp_path)
    with pytest.raises(PreviousWindowError) as ei:
        run(ws, {
            "metric": "revenue",
            "current": CUR,
            "base": "yoy",
            "previous": True,
            "previous_window": ["2026-10-05"],  # one date only
            "dimensions": ["channel"],
        }, write=False)
    _assert_bilingual_previous_window_error(
        ei,
        "必须是起止两个日期",
        "must be START END",
        "两个日期",
        "two dates",
    )


def test_previous_window_start_after_end_raises(tmp_path):
    assert PreviousWindowError is not None, "PreviousWindowError is not defined on aib.run"
    ws = _ws(tmp_path)
    with pytest.raises(PreviousWindowError) as ei:
        run(ws, {
            "metric": "revenue",
            "current": CUR,
            "base": "yoy",
            "previous": True,
            "previous_window": ["2026-10-11", "2026-10-05"],  # start after end
            "dimensions": ["channel"],
        }, write=False)
    _assert_bilingual_previous_window_error(
        ei,
        "开始日",
        "晚于结束日",
        "start",
        "is after end",
        "开始日不晚于结束日",
        "on or before the end",
    )


# ---------- green on 2580dc4: regression when key absent ----------

def test_no_previous_window_param_matches_product_default(tmp_path):
    """Absent previous_window => product pop window; listed separately from red evidence."""
    ws = _ws(tmp_path)
    cfg = {
        "metric": "revenue",
        "current": CUR,
        "base": "yoy",
        "previous": True,
        "dimensions": ["channel"],
    }
    assert "previous_window" not in cfg
    s = run(ws, cfg, write=False)
    res = _second_cut(s)
    assert "previous_window" not in s["config"]

    w2 = window(*CUR)
    w1 = shift_window(w2, "pop")
    b1 = shift_window(w1, "yoy")
    assert [str(x) for x in res["previous_window"]] == [str(w1[0]), str(w1[1])]
    assert [str(x) for x in res["previous_base"]] == [str(b1[0]), str(b1[1])]

    g1, c1 = _growth(25.0, 20.0, 10.0, 20.0)
    g2, c2 = _growth(40.0, 20.0, 10.0, 20.0)
    dg = g2 - g1
    assert _approx(res["growth_w1"], g1) and _approx(res["growth_w2"], g2)
    assert _approx(res["growth_change"], dg)
    by_key = {row["key"]: row for row in res["segments"]}
    assert _approx(by_key["east"]["change"], c2["east"] - c1["east"])
    assert _approx(by_key["west"]["change"], c2["west"] - c1["west"])
    assert res["closed"] is True
