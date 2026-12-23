"""Order key from field-name clues plus shape, and the confirmed order id for derived dimensions.

Field names are clues used with shape. General words for order and customer count in English and Chinese;
no exam table or column name is hard-coded. When the user has already answered which column is one order's
id, derived dimensions use that answer. An unconfirmed order key on a proposal is only a proposal.

Every table is invented here (seeds 61 and 62); nothing is read from outside tmp_path.
"""

import json

import numpy as np
import pandas as pd

from aib import intake


def _two_order_shaped(seed=61, start="2025-05-01", end="2026-06-28", per_day=18):
    """Two columns both pass the order-key shape (tight in time, many values, repeated). The finer one has more
    distinct values; they do not pair one to one (several fine keys share one coarse key on the same day)."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    size = rng.choice([1, 2, 3, 4], n, p=[0.35, 0.35, 0.2, 0.1])
    coarse = []
    for d in pd.unique(od):
        idx = np.where(od == d)[0]
        k = max(1, len(idx) // 3)
        lab = np.random.default_rng(int(d.toordinal())).integers(0, k, len(idx))
        for i, lab_i in zip(idx, lab):
            coarse.append(f"{d.date()}-g{lab_i}")
    coarse = np.array(coarse)
    rep = np.repeat(np.arange(n), size)
    fine = np.array([f"o{i}" for i in range(n)])
    f = pd.DataFrame({
        "fine_k": fine[rep],
        "coarse_k": coarse[rep],
        "dt": od[rep].strftime("%Y-%m-%d"),
        "grp_c": rng.choice(["u", "v"], n)[rep],
        "amt_b": (rng.lognormal(np.log(70.0), 0.4, n)[rep] * rng.uniform(0.8, 1.2, len(rep))).round(2),
    })
    return f.sample(frac=1.0, random_state=2).reset_index(drop=True)


def _order_named_customer_shape(seed=62, start="2025-05-01", end="2026-06-28", per_day=18, customers=500):
    """A neutrally named column with order shape next to a column named like an order id whose values spread like a
    customer (many days). Shape alone already prefers the neutral column; this pins name≠shape."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    size = rng.choice([1, 2, 3, 4], n, p=[0.35, 0.35, 0.2, 0.1])
    rep = np.repeat(np.arange(n), size)
    keys = np.array([f"o{i}" for i in range(n)])
    who = np.array([f"c{x}" for x in rng.integers(0, customers, n)])
    f = pd.DataFrame({
        "batch_x": keys[rep],
        "order_no": who[rep],
        "dt": od[rep].strftime("%Y-%m-%d"),
        "grp_c": rng.choice(["u", "v"], n)[rep],
        "amt_b": (rng.lognormal(np.log(70.0), 0.4, n)[rep] * rng.uniform(0.8, 1.2, len(rep))).round(2),
    })
    return f.sample(frac=1.0, random_state=3).reset_index(drop=True)


def _init(tmp_path, frame, name="lines.csv"):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    frame.to_csv(folder / name, index=False)
    return intake.init([folder / name], tmp_path / "ws", lang="en")


def _props(d):
    q = next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)
    assert q is not None, [x["id"] for x in d["questions"]]
    return q, {p.get("kind"): p for p in (q.get("proposals") or [q["proposal"]])}


def _answers(d, order_id, skip=()):
    """Bulk-accept every suggested answer; set the order id the person confirmed."""
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] not in skip:
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(date_column="dt", order_id=order_id, template="orders", measure_columns=["amt_b"],
               measure_roles={"amt_b": "amount"}, dimensions=["grp_c"], single_point_share=0.5, _via=via)
    return ans


def _records(tmp_path):
    return json.loads((tmp_path / "ws" / "intake.json").read_text(encoding="utf-8"))["confirmed"].get(
        "derived_dimensions") or []


def test_the_invented_tables_really_mismatch_name_and_shape():
    both = _two_order_shaped()
    assert both["fine_k"].nunique() > both["coarse_k"].nunique()
    assert len(both[["fine_k", "coarse_k"]].drop_duplicates()) == both["fine_k"].nunique()
    mismatched = _order_named_customer_shape()
    span = mismatched.assign(dt=pd.to_datetime(mismatched.dt))
    assert span.groupby("batch_x")["dt"].agg(lambda s: (s.max() - s.min()).days).median() <= 1
    assert span.groupby("order_no")["dt"].nunique().median() > 5


