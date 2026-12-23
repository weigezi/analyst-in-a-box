"""Other date formats and other column names behave the same way; a table whose date column is entirely empty still stops
with its plain-words message, and that message carries the evidence (columns that are entirely empty, and the unparsed-date
entries): evidence only, nothing new is blocked.

Every table is invented here (nothing is read from outside tmp_path); no real table or column name is used.
"""

import pandas as pd
import pytest

from aib import intake


def _table(path, date_col, fmt, missing="-", n=300):
    days = pd.date_range("2026-01-01 08:30:00", periods=60, freq="D")
    vals = [days[i % 60].strftime(fmt) for i in range(n)]
    vals[1], vals[4] = missing, missing
    pd.DataFrame({"row_id": range(n), date_col: vals, "grp": ["x", "y"] * (n // 2), "amt": [5 + i % 9 for i in range(n)]}).to_csv(path, index=False)
    return path


@pytest.mark.parametrize("col", ["ordered_at", "dt", "when_booked", "period_start"])
@pytest.mark.parametrize("fmt", ["%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"])
def test_renamed_date_columns_and_iso_formats_give_the_same_evidence(tmp_path, col, fmt):
    d = intake.init([_table(tmp_path / "t.csv", col, fmt)], tmp_path / "ws", lang="en")
    assert col in d["tables"]["t"]["date_columns"]
    e = [x for x in d["unparsed_dates"] if x["column"] == col]
    assert len(e) == 1 and e[0]["unparsed_count"] == 2 and e[0]["parsed_count"] == 298 and e[0]["examples"] == ["-"]
    assert d["ambiguous_dates"] == []


def test_year_first_slash_dates_are_not_called_ambiguous(tmp_path):
    f = _table(tmp_path / "t.csv", "placed", "%Y-%m-%d")
    df = pd.read_csv(f)
    df.loc[10, "placed"] = "2026/03/04"
    df.to_csv(f, index=False)
    d = intake.init([f], tmp_path / "ws", lang="en")
    assert d["ambiguous_dates"] == []


def test_an_entirely_empty_date_column_names_itself_in_the_no_time_axis_evidence(tmp_path):
    n = 120
    f = tmp_path / "t.csv"
    pd.DataFrame({"row_id": range(n), "placed": [None] * n, "grp": ["x", "y"] * (n // 2), "amt": [5 + i % 9 for i in range(n)]}).to_csv(f, index=False)
    with pytest.raises(intake.NoTimeAxis) as e:
        intake.init([f], tmp_path / "ws", lang="en")
    assert e.value.evidence["empty_columns"] == [{"table": "t", "column": "placed", "rows": n}]
    assert e.value.evidence["unparsed_dates"] == []
    assert "placed" in str(e.value)


def test_the_no_time_axis_message_stays_the_same_when_there_is_nothing_to_add(tmp_path):
    f = tmp_path / "t.csv"
    pd.DataFrame({"grp": ["x", "y"] * 50, "amt": range(100)}).to_csv(f, index=False)
    with pytest.raises(intake.NoTimeAxis) as e:
        intake.init([f], tmp_path / "ws", lang="en")
    assert e.value.evidence == {"empty_columns": [], "unparsed_dates": []}
    assert "none of the tables has a date column" in str(e.value)
