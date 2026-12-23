"""Counterexamples for onboarding (fictional data only): change a column.

Renaming metric / dimension / date columns, or moving a column to another position, must not change how many
questions onboarding asks or what kind they are, and the evidence must follow the new column names.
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

OLD_TO_NEW = {
    "tx_id": "k7",
    "order_date": "d_when",
    "region": "zz_a",
    "channel": "zz_b",
    "net_sales": "m_one",
    "unit_qty": "m_two",
    "refund_amt": "m_three",
}
# Names that look like another kind of column: each old name is now carried by a different kind of column.
NAME_TRAPS = {
    "tx_id": "row",
    "order_date": "amount",
    "region": "order_date_text",
    "channel": "revenue_id",
    "net_sales": "channel",
    "unit_qty": "region",
    "refund_amt": "customer_code",
}


def _variant_renamed(df):
    return df.rename(columns=OLD_TO_NEW), OLD_TO_NEW


def _variant_reversed(df):
    cols = list(df.columns)[::-1]
    return df[cols], {}


def _variant_shuffled(df):
    c = list(df.columns)
    return df[[c[3], c[5], c[0], c[1], c[6], c[2], c[4]]], {}


def _variant_renamed_and_reversed(df):
    out = df.rename(columns=OLD_TO_NEW)
    return out[list(out.columns)[::-1]], OLD_TO_NEW


def _variant_name_traps(df):
    return df.rename(columns=NAME_TRAPS), NAME_TRAPS


VARIANTS = {
    "renamed": _variant_renamed,
    "reversed": _variant_reversed,
    "shuffled": _variant_shuffled,
    "renamed_and_reversed": _variant_renamed_and_reversed,
    "name_traps": _variant_name_traps,
}


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_changed_columns_keep_question_count_and_kinds_and_evidence_follows(tmp_path, variant):
    base_df = _base_frame()
    base = _init(base_df, tmp_path / "base")
    new_df, mapping = VARIANTS[variant](base_df)
    new = _init(new_df, tmp_path / "var")

    assert [(q["id"], q["category"]) for q in new["questions"]] == [(q["id"], q["category"]) for q in base["questions"]]
    assert len(new["questions"]) == len(base["questions"])
    assert base["questions"], "the base table must ask something, or this test proves nothing"

    for qb, qn in zip(base["questions"], new["questions"]):
        want = {mapping.get(c, c) for c in qb["evidence"]["columns"]}
        assert set(qn["evidence"]["columns"]) == want, (qn["id"], qn["evidence"]["columns"], want)
        assert set(qn["options"]) == {mapping.get(c, c) for c in qb["options"]}
        assert qn["evidence"]["sample_size"] == qb["evidence"]["sample_size"]
        assert qn["evidence"]["matched_rows"] == qb["evidence"]["matched_rows"]
        assert qn["evidence"]["table"] == qb["evidence"]["table"]
        assert qn["evidence"]["detail"] == qb["evidence"]["detail"]
        assert set(qn["evidence"]["columns"]) <= set(new_df.columns)
        for key in PREPICK_KEYS:
            assert key not in qn, f"{qn['id']} must not pre-pick ({key})"
        if variant == "renamed":
            for col in want:
                assert col in qn["question"], (col, qn["question"])
            for old in qb["evidence"]["columns"]:
                assert old not in qn["question"], (old, qn["question"])


def test_the_id_column_stays_out_of_every_option_whatever_it_is_called(tmp_path):
    out = _init(_base_frame().rename(columns=OLD_TO_NEW), tmp_path)
    for q in out["questions"]:
        assert "k7" not in q["options"]
        assert "k7" not in q["evidence"]["columns"]


def test_two_date_columns_are_listed_under_their_new_names(tmp_path):
    df = _base_frame().rename(columns={"order_date": "ts"})
    df["zz_other"] = df["ts"]
    out = _init(df, tmp_path)
    q = next(x for x in out["questions"] if x["id"] == "date_column")
    assert set(q["options"]) == {"ts", "zz_other"}
    assert set(q["evidence"]["columns"]) == {"ts", "zz_other"}
    for key in PREPICK_KEYS:
        assert key not in q
