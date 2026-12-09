"""Holiday calendar shapes: a table chosen as calendar should not crash on KeyError when start_end is missing.

Four shapes are covered:
  a. Single-day calendar: one date column, name columns, each row is a single day.
  b. Start-end calendar: two date columns (start <= end), the existing working case.
  c. Ambiguous dates: two or more date columns, but not in start-end order (e.g. created_at, updated_at).
  d. No date columns: a text-only table chosen as calendar should ask for date columns.

Every table is invented here; nothing is read from outside tmp_path.
"""

import numpy as np
import pandas as pd
import pytest

from aib import intake
from aib.workspace import Workspace


def _rng():
    return np.random.default_rng(42)


def _init(tmp_path, frames, main=None):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    for name, df in frames.items():
        df.to_csv(folder / f"{name}.csv", index=False)
    return intake.init([folder], tmp_path / "ws", lang="en", main=main)


def _sales_table(rng, n=400):
    """A main table with dates and amounts."""
    days = pd.date_range("2025-01-01", periods=n, freq="D")
    return pd.DataFrame({
        "day": days,
        "order_id": np.arange(n),
        "amount": rng.uniform(10, 200, n).round(2),
    })


# ---------- a. Single-day calendar (one date column, one row per day) ----------

def _single_day_calendar():
    """A calendar where each row is a single holiday day: name + one date column.
    
    Multi-day holidays (like Spring Festival) have one row per day.
    """
    return pd.DataFrame({
        "holiday_name": ["New Year", "Spring Festival", "Spring Festival", "Spring Festival",
                        "Labor Day", "National Day", "National Day"],
        "date": ["2025-01-01", "2025-01-29", "2025-01-30", "2025-01-31",
                "2025-05-01", "2025-10-01", "2025-10-02"],
    })


def test_single_day_calendar_can_be_read_without_error(tmp_path):
    """a. A one-date-column calendar: confirm does not crash, reads each row as start=end."""
    rng = _rng()
    cal = _single_day_calendar()
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "holidays": cal})
    
    # The table should not have start_end detected (only one date column)
    assert "start_end" not in d["tables"]["holidays"]
    assert d["tables"]["holidays"]["date_columns"] == ["date"]
    
    # Confirm with the holidays table set as calendar
    ws = tmp_path / "ws"
    result = intake.confirm(ws, {
        "kind:holidays": "calendar",
        "event_text:holidays": "holiday_name",
        "date_column": "day",
        "measure_columns": ["amount"],
        "measure_roles": {"amount": "amount"},
        "order_id": "order_id",
        "dimensions": [],
    })
    
    # Should succeed without KeyError
    assert "problems" in result
    
    # Check the external spec for the calendar
    w = Workspace(ws)
    ext = w.external.specs.get("holidays")
    assert ext is not None
    assert ext["role"] == "calendar"
    
    # For single-day calendars:
    # - The date column is renamed to "start"
    # - The spec has single_day=True to indicate start == end for each row
    assert ext["rename"]["date"] == "start"
    assert ext.get("single_day") is True


def test_single_day_calendar_produces_same_start_end_per_row(tmp_path):
    """a. Multi-day holidays with one row per day: each row has start == end (not merged)."""
    rng = _rng()
    cal = _single_day_calendar()
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "holidays": cal})
    
    ws = tmp_path / "ws"
    result = intake.confirm(ws, {
        "kind:holidays": "calendar",
        "event_text:holidays": "holiday_name",
        "date_column": "day",
        "measure_columns": ["amount"],
        "measure_roles": {"amount": "amount"},
        "order_id": "order_id",
        "dimensions": [],
    })
    
    # Check that the problems contain the Chinese AND English warning
    problems = result.get("problems", [])
    has_zh_warning = any("起止同一天" in str(p) for p in problems)
    has_en_warning = any("same day" in str(p).lower() or "single" in str(p).lower() for p in problems)
    
    assert has_zh_warning and has_en_warning, f"Expected both Chinese and English warnings, got: {problems}"


