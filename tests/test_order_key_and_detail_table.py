"""Order-level derived dimensions, round 3: the order key is verified and an order's detail table is used.

1. A column that pairs one to one with another id column (a customer number next to a customer id) is that entity's key,
   not an order key; of several candidates, the one that is the unique key of another table comes first; none: nothing.
2. Shape B: the main table has one row per order and another table repeats the order key (its detail: the people of a
   booking). Rows per order are counted there and attached back by a declaration {name, op, columns, source}; the
   rows-per-order bands are always proposed, and the order's amount per detail row too.
3. The amount that is banded is the main measure's column, not another amount column that rises more with the rows,
   unless the person names that other column in the question (amount:<column>).

Every table is invented here (seeds 41 to 44); nothing is read from outside tmp_path. Column names are neutral on purpose.
"""

import json

import numpy as np
import pandas as pd
import yaml

from aib import intake, sources
from aib.run import run
from aib.workspace import Workspace


# ---------- invented tables ----------

def _bookings(seed=41, start="2025-03-01", end="2026-02-26", per_day=12):
    """(orders: one row per order, lines: one row per person of an order, truth: people per order).

    In orders, acct_m and acct_n are two numbers of the same customer (one to one); a customer books 1 to 3 orders within
    three days, so acct_m repeats on dates close together like an order's rows would. cst_b rises with the people far
    more than rev_a does, and adds up to less."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    n_per = rng.poisson(per_day, len(days))
    od = np.repeat(days, n_per)
    n = len(od)
    order_keys = np.array([f"o{i:05d}" for i in range(n)])
    # customers: consecutive orders grouped 1..3, dates within 3 days of the first
    sizes, i = [], 0
    while i < n:
        k = int(rng.choice([1, 2, 3], p=[0.5, 0.3, 0.2]))
        sizes.append(min(k, n - i))
        i += k
    cust = np.repeat(np.arange(len(sizes)), sizes)
    first = pd.Series(od).groupby(cust).transform("first").to_numpy()
    od = first + pd.to_timedelta(rng.integers(0, 3, n), unit="D").to_numpy()
    perm = rng.permutation(len(sizes))
    people = rng.choice([1, 2, 3, 4, 5], n, p=[0.3, 0.3, 0.2, 0.12, 0.08])
    grp = rng.choice(["u", "v", "w"], n, p=[0.5, 0.3, 0.2])
    rev = (rng.lognormal(np.log(300.0), 0.6, n) + 10 * people).round(2)
    cst = (people * 40.0 * rng.uniform(0.95, 1.05, n)).round(2)
    orders = pd.DataFrame({"ord_k": order_keys, "dt": pd.to_datetime(od).strftime("%Y-%m-%d"),
                           "acct_m": [f"m{perm[c]}" for c in cust], "acct_n": [f"n{perm[c] * 7 + 3}" for c in cust],
                           "grp_c": grp, "rev_a": rev, "cst_b": cst})
    rep = np.repeat(np.arange(n), people)
    lines = pd.DataFrame({"pax_k": [f"p{j}" for j in range(len(rep))], "ord_k": order_keys[rep],
                          "dt": orders["dt"].to_numpy()[rep], "seat_c": rng.choice(["s", "t"], len(rep))})
    lines = lines.sample(frac=1.0, random_state=2).reset_index(drop=True)
    truth = pd.Series(people, index=order_keys, name="people")
    return orders, lines, truth


def _lines_two_amounts(seed=42, start="2025-05-01", end="2026-04-28", per_day=20):
    """One table, one order on 1..6 rows. amt_b (the revenue of a row) barely follows the rows of an order; cst_b (a
    fixed cost per row) follows them closely and adds up to less."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    size = rng.choice([1, 2, 3, 4, 5, 6], n, p=[0.25, 0.3, 0.2, 0.12, 0.08, 0.05])
    rep = np.repeat(np.arange(n), size)
    amt = (rng.lognormal(np.log(400.0), 0.9, n)[rep] / size[rep] * rng.uniform(0.8, 1.2, len(rep))).round(2)
    cst = (25.0 * rng.uniform(0.97, 1.03, len(rep))).round(2)
    f = pd.DataFrame({"ref_k": np.array([f"q{i}" for i in range(n)])[rep], "dt": od[rep].strftime("%Y-%m-%d"),
                      "grp_c": rng.choice(["u", "v", "w"], n)[rep], "amt_b": amt, "cst_b": cst})
    return f.sample(frac=1.0, random_state=5).reset_index(drop=True)


