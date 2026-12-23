"""Counterexamples for onboarding (fictional data only): change a data type.

A number kept as text, a mix of date formats or text in a date column, or numbers in a dimension column must not
make onboarding ask more questions, pre-pick an answer, or stop. The shape it found is given as evidence only.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import pytest

from aib import intake

PREPICK_KEYS = ("suggested", "default", "recommended", "preselected", "answer", "selected")


def _base_frame(n: int = 60) -> pd.DataFrame:
    """Fictional orders: one id, one date, two words columns, three numbers (one mostly zero)."""
    d0 = dt.date(2025, 1, 1)
    rows = []
    for i in range(1, n + 1):
        rows.append(
            {
                "tx_id": i,
                "order_date": (d0 + dt.timedelta(days=i)).isoformat(),
                "region": ["North", "South", "East", "West"][i % 4],
                "channel": ["Web", "App", "Store"][i % 3],
                "net_sales": 100.0 + (i % 7) * 15.0,
                "unit_qty": 2 + (i % 6),
                "refund_amt": 10.0 if i % 10 == 0 else 0.0,
            }
        )
    return pd.DataFrame(rows)


def _init(df: pd.DataFrame, root: Path, name: str = "fictional_sales.csv", lang: str = "en") -> dict:
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    df.to_csv(path, index=False)
    return intake.init([path], root / "ws", lang=lang)


def _ids(out: dict) -> list[str]:
    return [q["id"] for q in out["questions"]]


def _baseline_ids(tmp_path) -> list[str]:
    return _ids(_init(_base_frame(), tmp_path / "base"))


def _no_prepick(out: dict) -> None:
    for q in out["questions"]:
        for key in PREPICK_KEYS:
            assert key not in q, f"{q['id']} must not pre-pick ({key})"


def _shape_evidence(out: dict) -> dict[str, str]:
    return {p["column"]: p["shape"] for p in out["joined_profile"] if isinstance(p, dict)}


def _evidence_is_about_real_columns(out: dict, df: pd.DataFrame) -> None:
    for q in out["questions"]:
        assert q["evidence"]["columns"], q["id"]
        assert set(q["evidence"]["columns"]) <= set(df.columns)
        assert q["evidence"]["sample_size"] == len(df)


def test_numbers_written_as_text_with_separators_do_not_add_or_pick(tmp_path):
    base_ids = _baseline_ids(tmp_path)
    df = _base_frame()
    df["net_sales"] = df["net_sales"].map(lambda v: f"{v * 100:,.2f}")
    out = _init(df, tmp_path / "var")
    assert set(_ids(out)) <= set(base_ids)
    assert len(out["questions"]) <= len(base_ids)
    _no_prepick(out)
    _evidence_is_about_real_columns(out, df)
    assert "net_sales" in _shape_evidence(out), "the shape of the text-number column is given as evidence"


def test_numbers_with_unit_words_do_not_add_or_pick(tmp_path):
    base_ids = _baseline_ids(tmp_path)
    df = _base_frame()
    df["unit_qty"] = df["unit_qty"].map(lambda v: f"{v} units")
    out = _init(df, tmp_path / "var")
    assert set(_ids(out)) <= set(base_ids)
    _no_prepick(out)
    _evidence_is_about_real_columns(out, df)
    assert "unit_qty" in _shape_evidence(out)


def test_text_in_an_iso_date_column_is_evidence_not_a_new_question(tmp_path):
    base_ids = _baseline_ids(tmp_path)
    df = _base_frame()
    df.loc[::7, "order_date"] = "n/a"
    out = _init(df, tmp_path / "var")
    assert _ids(out) == base_ids
    _no_prepick(out)
    rows = [e for e in out["unparsed_dates"] if e["column"] == "order_date"]
    assert len(rows) == 1
    assert rows[0]["unparsed_count"] == len(df.iloc[::7])
    assert "n/a" in rows[0]["examples"]


# Known limit, not fixed in this branch: a column counts as a date only when every value is ISO (YYYY-MM-DD ...)
# (draft._kind, shared with the older pipeline). Other formats leave the table without a time axis. Changing that
# needs a decision of its own, so these stay strict xfail until it is made; when the shape rule changes they turn
# into failures (XPASS) and the marker must be removed.
NON_ISO_DATE_LIMIT = pytest.mark.xfail(
    strict=True,
    reason="date shape is ISO-only in draft._kind (shared module); a non-ISO format leaves no time axis",
)


@NON_ISO_DATE_LIMIT
@pytest.mark.parametrize("fmt", ["%m/%d/%Y", "%d %b %Y"])
def test_one_non_iso_date_format_does_not_stop_onboarding_or_add_questions(tmp_path, fmt):
    base_ids = _baseline_ids(tmp_path)
    df = _base_frame()
    df["order_date"] = [pd.Timestamp(v).strftime(fmt) for v in df["order_date"]]
    out = _init(df, tmp_path / "var")
    assert _ids(out) == base_ids
    _no_prepick(out)


@NON_ISO_DATE_LIMIT
def test_a_mix_of_date_formats_does_not_stop_onboarding_or_add_questions(tmp_path):
    base_ids = _baseline_ids(tmp_path)
    df = _base_frame()
    fmts = ["%Y-%m-%d", "%m/%d/%Y", "%d %b %Y"]
    df["order_date"] = [pd.Timestamp(v).strftime(fmts[i % 3]) for i, v in enumerate(df["order_date"])]
    out = _init(df, tmp_path / "var")
    assert _ids(out) == base_ids
    _no_prepick(out)
    _evidence_is_about_real_columns(out, df)


def test_numbers_in_a_dimension_column_do_not_add_a_question_or_pick(tmp_path):
    base_ids = _baseline_ids(tmp_path)
    df = _base_frame()
    df["region"] = [i % 4 + 1 for i in range(len(df))]
    out = _init(df, tmp_path / "var")
    assert _ids(out) == base_ids
    _no_prepick(out)
    _evidence_is_about_real_columns(out, df)
    assert _shape_evidence(out)["region"] in {"number", "category"}
    listed = [q["id"] for q in out["questions"] if "region" in q["options"]]
    assert len(listed) == 1, f"the code column is listed once, as evidence of its shape: {listed}"


def test_numbers_mixed_with_words_in_a_dimension_column_keep_the_questions(tmp_path):
    base_ids = _baseline_ids(tmp_path)
    df = _base_frame()
    df["region"] = [(i % 4 + 1) if i % 2 else "North" for i in range(len(df))]
    out = _init(df, tmp_path / "var")
    assert _ids(out) == base_ids
    _no_prepick(out)
    _evidence_is_about_real_columns(out, df)
