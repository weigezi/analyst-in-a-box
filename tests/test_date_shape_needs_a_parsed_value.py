"""A date column is a column in which at least one value is actually read as a date.

A label that merely starts like a date ("<ISO date> <some text>") is not read as one, so a categorical column of such labels
stays a word column: it stays a dimension choice and a reversal-column choice, and no extra date question appears for it.
No share of readable values decides anything: one value that reads as a date is enough.

Every table is invented here (nothing is read from outside tmp_path); no real table or column name is used.
"""

import pandas as pd
import pytest

from aib import intake

LABELS = ["2026-11-11 big sale", "2026-06-18 mid-year", "2026-12-12 year end", "2026-03-08 spring"]


def _table(path, labels=None, n=300):
    labels = labels or LABELS
    days = pd.date_range("2026-01-01", periods=60, freq="D")
    pd.DataFrame({"order_no": range(n), "placed_on": [days[i % 60].strftime("%Y-%m-%d") for i in range(n)],
                  "campaign": [labels[i % len(labels)] for i in range(n)], "area": ["N", "S"] * (n // 2),
                  "paid": [5 + i % 9 for i in range(n)]}).to_csv(path, index=False)
    return path


def _values(q):
    return [o["value"] if isinstance(o, dict) else o for o in q["options"]]


def _q(d, qid):
    return next(q for q in d["questions"] if q["id"] == qid)


def test_labels_that_start_like_a_date_stay_a_word_column(tmp_path):
    d = intake.init([_table(tmp_path / "t.csv")], tmp_path / "ws", lang="en")
    t = d["tables"]["t"]
    assert "campaign" not in t["date_columns"] and "campaign" in t["word_columns"]
    assert [e for e in d["unparsed_dates"] if e["column"] == "campaign"] == []
    assert [e for e in d["ambiguous_dates"] if e["column"] == "campaign"] == []


def test_they_stay_in_the_dimension_and_reversal_column_options_and_add_no_date_question(tmp_path):
    d = intake.init([_table(tmp_path / "t.csv")], tmp_path / "ws", lang="en")
    assert "campaign" in _values(_q(d, "dimensions"))
    assert "campaign" in _values(_q(d, "reversal_column"))
    assert _values(_q(d, "date_column")) == ["placed_on"]


def test_one_value_that_really_reads_as_a_date_is_still_enough(tmp_path):
    labels = LABELS + ["2026-05-05"]       # one plain date among the labels: that value reads, the column is a date column
    d = intake.init([_table(tmp_path / "t.csv", labels)], tmp_path / "ws", lang="en")
    assert "campaign" in d["tables"]["t"]["date_columns"]
    e = next(x for x in d["unparsed_dates"] if x["column"] == "campaign")
    assert e["parsed_count"] == 60 and e["unparsed_count"] == 240


@pytest.mark.parametrize("word", ["待定", "??", "0000-00-00", "pending review"])
def test_other_spellings_of_a_missing_date_are_counted_not_hidden(tmp_path, word):
    days = pd.date_range("2026-01-01", periods=60, freq="D")
    vals = [days[i % 60].strftime("%Y-%m-%d") for i in range(300)]
    vals[0], vals[2] = word, word
    f = tmp_path / "t.csv"
    pd.DataFrame({"order_no": range(300), "shipped_on": vals, "area": ["N", "S"] * 150, "paid": [5 + i % 9 for i in range(300)]}).to_csv(f, index=False)
    d = intake.init([f], tmp_path / "ws", lang="en")
    assert "shipped_on" in d["tables"]["t"]["date_columns"]
    e = next(x for x in d["unparsed_dates"] if x["column"] == "shipped_on")
    assert e["parsed_count"] == 298 and e["unparsed_count"] == 2 and e["examples"] == [word]