def _lines_with_a_split_ref(seed=43, start="2025-05-01", end="2026-04-28", per_day=20):
    """(lines, orders): lines repeat ord_k (1..6 rows) and sub_r, a finer reference that splits an order's rows in two
    halves on the same day (more values, as tight in time). ord_k is the unique key of the orders table; sub_r is not
    found anywhere else."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    size = rng.choice([1, 2, 3, 4, 5, 6], n, p=[0.15, 0.25, 0.2, 0.18, 0.12, 0.1])
    rep = np.repeat(np.arange(n), size)
    step = np.concatenate([np.arange(k) for k in size])
    half = (step >= (size[rep] + 1) // 2).astype(int)
    keys = np.array([f"o{i}" for i in range(n)])
    unit = rng.lognormal(np.log(90.0), 0.4, n)
    lines = pd.DataFrame({"ord_k": keys[rep], "sub_r": [f"s{a}_{b}" for a, b in zip(rep, half)],
                          "dt": od[rep].strftime("%Y-%m-%d"), "grp_c": rng.choice(["u", "v"], n)[rep],
                          "amt_b": (unit[rep] * rng.uniform(0.8, 1.2, len(rep))).round(2)})
    orders = pd.DataFrame({"ord_k": keys, "chan_c": rng.choice(["x", "y", "z"], n)})
    return lines.sample(frac=1.0, random_state=6).reset_index(drop=True), orders


# ---------- helpers ----------

def _init(tmp_path, frames: dict):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    paths = []
    for name, f in frames.items():
        f.to_csv(folder / f"{name}.csv", index=False)
        paths.append(folder / f"{name}.csv")
    return intake.init(paths, tmp_path / "ws", lang="en")


def _q(d):
    return next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)


def _props(d):
    q = _q(d)
    assert q is not None, [x["id"] for x in d["questions"]]
    return {p.get("kind"): p for p in (q.get("proposals") or [q["proposal"]])}


def _kind(d, kind):
    ps = _props(d)
    assert kind in ps, sorted(ps)
    return ps[kind]


def _answers(d, measures, roles, order_id, dims=("grp_c",), north=None, skip=("derived_dimensions",), **extra):
    """Every suggested answer accepted in bulk; derived_dimensions left unanswered unless given in extra."""
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] not in skip:
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(date_column="dt", order_id=order_id, template="orders", measure_columns=list(measures),
               measure_roles=dict(roles), dimensions=list(dims), single_point_share=0.5, _via=via, **extra)
    if north:
        ans["north_star"] = north
    return ans


def _specs(tmp_path):
    p = yaml.safe_load((tmp_path / "ws" / "project.yaml").read_text(encoding="utf-8"))
    return [s for src in p["sources"].values() for s in src.get("derive_columns") or []]


def _records(tmp_path):
    rec = json.loads((tmp_path / "ws" / "intake.json").read_text(encoding="utf-8"))["confirmed"]
    return rec.get("derived_dimensions") or []


def _attempt(fn):
    try:
        return fn()
    except (ValueError, KeyError) as exc:
        return exc


def _banded_amount(tmp_path):
    """The amount column the adopted per-unit band divides, traced back through the declarations to an original column."""
    specs = {s["name"]: s for s in _specs(tmp_path)}
    bands = [s for s in specs.values() if s["op"] == "bands" and specs.get(s["columns"][0], {}).get("op") == "div"]
    assert bands, sorted(specs)
    num = specs[bands[0]["columns"][0]]["columns"][0]
    while num in specs and specs[num]["op"] in ("by_key",):
        num = specs[num]["columns"][-1]
    return num


# ---------- the fictional data is what it claims ----------

def test_the_fictional_tables_have_the_shapes_they_claim():
    orders, lines, truth = _bookings()
    assert orders["ord_k"].is_unique and lines["ord_k"].duplicated().any()
    pairs = orders[["acct_m", "acct_n"]].drop_duplicates()
    assert len(pairs) == orders["acct_m"].nunique() == orders["acct_n"].nunique()
    assert orders["acct_m"].duplicated().mean() > 0.2
    span = orders.assign(dt=pd.to_datetime(orders.dt)).groupby("acct_m")["dt"].agg(lambda s: (s.max() - s.min()).days)
    assert span.max() <= 4
    assert lines.groupby("ord_k").size().reindex(truth.index).tolist() == truth.tolist()
    assert orders["cst_b"].corr(pd.Series(truth.to_numpy())) > orders["rev_a"].corr(pd.Series(truth.to_numpy()))
    assert orders["cst_b"].sum() < orders["rev_a"].sum()


# ---------- 1. the order key is verified ----------

def test_a_customer_number_paired_one_to_one_with_a_customer_id_is_not_an_order_key(tmp_path):
    orders, _lines, _ = _bookings()
    d = _init(tmp_path, {"orders": orders})
    q = _q(d)
    keys = {p.get("key") for p in (q.get("proposals") or [q["proposal"]])} if q else set()
    assert not ({"acct_m", "acct_n"} & keys), keys
    assert q is None                      # no other candidate qualifies: nothing is proposed


# ---------- 2. shape B: the detail table ----------

def test_the_loader_counts_adds_and_takes_once_from_another_table_and_attaches_by_key():
    main = pd.DataFrame({"k": [1, 2, 3, None], "a": [10.0, 20.0, 30.0, 40.0]})
    detail = pd.DataFrame({"k": ["1", "1", "2", "9"], "v": [4.0, 6.0, 5.0, 7.0]})
    specs = [{"name": "n", "op": "from_detail", "agg": "count", "columns": ["k"], "source": "det", "detail_key": "k"},
             {"name": "s", "op": "from_detail", "agg": "sum", "columns": ["k", "v"], "source": "det", "detail_key": "k"},
             {"name": "o", "op": "from_detail", "agg": "first", "columns": ["k", "v"], "source": "det", "detail_key": "k"}]
    out = _attempt(lambda: sources.apply_derived_columns(main.copy(), specs, lookup={"det": detail}.__getitem__))
    assert not isinstance(out, Exception), out
    assert out["n"].tolist()[:3] == [2.0, 1.0, 0.0] and np.isnan(out["n"].iloc[3])
    assert out["s"].tolist()[:2] == [10.0, 5.0] and np.isnan(out["s"].iloc[2])
    assert out["o"].tolist()[:2] == [4.0, 5.0]
    assert len(out) == len(main)


# ---------- 3. the banded amount is the main measure's column ----------


