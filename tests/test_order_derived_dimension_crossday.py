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


def test_a_cross_day_order_key_is_found_before_a_customer_key_and_both_bands_are_proposed(tmp_path):
    f, truth = _trips()
    q, ps = _props(_init(tmp_path, f))
    assert set(ps) == {"per_key_ratio", "per_key_rows"}
    r = ps["per_key_ratio"]
    assert r["key"] == ps["per_key_rows"]["key"] == "ref_k"
    assert r["amount_column"] == "amt_b" and r["amount_reading"] == "sum" and r["orders"] == len(truth)
    per_order = truth["amount"] / truth["rows"]
    for qv, e in zip(r["quantiles"], r["edges"]):
        assert abs(e - per_order.quantile(qv)) <= 0.01 * per_order.quantile(qv)
    assert q["suggested"] == "adopt"


def test_unattended_registers_the_cross_day_bands_and_an_order_keeps_one_band_across_its_days(tmp_path):
    f, truth = _trips()
    d = _init(tmp_path, f)
    _, ps = _props(d)
    intake.confirm(tmp_path / "ws", _unattended(d))
    W = Workspace(tmp_path / "ws")
    frame = W.sources.frame("trips")
    for kind in ("per_key_ratio", "per_key_rows"):
        name = ps[kind]["dimension"]
        assert name in W.dimensions and set(W.dimensions[name]) == {"label", "column"}
        assert (frame.groupby("ref_k")[name].nunique() == 1).all()
    got = frame.groupby("ref_k")[ps["per_key_ratio"]["ratio_column"]].first()
    assert np.allclose(got.to_numpy(), (truth["amount"] / truth["rows"]).reindex(got.index).to_numpy())
    rec = json.loads((tmp_path / "ws" / "intake.json").read_text(encoding="utf-8"))["confirmed"]["derived_dimensions"]
    assert all(x["adopted"] and x["via"] == "suggested_default" and x["key"] == "ref_k" for x in rec)


def test_run_cuts_the_cross_day_band_and_the_report_names_it(tmp_path):
    f, _ = _trips()
    d = _init(tmp_path, f)
    _, ps = _props(d)
    out = intake.confirm(tmp_path / "ws", _unattended(d))
    p = ps["per_key_ratio"]
    W = Workspace(tmp_path / "ws")
    assert p["dimension"] in W.dimensions
    import datetime as dt
    from aib.ops import additive
    from aib.workspace import window
    fr = out["first_run"]
    cur = window(*fr["current"])
    base = (cur[0] - dt.timedelta(days=364), cur[1] - dt.timedelta(days=364)) if fr["base"] == "yoy" else (cur[0] - dt.timedelta(days=(cur[1] - cur[0]).days + 1), cur[0] - dt.timedelta(days=1))
    res = additive.decompose(W.segments(fr["metric"], p["dimension"], base, cur))
    assert res["closed"] is True and res["segments"]
    keys = {seg["key"] for seg in res["segments"]}
    assert any(lb in keys for lb in p["labels"]), keys
    assert W.dimensions[p["dimension"]]["label"]["en"]
