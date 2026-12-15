"""Order-level derived dimensions, round 3 guard: the one-to-one rule must not throw out a real order key.

Shapes other than "a customer number next to a customer id": a customer with many orders whose number pairs one to one
with nothing, and another id column that has exactly as many distinct values as the order key but does not pair with
it (the same labels, shuffled over the rows). The order key is still found, in one table (many rows per order) and
with a detail table (one row per order in the main table).

Every table is invented here (seeds 51 and 52); nothing is read from outside tmp_path. Column names are neutral.
"""

import numpy as np
import pandas as pd

from aib import intake


def _init(tmp_path, frames):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    paths = []
    for name, f in frames.items():
        f.to_csv(folder / f"{name}.csv", index=False)
        paths.append(folder / f"{name}.csv")
    return intake.init(paths, tmp_path / "ws", lang="en")


def _proposals(d):
    q = next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)
    assert q is not None, [x["id"] for x in d["questions"]]
    return q.get("proposals") or [q["proposal"]]


def _many_rows_per_order(seed=51, start="2025-04-01", end="2026-03-27", per_day=20, customers=300):
    """One table: an order on 1..5 rows of one day; 300 customers, each with many orders over the whole year; mix_z holds
    the order labels shuffled over the rows (as many distinct values as the order key, no one-to-one pairing)."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    size = rng.choice([1, 2, 3, 4, 5], n, p=[0.3, 0.3, 0.2, 0.12, 0.08])
    rep = np.repeat(np.arange(n), size)
    keys = np.array([f"k{i}" for i in range(n)])[rep]
    f = pd.DataFrame({"key_a": keys, "who_b": np.array([f"w{x}" for x in rng.integers(0, customers, n)])[rep],
                      "mix_z": rng.permutation(keys), "dt": od[rep].strftime("%Y-%m-%d"),
                      "grp_c": rng.choice(["u", "v"], n)[rep],
                      "amt_d": (rng.lognormal(np.log(70.0), 0.4, n)[rep] * rng.uniform(0.8, 1.2, len(rep))).round(2)})
    return f.sample(frac=1.0, random_state=7).reset_index(drop=True)


def _orders_and_detail(seed=52, start="2025-04-01", end="2026-03-27", per_day=12, customers=200):
    """orders: one row per order, who_b a customer with many orders spread over the year (pairs with no other column);
    rows: 1..5 rows per order, repeating key_a."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    keys = np.array([f"k{i}" for i in range(n)])
    size = rng.choice([1, 2, 3, 4, 5], n, p=[0.3, 0.3, 0.2, 0.12, 0.08])
    orders = pd.DataFrame({"key_a": keys, "who_b": [f"w{x}" for x in rng.integers(0, customers, n)],
                           "dt": od.strftime("%Y-%m-%d"), "grp_c": rng.choice(["u", "v"], n),
                           "amt_d": (rng.lognormal(np.log(200.0), 0.5, n) + 15 * size).round(2)})
    rep = np.repeat(np.arange(n), size)
    rows = pd.DataFrame({"row_e": [f"r{j}" for j in range(len(rep))], "key_a": keys[rep],
                         "dt": orders["dt"].to_numpy()[rep], "cls_f": rng.choice(["s", "t"], len(rep))})
    return orders, rows.sample(frac=1.0, random_state=8).reset_index(drop=True), pd.Series(size, index=keys)


def test_the_guard_tables_have_the_shapes_they_claim():
    f = _many_rows_per_order()
    assert f["mix_z"].nunique() == f["key_a"].nunique()
    assert len(f[["key_a", "mix_z"]].drop_duplicates()) > f["key_a"].nunique()      # same count, no pairing
    assert f.groupby("who_b")["key_a"].nunique().min() >= 10                        # many orders per customer
    orders, rows, _ = _orders_and_detail()
    assert orders["who_b"].duplicated().mean() > 0.5 and orders["key_a"].is_unique


def test_a_real_order_key_next_to_an_unpaired_customer_and_a_same_count_column_is_kept(tmp_path):
    d = _init(tmp_path, {"lines": _many_rows_per_order()})
    keys = {p.get("key") for p in _proposals(d)}
    assert keys == {"key_a"}, keys


def test_with_a_detail_table_the_order_key_is_kept_when_customers_have_many_orders(tmp_path):
    orders, rows, size = _orders_and_detail()
    d = _init(tmp_path, {"orders": orders, "rows": rows})
    ps = {p.get("kind"): p for p in _proposals(d)}
    assert "detail_rows" in ps, sorted(ps)
    assert (ps["detail_rows"]["key"], ps["detail_rows"]["detail_key"]) == ("key_a", "key_a")
    assert sum(ps["detail_rows"]["orders_per_band"].values()) == len(size)
