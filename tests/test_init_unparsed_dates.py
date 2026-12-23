"""Init reads a table whose date column holds the literal word "null" (a database export writes a missing date so).

The tool does not guess, drop or default those values: the table is read, and the evidence names the column, how
many values could not be read as dates, and a few raw examples, so the AI (and the user) decide what they mean.

Every table is invented here (nothing is read from outside tmp_path); no real table or column name is used.
"""

import pandas as pd
import pytest

from aib import intake


def _table(path, n=300, bad=None, early=None):
    """One row per order: a real date column, a region, an amount. `bad` = {row index: raw date text}."""
    bad = bad or {}
    days = pd.date_range("2026-01-01", periods=60, freq="D")
    rows = []
    for i in range(n):
        d = bad.get(i, days[i % 60].strftime("%Y-%m-%d"))
        rows.append({"order_no": i + 1, "placed_on": d, "area": "NS"[i % 2], "paid": 10 + i % 7})
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _entry(draft, column="placed_on"):
    hits = [e for e in draft["unparsed_dates"] if e["column"] == column]
    assert len(hits) == 1, draft["unparsed_dates"]
    return hits[0]


def test_null_text_after_the_sampled_rows_does_not_crash_init(tmp_path):
    # the rows the shape check samples are all real dates; the word shows up later in the file
    f = _table(tmp_path / "t.csv", bad={250: "null", 260: "NULL", 270: "null"})
    d = intake.init([f], tmp_path / "ws", lang="en")
    assert d["main"] == "t"
    assert "placed_on" in d["tables"]["t"]["date_columns"]
    e = _entry(d)
    assert e["table"] == "t" and e["unparsed_count"] == 3
    assert sorted(e["examples"]) == ["NULL", "null"]


def test_null_text_among_the_first_rows_still_leaves_a_date_column(tmp_path):
    f = _table(tmp_path / "t.csv", bad={0: "null", 3: "null"})
    d = intake.init([f], tmp_path / "ws", lang="en")
    assert "placed_on" in d["tables"]["t"]["date_columns"]
    e = _entry(d)
    assert e["unparsed_count"] == 2 and e["examples"] == ["null"]


def test_any_unreadable_date_text_is_named_with_examples_not_dropped(tmp_path):
    bad = {i: f"soon-{i}" for i in range(210, 240)}
    f = _table(tmp_path / "t.csv", bad=bad)
    d = intake.init([f], tmp_path / "ws", lang="en")
    e = _entry(d)
    assert e["unparsed_count"] == 30
    assert 1 <= len(e["examples"]) <= 5 and all(x.startswith("soon-") for x in e["examples"])
    # the row count is untouched: nothing was removed to make the table readable
    assert d["tables"]["t"]["rows"] == 300


def test_a_clean_table_reports_no_unparsed_dates(tmp_path):
    d = intake.init([_table(tmp_path / "t.csv")], tmp_path / "ws", lang="en")
    assert d["unparsed_dates"] == []


def test_the_evidence_is_written_to_the_draft_file(tmp_path):
    import json
    f = _table(tmp_path / "t.csv", bad={260: "null"})
    intake.init([f], tmp_path / "ws", lang="en")
    saved = json.loads((tmp_path / "ws" / "draft.json").read_text(encoding="utf-8"))
    assert saved["unparsed_dates"][0]["unparsed_count"] == 1


def test_cli_init_prints_the_evidence(tmp_path, capsys):
    import json
    from aib import cli
    f = _table(tmp_path / "t.csv", bad={250: "null", 260: "null"})
    cli.main(["init", str(f), "--workspace", str(tmp_path / "ws"), "--lang", "en"])
    out = json.loads(capsys.readouterr().out)
    assert out["unparsed_dates"][0]["column"] == "placed_on" and out["unparsed_dates"][0]["unparsed_count"] == 2


def test_confirm_goes_through_and_repeats_the_evidence(tmp_path):
    f = _table(tmp_path / "t.csv", bad={250: "null", 260: "null"})
    ws = tmp_path / "ws"
    intake.init([f], ws, lang="en")
    answers = {"date_column": "placed_on", "measure_columns": ["paid"], "measure_roles": {"paid": "amount"},
               "order_id": "order_no", "template": "orders", "north_star": "paid", "dimensions": ["area"]}
    out = intake.confirm(ws, answers)
    assert out["unparsed_dates"][0]["unparsed_count"] == 2
    assert (ws / "model.yaml").exists()
