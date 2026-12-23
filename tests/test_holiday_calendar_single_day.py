"""Holiday calendar: one-row-per-day tables must be readable from confirm through runtime.

Shapes covered:
  - Single-day calendar: one date column + name-like text columns (start == end per row).
  - One date column plus a numeric/measure column: ask the user (NeedsAnswers).
  - Two date columns not in start<=end order: ask the user (NeedsAnswers).
  - No date columns: ask the user (NeedsAnswers).
  - Regression: normal start/end calendar unchanged from 2580dc4.

Every table is invented here. Failures must land on assertions: unexpected exceptions are
caught and turned into pytest.fail so KeyError is not the reported cause.
"""

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake, qualify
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
    days = pd.date_range("2025-01-01", periods=n, freq="D")
    return pd.DataFrame({
        "day": days,
        "order_id": np.arange(n),
        "amount": rng.uniform(10, 200, n).round(2),
    })


def _base_answers(calendar_table, event_text="holiday_name"):
    return {
        f"kind:{calendar_table}": "calendar",
        f"event_text:{calendar_table}": event_text,
        "date_column": "day",
        "measure_columns": ["amount"],
        "measure_roles": {"amount": "amount"},
        "order_id": "order_id",
        "dimensions": [],
    }


def _confirm_catching(ws, answers):
    """Run confirm; unexpected exceptions become assertion failures (not raw KeyError)."""
    try:
        return intake.confirm(ws, answers)
    except intake.NeedsAnswers:
        raise
    except Exception as exc:  # noqa: BLE001 — tests must fail on assert, not on KeyError
        pytest.fail(f"confirm raised {type(exc).__name__}: {exc}")


def _external_has_calendar(ws, table):
    if not (ws / "project.yaml").exists():
        return False
    project = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8")) or {}
    ext = project.get("external") or {}
    return table in ext and (ext[table] or {}).get("role") == "calendar"


# Hand-calculated holiday days for the single-day fixture below:
# New Year 2025-01-01 → 1
# Spring Festival 2025-01-29..31 → 3
# Labor Day 2025-05-01 → 1
# National Day 2025-10-01..02 → 2
# Total = 7
SINGLE_DAY_HAND_CALCULATED_DAYS = 7


def _single_day_calendar():
    """One row per day: holiday_name (text) + date. Spring Festival spans three rows."""
    return pd.DataFrame({
        "holiday_name": [
            "New Year",
            "Spring Festival", "Spring Festival", "Spring Festival",
            "Labor Day",
            "National Day", "National Day",
        ],
        "date": [
            "2025-01-01",
            "2025-01-29", "2025-01-30", "2025-01-31",
            "2025-05-01",
            "2025-10-01", "2025-10-02",
        ],
    })


def test_e2e_single_day_calendar_readable_at_runtime(tmp_path):
    """E2E: confirm + external.frame + holiday_days; each row start==end; hand-counted days; bilingual tips."""
    rng = _rng()
    cal = _single_day_calendar()
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "holidays": cal})

    ws = tmp_path / "ws"
    result = _confirm_catching(ws, {**_base_answers("holidays"), "main_table": "sales",
                                    "calendar_start:holidays": "date", "calendar_end:holidays": "date"})

    problems = result.get("problems") or []
    has_zh = any("起止同一天" in str(p) and "不合并" in str(p) for p in problems)
    has_en = any(
        ("start" in str(p).lower() and "end" in str(p).lower() and "not merged" in str(p).lower())
        or ("single day" in str(p).lower() and "not merged" in str(p).lower())
        for p in problems
    )
    assert has_zh and has_en, f"expected Chinese and English non-blocking tips, got: {problems}"

    try:
        w = Workspace(ws)
        frame = w.external.frame("holidays")
        records = frame.to_dict("records")
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"runtime calendar read raised {type(exc).__name__}: {exc}")

    assert len(records) == 7
    for rec in records:
        assert "name" in rec and "start" in rec and "end" in rec, f"missing keys in {rec}"
        start = str(rec["start"])[:10]
        end = str(rec["end"])[:10]
        assert start == end, f"expected start==end for single-day row, got {rec}"

    try:
        days = qualify.holiday_days(records)
        # calendar_alignment should also accept the same records
        qualify.calendar_alignment(
            records,
            base=("2025-01-01", "2025-01-31"),
            current=("2024-01-01", "2024-01-31"),
        )
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"qualify helpers raised {type(exc).__name__}: {exc}")

    assert len(days) == SINGLE_DAY_HAND_CALCULATED_DAYS, (
        f"hand-calculated holiday days is {SINGLE_DAY_HAND_CALCULATED_DAYS}, got {len(days)}"
    )


