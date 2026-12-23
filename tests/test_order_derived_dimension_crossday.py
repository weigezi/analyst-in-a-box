"""Order-level derived dimensions, cross-day orders: the rows of one order fall on several dates (a trip split by day),
and a customer column that repeats across the whole range sits next to the order column. The order key is still found
by shape (its rows lie close together in time, the customer's do not) and both banded dimensions are proposed.

Every table is invented here (seed 31); nothing is read from outside tmp_path. The column names are neutral on purpose.
"""

import json

import numpy as np
import pandas as pd
import pytest

from aib import intake
from aib.run import run
from aib.workspace import Workspace


def _trips(seed=31, start="2025-05-01", end="2026-06-28", per_day=25, customers=2500):
    """One order on 1..6 rows, row i dated start + i days. Returns (rows table, truth per order)."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    n_per = rng.poisson(per_day, len(days))
    od = np.repeat(days, n_per)
    n_orders = len(od)
    size = rng.choice([1, 2, 3, 4, 5, 6], n_orders, p=[0.2, 0.3, 0.2, 0.15, 0.1, 0.05])
    grp = rng.choice(["u", "v", "w"], n_orders, p=[0.5, 0.3, 0.2])
    unit = rng.lognormal(np.log(np.where(grp == "u", 80.0, np.where(grp == "v", 120.0, 60.0))), 0.4, n_orders)
    late = od >= pd.Timestamp(end) - pd.Timedelta(days=13)
    unit = np.where(late & (unit > 130), unit * 1.7, unit)
    keys = np.array([f"q{i}" for i in range(n_orders)])
    who = np.array([f"c{x}" for x in rng.integers(0, customers, n_orders)])
    rep = np.repeat(np.arange(n_orders), size)
    step = np.concatenate([np.arange(k) for k in size])                 # row i of an order is i days after its first
    row_amount = (unit[rep] * rng.uniform(0.8, 1.2, len(rep))).round(2)
    f = pd.DataFrame({"ref_k": keys[rep], "who_z": who[rep], "dt": (od[rep] + pd.to_timedelta(step, unit="D")).strftime("%Y-%m-%d"),
                      "grp_c": grp[rep], "amt_b": row_amount})
    f = f.sample(frac=1.0, random_state=4).reset_index(drop=True)
    truth = pd.DataFrame({"rows": size, "amount": pd.Series(row_amount).groupby(rep).sum().to_numpy()}, index=keys)
    return f, truth


def _init(tmp_path, frame):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    frame.to_csv(folder / "trips.csv", index=False)
    return intake.init([folder / "trips.csv"], tmp_path / "ws", lang="en")


def _props(d):
    q = next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)
    assert q is not None, [x["id"] for x in d["questions"]]
    return q, {p.get("kind"): p for p in (q.get("proposals") or [q["proposal"]])}


def _unattended(d):
    """Every suggested answer accepted in bulk, derived_dimensions left unanswered, plus the questions with no suggestion."""
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] != "derived_dimensions":
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(date_column="dt", order_id="ref_k", template="orders", measure_columns=["amt_b"],
               measure_roles={"amt_b": "amount"}, dimensions=["grp_c"], single_point_share=0.5, _via=via)
    return ans


def test_the_fictional_orders_really_cross_days():
    f, truth = _trips()
    span = f.assign(dt=pd.to_datetime(f.dt)).groupby("ref_k")["dt"].agg(lambda s: (s.max() - s.min()).days)
    assert (span[truth.index[truth.rows >= 2]] >= 1).all()
    assert f.groupby("who_z")["dt"].nunique().median() > 10