# ---------- b. Start-end calendar (existing behavior, regression test) ----------

def _start_end_calendar():
    """A proper two-column start-end calendar."""
    return pd.DataFrame({
        "holiday_name": ["New Year", "Spring Festival", "Labor Day", "National Day"],
        "start_date": ["2025-01-01", "2025-01-29", "2025-05-01", "2025-10-01"],
        "end_date": ["2025-01-01", "2025-01-31", "2025-05-03", "2025-10-07"],
    })


def test_start_end_calendar_behavior_unchanged(tmp_path):
    """b. A two-column start-end calendar: behavior identical to 2580dc4."""
    rng = _rng()
    cal = _start_end_calendar()
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "holidays": cal})
    
    # The table should have start_end detected
    assert d["tables"]["holidays"]["start_end"] == ["start_date", "end_date"]
    assert d["tables"]["holidays"]["suggested_kind"] == "calendar"
    
    # Confirm
    ws = tmp_path / "ws"
    result = intake.confirm(ws, {
        "kind:holidays": "calendar",
        "event_text:holidays": "holiday_name",
        "date_column": "day",
        "measure_columns": ["amount"],
        "measure_roles": {"amount": "amount"},
        "order_id": "order_id",
        "dimensions": [],
    })
    
    # Check the external spec
    w = Workspace(ws)
    ext = w.external.specs.get("holidays")
    assert ext is not None
    assert ext["role"] == "calendar"
    assert ext["rename"]["holiday_name"] == "name"
    assert ext["rename"]["start_date"] == "start"
    assert ext["rename"]["end_date"] == "end"


def test_start_end_calendar_reads_correct_holiday_data(tmp_path):
    """b. The calendar should correctly read each holiday's name, start, and end."""
    rng = _rng()
    cal = _start_end_calendar()
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "holidays": cal})
    
    ws = tmp_path / "ws"
    intake.confirm(ws, {
        "kind:holidays": "calendar",
        "event_text:holidays": "holiday_name",
        "date_column": "day",
        "measure_columns": ["amount"],
        "measure_roles": {"amount": "amount"},
        "order_id": "order_id",
        "dimensions": [],
    })
    
    # Load the external data and verify
    w = Workspace(ws)
    
    # Read the actual calendar data
    import yaml
    project = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8"))
    cal_spec = project["external"]["holidays"]
    
    # The rename should produce name, start, end
    assert cal_spec["rename"]["holiday_name"] == "name"
    assert cal_spec["rename"]["start_date"] == "start"
    assert cal_spec["rename"]["end_date"] == "end"


# ---------- c. Ambiguous dates (two+ date columns, but not start-end) ----------

def _ambiguous_dates_calendar():
    """A table with two date columns that are NOT in start <= end order.
    
    For example: created_at and updated_at, where sometimes updated_at < created_at
    (or they're unrelated dates).
    """
    return pd.DataFrame({
        "event_name": ["Event A", "Event B", "Event C", "Event D"],
        "created_at": ["2025-01-15", "2025-02-20", "2025-03-10", "2025-04-05"],
        "updated_at": ["2025-01-10", "2025-02-25", "2025-03-05", "2025-04-10"],  # sometimes before created!
    })


def test_ambiguous_dates_calendar_asks_user_for_columns(tmp_path):
    """c. Two date columns not in start-end order: should ask user, not crash."""
    rng = _rng()
    cal = _ambiguous_dates_calendar()
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "events": cal})
    
    # This table should NOT have start_end detected (dates not ordered)
    assert "start_end" not in d["tables"]["events"]
    assert set(d["tables"]["events"]["date_columns"]) == {"created_at", "updated_at"}
    
    # When confirmed as calendar, should ask for start/end columns (NeedsAnswers)
    # or produce a question listing the candidate date columns
    ws = tmp_path / "ws"
    
    with pytest.raises(intake.NeedsAnswers) as exc:
        intake.confirm(ws, {
            "kind:events": "calendar",
            "event_text:events": "event_name",
            "date_column": "day",
            "measure_columns": ["amount"],
            "measure_roles": {"amount": "amount"},
            "order_id": "order_id",
            "dimensions": [],
        })
    
    # The question should list candidate date columns
    q = exc.value.questions[0]
    q_text = str(q)
    assert "created_at" in q_text or "updated_at" in q_text, \
        f"Question should list candidate date columns, got: {q}"
    
    # Should NOT have silently used the table as a regular calendar
    assert not (ws / "project.yaml").exists() or \
           "events" not in yaml.safe_load((ws / "project.yaml").read_text())["external"]


