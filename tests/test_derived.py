"""Derived columns (a unit price times a quantity, a sum of two columns) and the guard against joins that bring in a
column the table already has.

Every table is invented here (seed 5); nothing is read from outside tmp_path.
"""

import json

import numpy as np
import pandas as pd
import pytest

from aib import intake, sources
from aib.workspace import Workspace


def _confirm(ws, ans, **kw):
    """intake.confirm, with main_table named when the folder has only one table (the caller names it; nothing is picked)."""
    import json as _json
    from pathlib import Path as _Path
    ans = dict(ans)
    if "main_table" not in ans:
        tabs = _json.loads((_Path(ws) / "draft.json").read_text(encoding="utf-8"))["tables"]
        if len(tabs) == 1:
            ans["main_table"] = next(iter(tabs))
    return intake.confirm(ws, ans, **kw)


def _rng():
    return np.random.default_rng(5)


# ---------- the loader step ----------

def _frame():
    return pd.DataFrame({"a": [1.0, 2.0, 3.0], "b": [10, 20, 30], "c": [0.5, 0.5, np.nan]})


def test_add_mul_and_sub_make_new_columns_and_leave_the_old_ones():
    out = sources.clean(_frame(), derive_columns=[{"name": "ab", "op": "add", "columns": ["a", "b"]},
                                                  {"name": "a_b", "op": "mul", "columns": ["a", "b"]},
                                                  {"name": "b_a", "op": "sub", "columns": ["b", "a"]}])
    assert out["ab"].tolist() == [11, 22, 33] and out["a_b"].tolist() == [10, 40, 90] and out["b_a"].tolist() == [9, 18, 27]
    assert out["a"].tolist() == [1.0, 2.0, 3.0]


def test_a_derived_column_can_use_an_earlier_derived_column():
    out = sources.clean(_frame(), derive_columns=[{"name": "ab", "op": "add", "columns": ["a", "b"]},
                                                  {"name": "x", "op": "mul", "columns": ["c", "ab"]}])
    assert out["x"].tolist()[:2] == [5.5, 11.0] and np.isnan(out["x"].iloc[2])


@pytest.mark.parametrize("spec,word", [
    ({"name": "x", "op": "__import__('os').system('true')", "columns": ["a", "b"]}, "op"),
    ({"name": "x", "op": "mul", "columns": ["a", "nope"]}, "nope"),
    ({"name": "a", "op": "add", "columns": ["a", "b"]}, "already"),
    ({"name": "x", "op": "sub", "columns": ["a", "b", "c"]}, "two"),
])
def test_a_derived_column_that_cannot_be_built_stops_with_a_message(spec, word):
    with pytest.raises(ValueError, match=word):
        sources.clean(_frame(), derive_columns=[spec])


def test_a_text_column_cannot_be_derived_from():
    f = _frame()
    f["t"] = ["x", "y", "z"]
    with pytest.raises(ValueError, match="t"):
        sources.clean(f, derive_columns=[{"name": "x", "op": "add", "columns": ["a", "t"]}])


def test_the_csv_loader_applies_derive_columns(tmp_path):
    _frame().to_csv(tmp_path / "t.csv", index=False)
    s = sources.Sources({"t": {"type": "csv", "path": "t.csv", "derive_columns": [{"name": "ab", "op": "mul", "columns": ["a", "b"]}]}}, tmp_path)
    assert s.frame("t")["ab"].tolist() == [10, 40, 90]


# ---------- the join guard ----------


def test_a_join_without_a_clash_still_works(tmp_path):
    pd.DataFrame({"order_id": [1, 2, 3], "d": ["2025-01-01"] * 3}).to_csv(tmp_path / "orders.csv", index=False)
    pd.DataFrame({"item_id": [1, 2, 3, 4], "order_id": [1, 1, 2, 3], "price": [4.0, 6.0, 20.0, 30.0]}).to_csv(tmp_path / "items.csv", index=False)
    specs = {"items": {"type": "csv", "path": "items.csv"}, "orders": {"type": "csv", "path": "orders.csv", "key": "order_id"},
             "both": {"type": "join", "base": "items", "joins": [{"source": "orders", "on": {"order_id": "order_id"}, "columns": ["d"]}]}}
    out = sources.Sources(specs, tmp_path).frame("both")
    assert len(out) == 4 and "d" in out.columns


# ---------- intake: a unit price and a sum of two columns ----------

def _stays(n=700):
    rng = _rng()
    day = rng.integers(1, 29, n)
    arrive = pd.DataFrame({"hotel": rng.choice(["City", "Resort"], n, p=[0.6, 0.4]),
                           "arrival_year": rng.choice([2015, 2016], n), "arrival_month": rng.choice(["January", "February", "March"], n),
                           "arrival_day": np.where(day < 13, day + 13, day),
                           "weekend_nights": rng.integers(0, 3, n), "week_nights": rng.integers(0, 6, n),
                           "rate": rng.uniform(40, 220, n).round(2), "status": rng.choice(["Check-Out", "Canceled", "No-Show"], n, p=[0.7, 0.25, 0.05])})
    return arrive


def _init(tmp_path, frame):
    folder = tmp_path / "t"
    folder.mkdir(exist_ok=True)
    frame.to_csv(folder / "stays.csv", index=False)
    return intake.init([folder / "stays.csv"], tmp_path / "ws", lang="en")


def _q(d, qid):
    return next(q for q in d["questions"] if q["id"] == qid)


def _answers(d, **extra):
    ans = {"measure_columns": []}
    ans.update(date_column="composite:arrival_year+arrival_month+arrival_day", dimensions=["hotel"],
               reversal_column="status", **{"reversal_values:status": ["Canceled", "No-Show"]})
    ans.update(extra)
    return ans


def _kept(frame):
    k = frame[frame.status == "Check-Out"]
    return k, k.weekend_nights + k.week_nights


