"""First read: a unique order-id column must not lose to customer via a sparse date.

Chef walk (neutral tables only):
1. Main is already one row per order: order-number column unique, customer column repeats.
2. Besides the order date, the main table has a very sparse date column. On that sparse date,
   each customer's few filled rows sit on the same day, so a naive "tight in time" check can
   treat the customer as an order key.
3. First read; order id is not confirmed yet.
4. Must not present the customer column as the order key, must not call the customer's rows
   "one order, many rows", and must not suggest adopting that as a derived dimension.
5. While order id is unconfirmed (missing answer or "none"), a draft order key stays a proposal
   only — not adopted into derived dimensions. Explicit "Do not use" is still respected.

Path: intake.init (and confirm for the adoption / none checks). Every table is invented here
(seed 401); nothing is read from outside tmp_path. No exam table or column name is hard-coded.
"""

import json
import re

import numpy as np
import pandas as pd

from aib import draft, intake


def _one_row_per_order_with_sparse_date(seed=401, start="2025-01-01", days=400):
    """Main: one row per order; unique ord_k; repeating cust_c; dense order date + sparse secondary date.

    Customer orders are spread on the order date (so the dense date alone rejects cust_c as an order
    key). The sparse date fills only a small share of rows, and when a customer has two filled rows
    they share one day — the false "tight in time" path under test.
    """
    rng = np.random.default_rng(seed)
    n_cust = draft.MAX_DIM_VALUES + 50
    sizes = rng.choice([2, 3, 4, 5], n_cust, p=[0.25, 0.35, 0.25, 0.15])
    cust_ids = np.repeat(np.arange(n_cust), sizes)
    n = len(cust_ids)
    day_index = pd.date_range(start, periods=days, freq="D")
    od = []
    sparse = pd.Series([pd.NaT] * n, dtype="datetime64[ns]")
    pos = 0
    for ci, sz in enumerate(sizes):
        base = day_index[int(ci * len(day_index) / n_cust) % len(day_index)]
        # sparse: one shared day per customer; fill at most two rows (often fewer than size)
        day_s = pd.Timestamp("2025-06-01") + pd.Timedelta(days=ci % 20)
        for j in range(sz):
            od.append(base + pd.Timedelta(days=int(rng.integers(0, 90))))
            if j < min(2, sz) and rng.random() < 0.35:
                sparse.iloc[pos] = day_s
            pos += 1
    od = np.array(od)
    # Ensure at least some multi-row customers have two sparse fills on the same day (the trap).
    # Pick customers with size>=2 and force two fills when overall fill would otherwise be too empty.
    pos = 0
    forced = 0
    for ci, sz in enumerate(sizes):
        if sz >= 2 and forced < 30:
            day_s = pd.Timestamp("2025-06-01") + pd.Timedelta(days=ci % 20)
            sparse.iloc[pos] = day_s
            sparse.iloc[pos + 1] = day_s
            forced += 1
        pos += sz
    rev = (80 * sizes[cust_ids] + rng.lognormal(np.log(40), 0.3, n)).round(2)
    perm = rng.permutation(n)
    orders = pd.DataFrame({
        "ord_k": [f"o{i:05d}" for i in range(n)],
        "dt": pd.to_datetime(od).strftime("%Y-%m-%d"),
        "sparse_dt": sparse,
        "cust_c": [f"c{c}" for c in cust_ids],
        "grp_c": rng.choice(["u", "v", "w"], n),
        "rev_a": rev,
    }).iloc[perm].reset_index(drop=True)
    orders["sparse_dt"] = sparse.iloc[perm].reset_index(drop=True)
    assert orders["ord_k"].is_unique
    assert orders["cust_c"].nunique() > draft.MAX_DIM_VALUES
    assert float((orders.groupby("cust_c").size() >= 2).mean()) >= 0.1
    assert float(orders["sparse_dt"].notna().mean()) < 0.5, (
        "sparse_dt must stay sparse so the defect path is the sparse-date bypass, not a dense second date"
    )
    return orders


def _write(folder, frame, name="bookings.csv"):
    folder.mkdir(parents=True, exist_ok=True)
    frame.to_csv(folder / name, index=False)
    return folder


def _dd(d):
    return next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)


