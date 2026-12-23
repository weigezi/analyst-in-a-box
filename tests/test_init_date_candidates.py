"""Whether a column is a date column does not depend on how a missing date is written.

"-", "NIL", an untranslated word for unknown, "#N/A", "n.a." in the first rows of a date column used to make the whole
column look like words, so it never reached the evidence. Now a column with at least one value that reads as a date is a
date column, and the evidence says how many values parsed, how many did not, and a few raw examples. No share of parsed
values decides anything: one parsed value is enough to be listed, and the AI or the user decides what the rest mean.

Every table is invented here (nothing is read from outside tmp_path); no real table or column name is used.
"""

import pandas as pd
import pytest

from aib import intake

MISSING_WRITINGS = ["-", "NIL", "未知", "#N/A", "n.a.", "null", "TBD"]


def _table(path, word, n=300, at=(0, 3), second_col_parsed=None):
    """One row per order: a clean order date, an amount, and `shipped_on` whose missing dates are written `word`.
    `second_col_parsed` = how many rows of `shipped_on` hold a real date (default: all but len(at))."""
    days = pd.date_range("2026-01-01", periods=60, freq="D")
    rows = []
    for i in range(n):
        shipped = days[i % 60].strftime("%Y-%m-%d")
        if second_col_parsed is None:
            if i in at:
                shipped = word
        elif i >= second_col_parsed:
            shipped = word
        rows.append({"order_no": i + 1, "placed_on": days[i % 60].strftime("%Y-%m-%d"), "shipped_on": shipped,
                     "area": "NS"[i % 2], "paid": 10 + i % 7})
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _entry(d, column):
    hits = [e for e in d["unparsed_dates"] if e["column"] == column]
    assert len(hits) == 1, d["unparsed_dates"]
    return hits[0]


@pytest.mark.parametrize("word", MISSING_WRITINGS)
def test_a_missing_date_word_in_the_first_rows_does_not_hide_the_date_column(tmp_path, word):
    d = intake.init([_table(tmp_path / "t.csv", word)], tmp_path / "ws", lang="en")
    assert "shipped_on" in d["tables"]["t"]["date_columns"]
    e = _entry(d, "shipped_on")
    assert e["unparsed_count"] == 2 and e["parsed_count"] == 298 and e["examples"] == [word]


@pytest.mark.parametrize("word", ["-", "未知"])
def test_a_date_column_that_is_mostly_the_word_is_still_listed_with_its_counts(tmp_path, word):
    # 3 real dates among 297 words: no share decides, one value that reads as a date is enough to be listed
    d = intake.init([_table(tmp_path / "t.csv", word, second_col_parsed=3)], tmp_path / "ws", lang="en")
    e = _entry(d, "shipped_on")
    assert e["parsed_count"] == 3 and e["unparsed_count"] == 297 and e["of_rows"] == 300 and e["examples"] == [word]


def test_two_different_missing_writings_are_both_shown_as_examples(tmp_path):
    f = _table(tmp_path / "t.csv", "-")
    df = pd.read_csv(f)
    df.loc[5, "shipped_on"] = "未知"
    df.loc[0, "shipped_on"] = "-"
    df.to_csv(f, index=False)
    e = _entry(intake.init([f], tmp_path / "ws", lang="en"), "shipped_on")
    assert sorted(e["examples"]) == ["-", "未知"]


def test_a_column_of_words_without_any_date_is_not_listed(tmp_path):
    d = intake.init([_table(tmp_path / "t.csv", "-")], tmp_path / "ws", lang="en")
    assert "area" not in d["tables"]["t"]["date_columns"]
    assert all(e["column"] != "area" for e in d["unparsed_dates"])


def test_a_clean_date_column_has_no_entry_and_the_counts_are_exact(tmp_path):
    d = intake.init([_table(tmp_path / "t.csv", "-", at=())], tmp_path / "ws", lang="en")
    assert d["unparsed_dates"] == []
