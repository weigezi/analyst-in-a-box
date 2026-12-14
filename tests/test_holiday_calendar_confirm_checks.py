"""Holiday calendar confirm must re-read rows before writing; second-pass checks for PR #24.

Covers (fictional tables only):
  1. Start/end columns swapped → NeedsAnswers (no silent success).
  2. Start/end filled as the same column → one-row-per-day; run day count matches hand count.
  3. One date column and no name-like text column → NeedsAnswers.
  4. Exact duplicate same-name same-day rows → counted once; confirm reports 1 dropped row (zh+en).
  5. Two different names on the same day → both kept; qualify row-accum and set-dedup agree per name.
  6. E2E confirm→run with exact same-day duplicates → calendar_alignment not misaligned.
  7. Empty holiday names must not become the string 'nan'; confirm output mentions empty names.

Failures must land on assertions: unexpected exceptions become pytest.fail.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake, qualify
from aib.qualify import _days, d as qd
from aib.run import run
from aib.workspace import Workspace


def _rng():
    return np.random.default_rng(42)


def _init(tmp_path, frames, main=None, lang="en"):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    for name, df in frames.items():
        df.to_csv(folder / f"{name}.csv", index=False)
    return intake.init([folder], tmp_path / "ws", lang=lang, main=main)


def _sales_covering(rng, start="2024-01-01", periods=800):
    days = pd.date_range(start, periods=periods, freq="D")
    return pd.DataFrame({
        "day": days,
        "order_id": np.arange(len(days)),
        "amount": rng.uniform(10, 200, len(days)).round(2),
    })


def _base_answers(calendar_table, event_text="holiday_name", **extra):
    return {
        f"kind:{calendar_table}": "calendar",
        f"event_text:{calendar_table}": event_text,
        "date_column": "day",
        "measure_columns": ["amount"],
        "measure_roles": {"amount": "amount"},
        "order_id": "order_id",
        "dimensions": [],
        **extra,
    }


def _confirm_catching(ws, answers):
    try:
        return intake.confirm(ws, answers)
    except intake.NeedsAnswers:
        raise
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"confirm raised {type(exc).__name__}: {exc}")


def _external_has_calendar(ws, table):
    if not (ws / "project.yaml").exists():
        return False
    project = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8")) or {}
    ext = project.get("external") or {}
    return table in ext and (ext[table] or {}).get("role") == "calendar"


def _name_strings(records):
    out = []
    for rec in records:
        name = rec.get("name")
        if name is None or (isinstance(name, float) and pd.isna(name)):
            out.append("")
        else:
            out.append(str(name))
    return out


def _per_name_row_vs_set(records, window):
    """Compare qualify's row-accumulation count with set-union count, per holiday name."""
    wdays = _days(qd(window[0]), qd(window[1]))
    by_name_rows: dict[str, list] = {}
    for h in records:
        by_name_rows.setdefault(str(h["name"]), []).append(h)
    row_counts, set_counts = {}, {}
    for name, rows in by_name_rows.items():
        row_counts[name] = sum(len(_days(qd(h["start"]), qd(h["end"])) & wdays) for h in rows)
        set_counts[name] = len(qualify.holiday_days(rows) & wdays)
    return row_counts, set_counts


# ---------------------------------------------------------------------------
# 1. Start/end swapped → re-ask, no confirm success
# ---------------------------------------------------------------------------

def test_swapped_start_end_asks_again(tmp_path):
    rng = _rng()
    cal = pd.DataFrame({
        "holiday_name": ["Winter Fair", "Spring Fair"],
        "created_at": ["2025-01-15", "2025-02-20"],
        "updated_at": ["2025-01-10", "2025-02-25"],
    })
    sales = _sales_covering(rng)
    d = _init(tmp_path, {"sales": sales, "events": cal})
    assert "start_end" not in d["tables"]["events"]

    ws = tmp_path / "ws"
    answers = _base_answers(
        "events",
        event_text="holiday_name",
        **{"calendar_start:events": "created_at", "calendar_end:events": "updated_at"},
    )
    try:
        result = intake.confirm(ws, answers)
    except intake.NeedsAnswers as need:
        assert need.ids, f"NeedsAnswers should list question ids, got {need.ids!r}"
        assert not _external_has_calendar(ws, "events"), (
            "external must not write calendar when start is after end on a row"
        )
        return
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"expected NeedsAnswers for swapped start/end, got {type(exc).__name__}: {exc}")

    pytest.fail(
        f"expected NeedsAnswers when start/end are swapped, but confirm returned: "
        f"problems={result.get('problems')!r}; external_calendar={_external_has_calendar(ws, 'events')}"
    )


# ---------------------------------------------------------------------------
# 2. Start/end same column → one-row-per-day; run day count = hand count
# ---------------------------------------------------------------------------

# Hand count: Blue Day 2025-03-01, Green Day 2025-03-02..03 → 1+2 = 3
SAME_COL_HAND_DAYS = 3