def _treats_as_order_key(p, ask, col):
    """True when a proposal (or its ask text) presents `col` as the order key / one-order-many-rows entity."""
    if p.get("key") == col:
        if p.get("kind") in ("per_key_rows", "per_key_ratio", "detail_rows", "detail_ratio"):
            return True
        if (p.get("rebuild") or {}).get("shape") in ("per_key", "detail"):
            return True
    if ask and re.search(
        rf'per\s+"{re.escape(col)}"\s*\(\s*one order|\u6309\u300c{re.escape(col)}\u300d\uff08\u4e00\u5355\u591a\u884c',
        ask,
        re.I,
    ):
        return True
    return False


def _answers(d, order_id=None, skip=(), **extra):
    """Bulk-accept suggestions; leave order_id / derived_dimensions as given (or omitted)."""
    ans, via = {}, {}
    skip = set(skip)
    if order_id is None:
        skip.add("order_id")
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] not in skip:
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(
        date_column="dt", template="orders",
        measure_columns=["rev_a"], measure_roles={"rev_a": "amount"},
        dimensions=["grp_c"], single_point_share=0.5, _via=via, **extra,
    )
    if order_id is not None:
        ans["order_id"] = order_id
    return ans


def _records(ws):
    return json.loads((ws / "intake.json").read_text(encoding="utf-8"))["confirmed"].get(
        "derived_dimensions") or []


def test_first_read_unique_order_id_sparse_date_does_not_treat_customer_as_order(tmp_path):
    """First read: unique order number present; sparse date must not make customer the order key."""
    orders = _one_row_per_order_with_sparse_date()
    d = intake.init([_write(tmp_path / "in", orders)], tmp_path / "ws", lang="en")
    main = d["tables"][d["main"]]
    assert "ord_k" in (main.get("row_keys") or []) or orders["ord_k"].is_unique
    assert "sparse_dt" in (main.get("date_columns") or [])
    assert "dt" in (main.get("date_columns") or [])

    q = _dd(d)
    ask = (q or {}).get("ask") or ""
    props = list((q or {}).get("proposals") or [])
    for p in props:
        assert not _treats_as_order_key(p, ask, "cust_c"), (
            "first read must not treat cust_c as the order key when ord_k is already unique; "
            f"sparse_dt must not create a false one-order-many-rows proposal; got {p!r} ask={ask!r}"
        )
    assert not _treats_as_order_key({}, ask, "cust_c"), (
        f"ask text must not describe cust_c as one order / many rows; got ask={ask!r}"
    )
    # If the question still suggests adopt, it must not be for a customer-as-order proposal.
    if q is not None and any(_treats_as_order_key(p, "", "cust_c") for p in props):
        assert q.get("suggested") != "adopt"


def test_unconfirmed_order_id_does_not_adopt_draft_order_key(tmp_path):
    """Missing order_id or order_id=none: draft order key stays a proposal; not adopted."""
    orders = _one_row_per_order_with_sparse_date()
    folder = _write(tmp_path / "in", orders)

    for label, oid in (("missing", None), ("none", "none"), ("empty", "")):
        ws = tmp_path / f"ws_{label}"
        d = intake.init([folder], ws, lang="en")
        q = _dd(d)
        if q is None:
            continue
        # Leave derived_dimensions unanswered → would normally take suggested adopt.
        intake.confirm(ws, _answers(d, order_id=oid, skip=("derived_dimensions",)))
        rec = _records(ws)
        for r in rec:
            if r.get("key"):
                assert not r.get("adopted"), (
                    f"order_id {label!r}: key-based draft must not be adopted; got {r!r}"
                )


def test_explicit_none_on_derived_dimensions_still_respected(tmp_path):
    """Explicit Do not use still leaves derived dimensions out, even after confirming order id."""
    orders = _one_row_per_order_with_sparse_date()
    d = intake.init([_write(tmp_path / "in", orders)], tmp_path / "ws", lang="en")
    intake.confirm(tmp_path / "ws", _answers(
        d, order_id="ord_k", skip=(), derived_dimensions="none",
    ))
    rec = _records(tmp_path / "ws")
    assert all(not x.get("adopted") for x in rec), rec
    assert all(x.get("answer") == "none" for x in rec)
