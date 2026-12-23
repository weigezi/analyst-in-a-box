"""Card 5, item 12: confirm no longer picks the analysis window for the caller.

The script may return the dates the data covers; which week or month to look at, and what to compare it with, is the
caller's to choose. Every table here is invented.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest

from aib import draft, intake

DRAFT_SRC = Path(draft.__file__).read_text(encoding="utf-8")
RANGE_KEYS = {"metric", "source", "date_column", "first", "last", "unparsed_count", "unparsed_examples"}


def _daily(first="2024-01-01", days=500):
    d = pd.date_range(first, periods=days, freq="D")
    return pd.DataFrame({"sold_on": d.strftime("%Y-%m-%d"), "region": ["north", "south"] * (days // 2) + ["north"] * (days % 2),
                         "amount": range(1, days + 1)})


def _first_of_month():
    d = pd.date_range("2023-01-01", periods=30, freq="MS")
    return pd.DataFrame({"sold_on": d.strftime("%Y-%m-%d"), "region": ["north", "south"] * 15, "amount": range(1, 31)})


def _draft_confirm(tmp_path, frame):
    data = tmp_path / "shop.csv"
    frame.to_csv(data, index=False)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang="en")
    out = draft.confirm(ws, {"date_column": "sold_on", "dimensions": ["region"], "role:amount": "amount"})
    return ws, out


def _intake_confirm(tmp_path, frame):
    folder = tmp_path / "tables"
    folder.mkdir()
    frame.to_csv(folder / "shop.csv", index=False)
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    out = intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on", "dimensions": ["region"],
                              "measure_columns": ["amount"], "role:amount": "amount"})
    return ws, out


def test_draft_has_no_first_run_function():
    assert not hasattr(draft, "first_run")


def test_draft_source_holds_no_window_or_comparison_choice():
    assert not re.search(r"\byoy\b|\bpop\b|MonthEnd|364", DRAFT_SRC)


@pytest.mark.parametrize("frame_fn,first,last", [(_daily, "2024-01-01", "2025-05-14"), (_first_of_month, "2023-01-01", "2025-06-01")])
def test_draft_confirm_returns_the_covered_dates_and_no_window(tmp_path, frame_fn, first, last):
    ws, out = _draft_confirm(tmp_path, frame_fn())
    assert "first_run" not in out
    rng = out["date_range"]
    assert set(rng) == RANGE_KEYS
    assert (rng["first"], rng["last"]) == (first, last)
    assert rng["metric"] == out["north_star"] and rng["date_column"] == "sold_on" and rng["source"] == "data"
    assert not {"current", "base"} & set(rng) and not {"current", "base"} & set(out)


def test_available_range_is_a_plain_read_of_the_data(tmp_path):
    ws, out = _draft_confirm(tmp_path, _daily(first="2025-03-03", days=10))
    rng = draft.available_range(ws, out["north_star"])
    assert rng == out["date_range"]
    assert (rng["first"], rng["last"]) == ("2025-03-03", "2025-03-12")


def test_the_range_does_not_depend_on_whether_a_year_of_history_exists(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    short = _draft_confirm(tmp_path / "a", _daily(days=40))[1]
    long = _draft_confirm(tmp_path / "b", _daily(days=600))[1]
    assert set(short["date_range"]) == set(long["date_range"]) == RANGE_KEYS


def test_intake_confirm_returns_the_covered_dates_and_no_window(tmp_path):
    ws, out = _intake_confirm(tmp_path, _daily())
    assert "first_run" not in out
    rng = out["date_range"]
    assert set(rng) == RANGE_KEYS
    assert (rng["first"], rng["last"]) == ("2024-01-01", "2025-05-14")
    assert rng["metric"] == out["north_star"] and rng["date_column"] == "sold_on" and rng["source"] == "shop"
    assert not {"current", "base"} & set(rng) and not {"current", "base"} & set(out)


def test_intake_confirm_without_a_named_number_has_no_range(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _daily().to_csv(folder / "shop.csv", index=False)
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    out = intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on", "dimensions": ["region"]})
    assert out["date_range"] is None and "first_run" not in out


def test_available_range_reports_unreadable_dates_as_evidence_without_blocking(tmp_path):
    """Unreadable dates are counted and sampled as evidence — never silently ignored and never blocking."""
    csv_path = tmp_path / "dirty_orders.csv"
    pd.DataFrame({
        "sold_on": ["2025-02-01", "not-a-date", "2025-02-05", "TBD", "2025-02-10", "not-a-date"],
        "amount": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        "region": ["N", "S", "N", "S", "N", "S"],
    }).to_csv(csv_path, index=False)
    ws = tmp_path / "ws"
    draft.init(csv_path, ws, lang="en")
    out = draft.confirm(ws, {"date_column": "sold_on", "role:amount": "amount", "dimensions": ["region"]})
    ar = out["date_range"]
    assert ar["first"] == "2025-02-01"
    assert ar["last"] == "2025-02-10"
    assert ar["unparsed_count"] == 3
    assert set(ar["unparsed_examples"]) == {"not-a-date", "TBD"}


def test_available_range_clean_dates_reports_zero_unparsed(tmp_path):
    csv_path = tmp_path / "clean_orders.csv"
    pd.DataFrame({
        "sold_on": ["2025-03-01", "2025-03-02", "2025-03-03"],
        "amount": [10.0, 20.0, 30.0],
        "region": ["N", "S", "N"],
    }).to_csv(csv_path, index=False)
    ws = tmp_path / "ws"
    draft.init(csv_path, ws, lang="en")
    out = draft.confirm(ws, {"date_column": "sold_on", "role:amount": "amount", "dimensions": ["region"]})
    ar = out["date_range"]
    assert ar["first"] == "2025-03-01"
    assert ar["last"] == "2025-03-03"
    assert ar["unparsed_count"] == 0
    assert ar["unparsed_examples"] == []


def test_available_range_all_unreadable_dates_returns_evidence_without_raising(tmp_path):
    csv_path = tmp_path / "all_bad_dates.csv"
    pd.DataFrame({
        "sold_on": ["bad1", "bad2", "bad3"],
        "amount": [10.0, 20.0, 30.0],
        "region": ["N", "S", "N"],
    }).to_csv(csv_path, index=False)
    ws = tmp_path / "ws"
    draft.init(csv_path, ws, lang="en")
    out = draft.confirm(ws, {"date_column": "sold_on", "role:amount": "amount", "dimensions": ["region"]})
    ar = out["date_range"]
    assert ar["first"] is None and ar["last"] is None
    assert ar["unparsed_count"] == 3
    assert set(ar["unparsed_examples"]) == {"bad1", "bad2", "bad3"}
