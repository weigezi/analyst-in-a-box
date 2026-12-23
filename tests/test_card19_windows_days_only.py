"""Card 19: windows.py keeps only days(). Fictional dates only.

days() lists every day of an explicit window, whatever its length; the old helpers that chose a comparison
window from the number of days (and shift_window in workspace.py, which called them) no longer exist.
"""

import datetime as dt
import importlib
import inspect

import pytest

from aib import windows

D = dt.date.fromisoformat

REMOVED = ["month_kind", "base", "step_back", "explicit_kind", "history", "_add_months", "_month_end"]


# ---------- days(): same result for the same explicit window ----------

@pytest.mark.parametrize("first,last,n", [
    ("2031-03-10", "2031-03-10", 1),   # one day
    ("2031-03-10", "2031-03-15", 6),   # 6 days
    ("2031-03-10", "2031-03-16", 7),   # 7 days
    ("2031-03-28", "2031-04-03", 7),   # crosses a month
    ("2031-12-29", "2032-01-02", 5),   # crosses a year
])
def test_days_lists_every_day_whatever_the_length(first, last, n):
    got = windows.days((D(first), D(last)))
    assert len(got) == n
    assert got[0] == D(first) and got[-1] == D(last)
    assert all(b - a == dt.timedelta(days=1) for a, b in zip(got, got[1:]))


def test_days_leap_day_is_included():
    got = windows.days((D("2032-02-27"), D("2032-03-01")))
    assert [str(d) for d in got] == ["2032-02-27", "2032-02-28", "2032-02-29", "2032-03-01"]


def test_days_whole_month_matches_its_calendar_length():
    assert len(windows.days((D("2031-02-01"), D("2031-02-28")))) == 28
    assert len(windows.days((D("2031-07-01"), D("2031-07-31")))) == 31


def test_days_of_a_reversed_window_is_empty():
    assert windows.days((D("2031-03-10"), D("2031-03-05"))) == []


def test_days_does_not_change_type_with_length():
    for n in (1, 6, 7, 8, 30):
        got = windows.days((D("2031-05-01"), D("2031-05-01") + dt.timedelta(days=n - 1)))
        assert len(got) == n and all(type(d) is dt.date for d in got)


# ---------- the helpers that chose a window are gone ----------

@pytest.mark.parametrize("name", REMOVED)
def test_removed_helper_no_longer_exists(name):
    assert not hasattr(windows, name)


def test_windows_module_exposes_only_days():
    public = [n for n, v in vars(windows).items() if inspect.isfunction(v) and v.__module__ == windows.__name__]
    assert public == ["days"]


def test_workspace_no_longer_has_shift_window():
    workspace = importlib.import_module("aib.workspace")
    assert not hasattr(workspace, "shift_window")


def test_callers_still_use_days():
    # Card 10 reduced narrative.py to onset(rows) only; quality and search still use windows.days.
    assert importlib.import_module("aib.quality").days is windows.days
    search = importlib.import_module("aib.search")
    assert search.windows.days is windows.days