def test_one_date_plus_measure_asks_user(tmp_path):
    """One date column plus a numeric column: NeedsAnswers; must not silently become calendar."""
    rng = _rng()
    cal = pd.DataFrame({
        "holiday_name": ["New Year", "Spring Festival", "Labor Day"],
        "date": ["2025-01-01", "2025-01-29", "2025-05-01"],
        "bonus_rate": [0.1, 0.2, 0.15],
    })
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "holidays": cal})
    assert "start_end" not in d["tables"]["holidays"]
    assert "date" in d["tables"]["holidays"]["date_columns"]

    ws = tmp_path / "ws"
    try:
        result = intake.confirm(ws, _base_answers("holidays"))
    except intake.NeedsAnswers as need:
        assert need.ids, f"NeedsAnswers should list question ids, got {need.ids!r}"
        assert not _external_has_calendar(ws, "holidays"), (
            "external must not silently write the table as calendar when asking the user"
        )
        return
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"expected NeedsAnswers, got {type(exc).__name__}: {exc}")

    pytest.fail(
        f"expected NeedsAnswers for one-date+measure calendar, but confirm returned: "
        f"problems={result.get('problems')!r}; external_calendar={_external_has_calendar(ws, 'holidays')}"
    )


def test_two_unordered_dates_asks_user(tmp_path):
    """Two date columns not in start<=end order: NeedsAnswers, no crash."""
    rng = _rng()
    cal = pd.DataFrame({
        "event_name": ["Event A", "Event B", "Event C", "Event D"],
        "created_at": ["2025-01-15", "2025-02-20", "2025-03-10", "2025-04-05"],
        "updated_at": ["2025-01-10", "2025-02-25", "2025-03-05", "2025-04-10"],
    })
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "events": cal})
    assert "start_end" not in d["tables"]["events"]
    assert set(d["tables"]["events"]["date_columns"]) == {"created_at", "updated_at"}

    ws = tmp_path / "ws"
    try:
        result = intake.confirm(ws, _base_answers("events", event_text="event_name"))
    except intake.NeedsAnswers as need:
        q_text = " ".join(str(q) for q in need.questions)
        assert "created_at" in q_text or "updated_at" in q_text, (
            f"question should list candidate date columns, got: {need.questions}"
        )
        assert not _external_has_calendar(ws, "events")
        return
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"expected NeedsAnswers, got {type(exc).__name__}: {exc}")

    pytest.fail(f"expected NeedsAnswers for unordered dates, but confirm returned: {result!r}")


def test_no_date_columns_asks_user(tmp_path):
    """No date columns chosen as calendar: NeedsAnswers, no crash."""
    rng = _rng()
    cal = pd.DataFrame({
        "holiday_name": ["New Year", "Spring Festival", "Labor Day"],
        "description": ["First day of year", "Chinese new year", "Workers day"],
    })
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "textonly": cal})
    assert d["tables"]["textonly"]["date_columns"] == []
    assert "start_end" not in d["tables"]["textonly"]

    ws = tmp_path / "ws"
    try:
        result = intake.confirm(ws, _base_answers("textonly"))
    except intake.NeedsAnswers as need:
        q_text = " ".join(str(q).lower() for q in need.questions)
        assert "start" in q_text or "end" in q_text or "date" in q_text, (
            f"question should mention missing dates, got: {need.questions}"
        )
        assert not _external_has_calendar(ws, "textonly")
        return
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"expected NeedsAnswers, got {type(exc).__name__}: {exc}")

    pytest.fail(f"expected NeedsAnswers for no-date calendar, but confirm returned: {result!r}")


def test_start_end_calendar_regression_guard(tmp_path):
    """Regression guard (already green on 2580dc4): normal start<=end calendar unchanged."""
    rng = _rng()
    cal = pd.DataFrame({
        "holiday_name": ["New Year", "Spring Festival", "Labor Day", "National Day"],
        "start_date": ["2025-01-01", "2025-01-29", "2025-05-01", "2025-10-01"],
        "end_date": ["2025-01-01", "2025-01-31", "2025-05-03", "2025-10-07"],
    })
    sales = _sales_table(rng)
    d = _init(tmp_path, {"sales": sales, "holidays": cal})

    assert d["tables"]["holidays"]["start_end"] == ["start_date", "end_date"]
    assert d["tables"]["holidays"]["suggested_kind"] == "calendar"

    ws = tmp_path / "ws"
    result = _confirm_catching(ws, _base_answers("holidays"))
    assert "problems" in result

    w = Workspace(ws)
    ext = w.external.specs.get("holidays")
    assert ext is not None
    assert ext["role"] == "calendar"
    assert ext["rename"]["holiday_name"] == "name"
    assert ext["rename"]["start_date"] == "start"
    assert ext["rename"]["end_date"] == "end"

    records = w.external.frame("holidays").to_dict("records")
    assert len(records) == 4
    for rec in records:
        assert "name" in rec and "start" in rec and "end" in rec
    days = qualify.holiday_days(records)
    # New Year 1 + Spring Festival 3 + Labor Day 3 + National Day 7 = 14
    assert len(days) == 14
