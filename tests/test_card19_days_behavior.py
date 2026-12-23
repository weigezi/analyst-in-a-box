"""Card 19, behaviour checks (the first card-19 test file only checks that names are gone). Fictional data only.

- days() lists exactly the dates it is given: no window kind, no base, no snapping to a week, a month or a year earlier.
  (The TypeError and "exact dates" checks also hold on the old code, because days() was always this small; they pin
  the behaviour so a later change cannot add a window-choosing option back. They are not expected to be red.)
- Workspace totals never rescale by the number of days, even when the leftover per_day attribute is switched on.
  (This one is red on the old code, where per_day divided every total and every group by the day count.)
"""

import datetime as dt
import sys
from pathlib import Path

import pandas as pd
import pytest

from aib import windows
from aib.workspace import Workspace, window

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

D = dt.date.fromisoformat


# ---------- days(): only the given start and end decide the result ----------

@pytest.mark.parametrize("kwargs", [{"kind": "month"}, {"base": "yoy"}, {"how": "pop"}, {"step": 7}, {"k": 1}])
def test_days_takes_no_window_kind_or_base_argument(kwargs):
    with pytest.raises(TypeError):
        windows.days((D("2031-03-01"), D("2031-03-07")), **kwargs)


def test_days_takes_no_second_positional_argument():
    with pytest.raises(TypeError):
        windows.days((D("2031-03-01"), D("2031-03-07")), "pop")


def test_days_does_not_snap_to_week_month_or_year():
    # week-aligned, month-aligned, month-to-date and an odd 8-day window all come back exactly as given
    for first, last in [("2031-03-03", "2031-03-09"),     # Monday..Sunday
                        ("2031-03-01", "2031-03-31"),     # whole month
                        ("2031-03-01", "2031-03-20"),     # month to date
                        ("2031-03-05", "2031-03-12"),     # 8 days, mid-week
                        ("2031-03-12", "2031-03-12")]:    # a single day: not stretched to a week
        got = windows.days((D(first), D(last)))
        assert got[0] == D(first) and got[-1] == D(last)
        assert len(got) == (D(last) - D(first)).days + 1


def test_days_depends_on_nothing_but_the_two_dates():
    start = D("2031-01-01")
    for off in range(0, 400, 13):
        for n in (1, 2, 6, 7, 8, 28, 30, 31, 40):
            first = start + dt.timedelta(days=off)
            expect = [first + dt.timedelta(days=i) for i in range(n)]
            assert windows.days((first, expect[-1])) == expect


# ---------- Workspace: no rescaling by day count ----------

def _ws(tmp_path) -> Workspace:
    rows = []
    for d in pd.date_range("2031-01-01", "2031-03-31", freq="D"):
        for ch, rev in (("east", 10.0), ("west", 20.0)):
            rows.append({"order_id": f"{d.date()}-{ch}", "order_date": d.date().isoformat(), "channel": ch,
                         "revenue": rev, "region": "x"})
    return Workspace(synth.workspace(tmp_path / "ws", pd.DataFrame(rows), dims=["channel"]))


@pytest.mark.parametrize("flag", [False, True])
def test_total_is_a_plain_sum_whatever_the_window_length(tmp_path, flag):
    ws = _ws(tmp_path)
    ws.per_day = flag      # the attribute still exists for a reader elsewhere; it no longer changes any number
    assert ws.total("revenue", window("2031-02-01", "2031-02-07")) == 7 * 30.0
    assert ws.total("revenue", window("2031-03-01", "2031-03-10")) == 10 * 30.0
    assert ws.total("revenue", window("2031-03-12", "2031-03-12")) == 30.0


@pytest.mark.parametrize("flag", [False, True])
def test_groups_are_plain_sums_whatever_the_window_length(tmp_path, flag):
    ws = _ws(tmp_path)
    ws.per_day = flag
    seg = ws.segments("revenue", "channel", window("2031-02-01", "2031-02-07"), window("2031-03-01", "2031-03-10"))
    assert seg == {"east": (70.0, 100.0), "west": (140.0, 200.0)}
