"""A date written 03/04/2026 can mean 4 March or 3 April. The table is read month-first (the reader's default); the evidence
names every date column holding such values: how many, and examples with both readings, so the AI or the user decides.

A value that reads the same either way (05/05/2026) or only one way (13/04/2026) is not ambiguous and is not listed.
Every table is invented here (nothing is read from outside tmp_path); no real table or column name is used.
"""

import json

import pandas as pd

from aib import cli, intake


def _table(path, extra=None, n=300):
    """ISO dates everywhere except the rows in `extra` = {row index: raw text}."""
    extra = extra or {}
    days = pd.date_range("2026-01-01", periods=60, freq="D")
    rows = [{"order_no": i + 1, "placed_on": extra.get(i, days[i % 60].strftime("%Y-%m-%d")), "area": "NS"[i % 2],
             "paid": 10 + i % 7} for i in range(n)]
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _entry(d, column="placed_on"):
    hits = [e for e in d["ambiguous_dates"] if e["column"] == column]
    assert len(hits) == 1, d["ambiguous_dates"]
    return hits[0]


def test_dates_that_read_two_ways_are_named_with_both_readings(tmp_path):
    f = _table(tmp_path / "t.csv", {10: "03/04/2026", 11: "03/04/2026", 12: "13/04/2026", 13: "05/05/2026", 14: "02/01/2026"})
    d = intake.init([f], tmp_path / "ws", lang="en")
    e = _entry(d)
    assert e["table"] == "t" and e["ambiguous_count"] == 3 and e["of_rows"] == 300 and e["read_as"] == "month_first"
    ex = {x["raw"]: x for x in e["examples"]}
    assert set(ex) == {"03/04/2026", "02/01/2026"}
    assert ex["03/04/2026"] == {"raw": "03/04/2026", "count": 2, "read_as": "2026-03-04", "other_reading": "2026-04-03"}


def test_the_table_is_still_read_month_first_and_nothing_is_dropped(tmp_path):
    f = _table(tmp_path / "t.csv", {10: "03/04/2026"})
    d = intake.init([f], tmp_path / "ws", lang="en")
    assert d["tables"]["t"]["rows"] == 300
    assert d["unparsed_dates"] == []          # it did parse: the question is which reading, not whether


def test_a_date_that_reads_one_way_or_the_same_way_is_not_listed(tmp_path):
    f = _table(tmp_path / "t.csv", {10: "13/04/2026", 11: "05/05/2026"})
    assert intake.init([f], tmp_path / "ws", lang="en")["ambiguous_dates"] == []


def test_an_iso_only_column_has_no_ambiguity_entry(tmp_path):
    assert intake.init([_table(tmp_path / "t.csv")], tmp_path / "ws", lang="en")["ambiguous_dates"] == []


def test_cli_init_and_confirm_carry_the_ambiguity_evidence(tmp_path, capsys):
    f = _table(tmp_path / "t.csv", {10: "03/04/2026"})
    cli.main(["init", str(f), "--workspace", str(tmp_path / "ws"), "--lang", "en"])
    assert json.loads(capsys.readouterr().out)["ambiguous_dates"][0]["ambiguous_count"] == 1
    answers = {"date_column": "placed_on", "measure_columns": ["paid"], "measure_roles": {"paid": "amount"},
               "order_id": "order_no", "template": "orders", "north_star": "paid", "dimensions": ["area"]}
    out = intake.confirm(tmp_path / "ws", answers)
    assert out["ambiguous_dates"][0]["ambiguous_count"] == 1
