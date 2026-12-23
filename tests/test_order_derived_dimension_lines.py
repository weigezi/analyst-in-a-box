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

@pytest.mark.parametrize("whole,reading", [(False, "sum"), (True, "once")])
def test_e0_proposes_rows_per_order_and_amount_per_row_with_edges_over_orders(tmp_path, whole, reading):
    f, truth = _lines(whole_amount=whole)
    d = _init(tmp_path, f)
    ps = _props(d)
    assert set(ps) == {"per_key_ratio", "per_key_rows"}
    assert [p["kind"] for p in _q(d)["proposals"]][0] == "per_key_ratio"
    r, n = ps["per_key_ratio"], ps["per_key_rows"]
    assert r["key"] == n["key"] == "ref_k" and r["amount_column"] == "amt_b" and r["amount_reading"] == reading
    assert r["denominator"] == n["ratio_column"] == r["rows_per_key_column"] and r["numerator"] != "amt_b"
    assert r["orders"] == len(truth) and sum(r["orders_per_band"].values()) == len(truth)
    assert sum(r["rows_per_band"].values()) == len(f) and sum(n["orders_per_band"].values()) == len(truth)
    per_order = truth["amount"] / truth["rows"]
    for qv, e in zip(r["quantiles"], r["edges"]):
        assert abs(e - per_order.quantile(qv)) <= 0.01 * per_order.quantile(qv)      # quantiles of orders, not rows
    assert 3 <= len(r["labels"]) <= 5 and 3 <= len(n["labels"]) <= 5
    assert _q(d)["suggested"] == "adopt"


def test_a_whole_order_amount_repeated_on_each_row_is_not_added_up_again(tmp_path):
    f, truth = _lines(whole_amount=True)
    d = _init(tmp_path, f)
    intake.confirm(tmp_path / "ws", _unattended(d))
    r = _props(d)["per_key_ratio"]
    frame = Workspace(tmp_path / "ws").sources.frame("lines")
    got = frame.groupby("ref_k")[r["ratio_column"]].first()
    want = (truth["amount"] / truth["rows"]).reindex(got.index)
    assert np.allclose(got.to_numpy(), want.to_numpy())
    # a small check by hand: an order of 3 rows with 90 on each row is 30 per row, not 90
    k3 = truth.index[truth["rows"] == 3][0]
    assert got[k3] == pytest.approx(truth.loc[k3, "amount"] / 3)
    assert frame.loc[frame.ref_k == k3, "amt_b"].nunique() == 1


# ---------- unattended adoption and registration ----------

@pytest.mark.parametrize("skip", [(), ("derived_dimensions",)])
def test_unattended_answers_register_both_bands_and_every_row_of_an_order_shares_its_band(tmp_path, skip):
    f, truth = _lines()
    d = _init(tmp_path, f)
    ps = _props(d)
    intake.confirm(tmp_path / "ws", _unattended(d, skip=skip))
    W = Workspace(tmp_path / "ws")
    dims = [ps["per_key_ratio"]["dimension"], ps["per_key_rows"]["dimension"]]
    for name in dims:
        assert name in W.dimensions and set(W.dimensions[name]) == {"label", "column"}
        assert name not in W.metrics
    ops = [(s["op"], s.get("agg")) for s in _specs(tmp_path)]
    assert ("by_key", "count") in ops and ("by_key", "sum") in ops and ops.count(("bands", None)) == 2
    band = next(s for s in _specs(tmp_path) if s["name"] == dims[0])
    assert band["about"]["key"] == "ref_k" and band["about"]["amount_reading"] == "sum"
    assert band["about"]["orders_per_band_at_intake"]
    frame = W.sources.frame("lines")
    for name in dims:
        assert (frame.groupby("ref_k")[name].nunique() == 1).all()
    rec = json.loads((tmp_path / "ws" / "intake.json").read_text(encoding="utf-8"))["confirmed"]["derived_dimensions"]
    assert all(x["adopted"] for x in rec) and {x["dimension"] for x in rec} == set(dims)
    assert all(x["via"] == ("suggested_default" if skip else "answer") for x in rec)
    assert sum(rec[0]["orders_per_band_kept"].values()) == len(truth)


# ---------- run cuts it, the report names it ----------

def test_run_cuts_the_amount_per_row_band_and_the_report_names_it(tmp_path):
    f, _ = _lines()
    d = _init(tmp_path, f)
    out = intake.confirm(tmp_path / "ws", _unattended(d))
    p = _props(d)["per_key_ratio"]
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


# ---------- no regression ----------

def test_unique_keys_and_no_pair_propose_nothing_and_a_key_spread_over_days_is_not_an_order(tmp_path):
    rng = np.random.default_rng(5)
    n = 4000
    f = pd.DataFrame({"ref_k": [f"r{i}" for i in range(n)],
                      "dt": pd.to_datetime("2025-01-01") + pd.to_timedelta(rng.integers(0, 400, n), unit="D"),
                      "who_z": [f"c{x}" for x in rng.integers(0, 300, n)],          # repeats, but on many days
                      "grp_c": rng.choice(["u", "v"], n), "amt_b": rng.uniform(5, 500, n).round(2)})
    f["dt"] = f["dt"].dt.strftime("%Y-%m-%d")
    d = _init(tmp_path, f)
    assert _q(d) is None
    intake.confirm(tmp_path / "ws", _unattended(d))
    assert set(Workspace(tmp_path / "ws").dimensions) == {"grp_c"} and _specs(tmp_path) == []


def test_the_same_row_shape_of_round_one_is_unchanged(tmp_path):
    rng = np.random.default_rng(7)
    n = 5000
    qty = rng.integers(1, 6, n)
    f = pd.DataFrame({"ref_k": [f"r{i}" for i in range(n)],
                      "dt": (pd.to_datetime("2025-01-01") + pd.to_timedelta(rng.integers(0, 300, n), unit="D")).strftime("%Y-%m-%d"),
                      "grp_c": rng.choice(["u", "v"], n), "qty_a": qty, "amt_b": (qty * rng.uniform(20, 90, n)).round(2)})
    d = _init(tmp_path, f)
    ps = _q(d).get("proposals") or [_q(d)["proposal"]]
    assert len(ps) == 1 and ps[0].get("kind", "same_row_ratio") == "same_row_ratio"
    assert (ps[0]["numerator"], ps[0]["denominator"]) == ("amt_b", "qty_a")