def test_same_start_end_column_is_single_day_and_runnable(tmp_path):
    rng = _rng()
    # Mixed created/updated order so init does not auto-detect start_end; user answers both keys.
    cal = pd.DataFrame({
        "holiday_name": ["Blue Day", "Green Day", "Green Day"],
        "created_at": ["2025-03-01", "2025-03-02", "2025-03-03"],
        "updated_at": ["2025-02-28", "2025-03-20", "2025-02-01"],
    })
    sales = _sales_covering(rng)
    d = _init(tmp_path, {"sales": sales, "events": cal})
    assert "start_end" not in d["tables"]["events"]

    ws = tmp_path / "ws"
    answers = _base_answers(
        "events",
        event_text="holiday_name",
        **{"calendar_start:events": "created_at", "calendar_end:events": "created_at"},
    )
    result = _confirm_catching(ws, answers)
    assert _external_has_calendar(ws, "events")

    try:
        w = Workspace(ws)
        frame = w.external.frame("events")
        records = frame.to_dict("records")
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"runtime calendar read raised {type(exc).__name__}: {exc}")

    assert len(records) == 3
    for rec in records:
        assert "name" in rec and "start" in rec and "end" in rec, f"missing keys in {rec}"
        assert str(rec["start"])[:10] == str(rec["end"])[:10], f"expected start==end, got {rec}"

    try:
        days = qualify.holiday_days(records)
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"holiday_days raised {type(exc).__name__}: {exc}")
    assert len(days) == SAME_COL_HAND_DAYS, (
        f"hand-calculated days is {SAME_COL_HAND_DAYS}, got {len(days)}"
    )

    try:
        s = run(
            w,
            {"metric": "amount", "current": ["2025-03-01", "2025-03-07"], "base": ["2024-03-01", "2024-03-07"]},
            write=False,
        )
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"run raised {type(exc).__name__}: {exc}")
    assert "qualify" in s and "calendar" in s["qualify"]


# ---------------------------------------------------------------------------
# 3. Date-only table, no name-like column → NeedsAnswers
# ---------------------------------------------------------------------------

def test_date_only_no_name_column_asks_again(tmp_path):
    rng = _rng()
    cal = pd.DataFrame({"date": ["2025-01-01", "2025-01-02", "2025-05-01"]})
    sales = _sales_covering(rng)
    d = _init(tmp_path, {"sales": sales, "holidays": cal})
    assert d["tables"]["holidays"]["date_columns"] == ["date"]
    assert d["tables"]["holidays"]["word_columns"] == []

    ws = tmp_path / "ws"
    try:
        result = intake.confirm(ws, _base_answers("holidays"))
    except intake.NeedsAnswers as need:
        assert need.ids, f"NeedsAnswers should list question ids, got {need.ids!r}"
        assert not _external_has_calendar(ws, "holidays"), (
            "external must not write calendar when there is no name-like column"
        )
        return
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"expected NeedsAnswers for date-only calendar, got {type(exc).__name__}: {exc}")

    pytest.fail(
        f"expected NeedsAnswers when calendar has no name column, but confirm returned: "
        f"problems={result.get('problems')!r}; external_calendar={_external_has_calendar(ws, 'holidays')}"
    )


# ---------------------------------------------------------------------------
# 4. Exact duplicate same-name same-day → once; confirm says dropped 1 (zh+en)
# ---------------------------------------------------------------------------

def test_exact_duplicate_same_day_counted_once_and_reported(tmp_path):
    rng = _rng()
    cal = pd.DataFrame({
        "holiday_name": ["New Year", "New Year", "Labor Day"],
        "date": ["2025-01-01", "2025-01-01", "2025-05-01"],
    })
    sales = _sales_covering(rng)
    # Chinese confirm output so both zh and en drop messages are present in problems.
    _init(tmp_path, {"sales": sales, "holidays": cal}, lang="zh")
    ws = tmp_path / "ws"
    result = _confirm_catching(ws, _base_answers("holidays"))

    problems = [str(p) for p in (result.get("problems") or [])]
    blob = "\n".join(problems)
    assert any("1" in p and ("丢" in p or "重复" in p or "去重" in p) for p in problems), (
        f"expected Chinese note that 1 duplicate row was dropped, got: {problems}"
    )
    assert any(
        ("1" in p and ("drop" in p.lower() or "duplicate" in p.lower() or "dedup" in p.lower()))
        for p in problems
    ), f"expected English note that 1 duplicate row was dropped, got: {problems}"
    # Keep an explicit bilingual presence check tied to the count.
    assert "1" in blob

    w = Workspace(ws)
    records = w.external.frame("holidays").to_dict("records")
    assert len(records) == 2, f"expected 2 rows after dedup, got {len(records)}: {records}"
    days = qualify.holiday_days(records)
    assert len(days) == 2


# ---------------------------------------------------------------------------
# 5. Two different names on the same day → both kept; qualify methods agree
# ---------------------------------------------------------------------------

