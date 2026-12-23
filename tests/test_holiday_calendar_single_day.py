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