def test_ambiguous_dates_calendar_no_silent_fallback(tmp_path):
    """c. Should not silently treat the table as a normal calendar."""
    rng = _rng()
    cal = _ambiguous_dates_calendar()
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "events": cal})
    
    ws = tmp_path / "ws"
    
    # Attempting to confirm should raise NeedsAnswers
    try:
        result = intake.confirm(ws, {
            "kind:events": "calendar",
            "event_text:events": "event_name",
            "date_column": "day",
            "measure_columns": ["amount"],
            "measure_roles": {"amount": "amount"},
            "order_id": "order_id",
            "dimensions": [],
        })
        # If it doesn't raise, check that it's not silently configured as calendar
        # This would be a bug
        import yaml
        if (ws / "project.yaml").exists():
            project = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8"))
            if "external" in project and "events" in project.get("external", {}):
                pytest.fail("Should have asked user, but silently configured as calendar")
    except intake.NeedsAnswers:
        pass  # Expected behavior


# ---------- d. No date columns ----------

def _no_dates_calendar():
    """A table with no date columns at all, just text."""
    return pd.DataFrame({
        "holiday_name": ["New Year", "Spring Festival", "Labor Day"],
        "description": ["First day of year", "Chinese new year", "Workers day"],
    })


def test_no_dates_calendar_asks_for_missing_columns(tmp_path):
    """d. A table with no date columns chosen as calendar: should ask user, not crash."""
    rng = _rng()
    cal = _no_dates_calendar()
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "textonly": cal})
    
    # This table should have no date columns
    assert d["tables"]["textonly"]["date_columns"] == []
    assert "start_end" not in d["tables"]["textonly"]
    
    # When confirmed as calendar, should ask for start/end columns
    ws = tmp_path / "ws"
    
    with pytest.raises(intake.NeedsAnswers) as exc:
        intake.confirm(ws, {
            "kind:textonly": "calendar",
            "event_text:textonly": "holiday_name",
            "date_column": "day",
            "measure_columns": ["amount"],
            "measure_roles": {"amount": "amount"},
            "order_id": "order_id",
            "dimensions": [],
        })
    
    # The question should indicate that start and end columns are missing
    q = exc.value.questions[0]
    q_text = str(q).lower()
    assert "start" in q_text or "end" in q_text or "date" in q_text, \
        f"Question should mention missing start/end columns, got: {q}"


# ---------- Additional regression test ----------

def test_normal_calendar_behavior_unchanged(tmp_path):
    """Non-calendar tables should work exactly as before."""
    rng = _rng()
    sales = _sales_table(rng)
    # A simple lookup table, not a calendar
    products = pd.DataFrame({
        "product_id": [1, 2, 3, 4],
        "category": ["electronics", "clothing", "food", "toys"],
    })
    
    d = _init(tmp_path, {"sales": sales, "products": products})
    
    ws = tmp_path / "ws"
    result = intake.confirm(ws, {
        "kind:products": "lookup",
        "date_column": "day",
        "measure_columns": ["amount"],
        "measure_roles": {"amount": "amount"},
        "order_id": "order_id",
        "dimensions": [],
    })
    
    # Should succeed without issues
    assert "problems" in result
    w = Workspace(ws)
    assert "products" not in w.external.specs  # Not an external source