def test_two_different_names_same_day_kept_and_qualify_counts_agree(tmp_path):
    rng = _rng()
    # Same calendar day, two distinct holiday names — not exact duplicate rows.
    cal = pd.DataFrame({
        "holiday_name": [
            "City Day", "Harbor Day",
            "City Day", "Harbor Day",
        ],
        "date": [
            "2025-01-01", "2025-01-01",
            "2024-01-01", "2024-01-01",
        ],
    })
    sales = _sales_covering(rng)
    _init(tmp_path, {"sales": sales, "holidays": cal})
    ws = tmp_path / "ws"
    _confirm_catching(ws, _base_answers("holidays"))

    w = Workspace(ws)
    records = w.external.frame("holidays").to_dict("records")
    names = sorted(_name_strings(records))
    assert names.count("City Day") == 2 and names.count("Harbor Day") == 2, (
        f"both distinct names must be kept on the shared day, got: {records}"
    )
    assert len(records) == 4

    base = ("2024-01-01", "2024-01-07")
    current = ("2025-01-01", "2025-01-07")
    al_both = qualify.calendar_alignment(records, base, current)
    assert al_both["holiday_misaligned"] is False

    # Same conclusion as a calendar that only has one of the two names.
    one_name = [r for r in records if str(r["name"]) == "City Day"]
    al_one = qualify.calendar_alignment(one_name, base, current)
    assert al_one["holiday_misaligned"] == al_both["holiday_misaligned"]

    row_counts, set_counts = _per_name_row_vs_set(records, current)
    assert row_counts == set_counts, (
        "qualify row-accumulation and set-dedup must agree per name after confirm read; "
        f"row={row_counts} set={set_counts}. If they still differ, the bug is in qualify itself."
    )
    row_counts_b, set_counts_b = _per_name_row_vs_set(records, base)
    assert row_counts_b == set_counts_b, (
        f"qualify methods disagree on base window: row={row_counts_b} set={set_counts_b}"
    )

    s = run(w, {"metric": "amount", "current": list(current), "base": list(base)}, write=False)
    assert s["qualify"]["holiday_misaligned"] is False
    assert s["qualify"]["calendar"]["holiday_misaligned"] is False


# ---------------------------------------------------------------------------
# 6. E2E: exact duplicates must not create false calendar misalignment
# ---------------------------------------------------------------------------

def test_e2e_duplicate_rows_do_not_false_misalign(tmp_path):
    rng = _rng()
    # Duplicate New Year on 2025-01-01 would inflate current_days to 2 vs base 1 without dedup.
    cal = pd.DataFrame({
        "holiday_name": ["New Year", "New Year", "New Year"],
        "date": ["2025-01-01", "2025-01-01", "2024-01-01"],
    })
    sales = _sales_covering(rng)
    _init(tmp_path, {"sales": sales, "holidays": cal})
    ws = tmp_path / "ws"
    result = _confirm_catching(ws, _base_answers("holidays"))
    assert _external_has_calendar(ws, "holidays")

    w = Workspace(ws)
    records = w.external.frame("holidays").to_dict("records")
    assert len(records) == 2, f"expected deduped rows, got {records}"

    s = run(
        w,
        {"metric": "amount", "current": ["2025-01-01", "2025-01-07"], "base": ["2024-01-01", "2024-01-07"]},
        write=False,
    )
    assert s["qualify"]["holiday_misaligned"] is False, (
        f"exact duplicate same-day rows must not create false holiday misalignment; "
        f"calendar={s['qualify'].get('calendar')!r}"
    )
    # Report wording for misalignment (zh); must not appear when aligned.
    from aib import report
    zh = report.render(w, s, "zh")
    assert "节假日对不齐" not in zh, f"report must not say 节假日对不齐 when aligned, got excerpt in problems/result"


# ---------------------------------------------------------------------------
# 7. Empty names must not become the string 'nan'
# ---------------------------------------------------------------------------

def test_empty_holiday_name_not_string_nan(tmp_path):
    rng = _rng()
    cal = pd.DataFrame({
        "holiday_name": [None, "", "Labor Day"],
        "date": ["2025-01-01", "2025-01-02", "2025-05-01"],
    })
    sales = _sales_covering(rng)
    _init(tmp_path, {"sales": sales, "holidays": cal}, lang="zh")
    ws = tmp_path / "ws"
    result = _confirm_catching(ws, _base_answers("holidays"))

    problems = [str(p) for p in (result.get("problems") or [])]
    assert any("空" in p or "缺" in p for p in problems), (
        f"expected Chinese confirm note about empty names, got: {problems}"
    )
    assert any("empty" in p.lower() for p in problems), (
        f"expected English confirm note about empty names, got: {problems}"
    )

    w = Workspace(ws)
    records = w.external.frame("holidays").to_dict("records")
    for name in _name_strings(records):
        assert "nan" not in name.lower(), f"empty name must not become string 'nan', got {name!r} in {records}"
