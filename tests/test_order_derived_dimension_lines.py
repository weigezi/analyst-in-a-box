"""Order-level derived dimensions, round 2: one order on many rows. The order key is found by shape (repeated, many
values, one day per value), and per order the rows (people, items) and the amount (added up, or taken once when the whole
order's amount is repeated on every row) give two banded dimensions: rows per order, and the order's amount per row.

Every table is invented here (seed 23); nothing is read from outside tmp_path. The column names are neutral on purpose.
"""

import json

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake, sources
from aib.run import run
from aib.workspace import Workspace


def _lines(seed=23, start="2025-05-01", end="2026-06-28", per_day=25, whole_amount=False):
    """One order on 1..6 rows. Returns (rows table, truth per order: rows and the order's amount)."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    n_per = rng.poisson(per_day, len(days))
    od = np.repeat(days, n_per)
    n_orders = len(od)
    size = rng.choice([1, 2, 3, 4, 5, 6], n_orders, p=[0.25, 0.3, 0.2, 0.12, 0.08, 0.05])
    grp = rng.choice(["u", "v", "w"], n_orders, p=[0.5, 0.3, 0.2])
    unit = rng.lognormal(np.log(np.where(grp == "u", 80.0, np.where(grp == "v", 120.0, 60.0))), 0.4, n_orders)
    late = od >= pd.Timestamp(end) - pd.Timedelta(days=13)
    unit = np.where(late & (unit > 130), unit * 1.7, unit)
    keys = np.array([f"q{i}" for i in range(n_orders)])
    rep = np.repeat(np.arange(n_orders), size)
    row_amount = (unit[rep] * rng.uniform(0.8, 1.2, len(rep))).round(2)
    order_amount = pd.Series(row_amount).groupby(rep).sum().round(2).to_numpy()
    amt = order_amount[rep] if whole_amount else row_amount
    f = pd.DataFrame({"ref_k": keys[rep], "dt": od[rep].strftime("%Y-%m-%d"), "grp_c": grp[rep], "amt_b": amt})
    f = f.sample(frac=1.0, random_state=3).reset_index(drop=True)          # rows of an order need not be next to each other
    truth = pd.DataFrame({"rows": size, "amount": order_amount if whole_amount else
                          pd.Series(row_amount).groupby(rep).sum().to_numpy()}, index=keys)
    return f, truth


def _init(tmp_path, frame, name="lines.csv"):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    frame.to_csv(folder / name, index=False)
    return intake.init([folder / name], tmp_path / "ws", lang="en")


def _q(d, qid="derived_dimensions"):
    return next((q for q in d["questions"] if q["id"] == qid), None)


def _props(d):
    q = _q(d)
    assert q is not None, [x["id"] for x in d["questions"]]
    ps = q.get("proposals") or [q["proposal"]]
    return {p.get("kind"): p for p in ps}


def _unattended(d, measures=("amt_b",), roles=None, dims=("grp_c",), skip=()):
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] not in skip:
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(date_column="dt", order_id="ref_k", template="orders", measure_columns=list(measures),
               measure_roles=dict(roles or {"amt_b": "amount"}), dimensions=list(dims), single_point_share=0.5)
    ans["_via"] = via
    return ans


def _project(tmp_path):
    return yaml.safe_load((tmp_path / "ws" / "project.yaml").read_text(encoding="utf-8"))


def _specs(tmp_path):
    return [s for src in _project(tmp_path)["sources"].values() for s in src.get("derive_columns") or []]


def _attempt(fn):
    try:
        return fn()
    except ValueError as exc:
        return exc


# ---------- the loader: one number per key, back on every row ----------

def test_the_loader_counts_adds_and_takes_once_per_key():
    f = pd.DataFrame({"k": ["a", "a", "b", "c", "c", "c", None], "v": [30.0, 30.0, 12.0, 5.0, 7.0, np.nan, 9.0]})
    out = _attempt(lambda: sources.clean(f.copy(), derive_columns=[
        {"name": "n", "op": "by_key", "agg": "count", "columns": ["k"]},
        {"name": "s", "op": "by_key", "agg": "sum", "columns": ["k", "v"]},
        {"name": "o", "op": "by_key", "agg": "first", "columns": ["k", "v"]},
        {"name": "r", "op": "div", "columns": ["o", "n"]}]))
    assert not isinstance(out, Exception), out
    assert out["n"].tolist()[:6] == [2, 2, 1, 3, 3, 3] and np.isnan(out["n"].iloc[6])
    assert out["s"].tolist()[:6] == [60.0, 60.0, 12.0, 12.0, 12.0, 12.0]
    assert out["o"].tolist()[:6] == [30.0, 30.0, 12.0, 5.0, 5.0, 5.0]
    assert out["r"].tolist()[:2] == [15.0, 15.0]


# ---------- E0 asks, with both shapes of the amount ----------


# ---------- unattended adoption and registration ----------


# ---------- run cuts it, the report names it ----------


# ---------- no regression ----------


