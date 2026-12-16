"""After order id is confirmed, re-reading a self-built one-row-per-order main must not treat customer as order.

Chef walk (neutral tables only):
1. Orders + detail → confirm which column is the order id.
2. Rebuild into a one-row-per-order main without the detail table; re-read on the same workspace.
3. Derived dimensions must not switch the order key to the customer column, or speak of the customer as
   "one order, many rows". Per-customer dimensions may still appear in other forms — that must not replace the
   missing-detail notice, and must not call the customer the order when the order id is already confirmed.

Path: intake.init → confirm(order_id) → intake.init again (re-read). Every table is invented here (seed 301);
nothing is read from outside tmp_path. No exam table or column name is hard-coded.
"""

import re

import numpy as np
import pandas as pd

from aib import intake


def _bookings_one_customer_many_orders(seed=301, start="2025-03-01", end="2026-02-26", per_day=12):
    """Main: one row per order; a customer books 1–3 orders close in time. Detail: people of each order.

    Customer keys deliberately pass a tight time span (orders of one customer within a few days), so shape alone
    can mistake the customer column for an order key on a one-row-per-order main — the defect under test.
    """
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    order_keys = np.array([f"o{i:05d}" for i in range(n)])
    sizes, i = [], 0
    while i < n:
        k = int(rng.choice([1, 2, 3], p=[0.45, 0.35, 0.2]))
        sizes.append(min(k, n - i))
        i += k
    cust = np.repeat(np.arange(len(sizes)), sizes)
    first = pd.Series(od).groupby(cust).transform("first").to_numpy()
    od = first + pd.to_timedelta(rng.integers(0, 3, n), unit="D").to_numpy()
    people = rng.choice([1, 2, 3, 4], n, p=[0.3, 0.3, 0.25, 0.15])
    grp = rng.choice(["u", "v", "w"], n, p=[0.5, 0.3, 0.2])
    orders = pd.DataFrame({
        "ord_k": order_keys,
        "dt": pd.to_datetime(od).strftime("%Y-%m-%d"),
        "cust_c": [f"c{c}" for c in cust],
        "grp_c": grp,
        "rev_a": (rng.lognormal(np.log(280.0), 0.55, n) + 9 * people).round(2),
    })
    assert orders.groupby("cust_c").size().max() >= 2
    assert orders["ord_k"].is_unique
    rep = np.repeat(np.arange(n), people)
    lines = pd.DataFrame({
        "pax_k": [f"p{j}" for j in range(len(rep))],
        "ord_k": order_keys[rep],
        "dt": orders["dt"].to_numpy()[rep],
    })
    return orders, lines


def _write_tables(folder, frames: dict):
    folder.mkdir(parents=True, exist_ok=True)
    for name, f in frames.items():
        f.to_csv(folder / f"{name}.csv", index=False)
    return folder


def _dd(d):
    return next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)


def _says_missing_detail(text, detail_name):
    if not text:
        return False
    if detail_name not in text:
        return False
    return bool(
        re.search(r"missing|not in .*inputs|absent|unavailable|缺|没有|不在", text, re.I)
    )


def _answers(d, order_id="ord_k"):
    """Bulk-accept suggestions; confirm the order id; leave derived_dimensions unanswered (adopt by default)."""
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] != "derived_dimensions":
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(
        date_column="dt", order_id=order_id, template="orders",
        measure_columns=["rev_a"], measure_roles={"rev_a": "amount"},
        dimensions=["grp_c"], single_point_share=0.5, _via=via,
    )
    return ans


def _treats_as_order_key(p, ask, col):
    """True when a proposal (or its ask text) presents `col` as the order key / one-order-many-rows entity."""
    if p.get("key") == col:
        # per_key_* always frames its key as the order; detail_* would also name it as the order key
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


def test_after_order_id_confirmed_reread_without_detail_does_not_treat_customer_as_order(tmp_path):
    """Confirmed order id stays the order key; re-read of a one-row main without detail must not call customer the order."""
    orders, lines = _bookings_one_customer_many_orders()
    ws = tmp_path / "ws"
    d1 = intake.init([_write_tables(tmp_path / "in1", {"bookings": orders, "people": lines})], ws, lang="en")
    q1 = _dd(d1)
    assert q1 is not None
    assert any(p.get("key") == "ord_k" and p.get("detail_table") == "people" for p in q1["proposals"])
    intake.confirm(ws, _answers(d1, order_id="ord_k"))

    # Self-built one-row-per-order main; detail table not in this run's inputs.
    d2 = intake.init([_write_tables(tmp_path / "in2", {"built_main": orders})], ws, lang="en")
    q2 = _dd(d2)
    surfaces = []
    if q2 is not None:
        surfaces.extend([q2.get("ask") or "", q2.get("evidence") or "", q2.get("note") or "",
                         str(q2.get("missing_detail") or "")])
    surfaces.extend([str(d2.get("missing_detail") or ""), str(d2.get("notes") or "")])
    blob = "\n".join(surfaces)
    assert _says_missing_detail(blob, "people"), (
        "re-read without the detail table must still say the missing piece is that detail table; "
        f"got surfaces={surfaces!r}"
    )

    ask = (q2 or {}).get("ask") or ""
    props = list((q2 or {}).get("proposals") or [])
    # Must not present the customer column as the order key once order id was confirmed.
    for p in props:
        assert not _treats_as_order_key(p, ask, "cust_c"), (
            f"after order_id=ord_k was confirmed, re-read must not treat cust_c as the order key; got {p!r} ask={ask!r}"
        )
    assert not _treats_as_order_key({}, ask, "cust_c"), (
        f"ask text must not describe cust_c as one order / many rows; got ask={ask!r}"
    )
    # If any key-based proposal remains, its order key must be the confirmed column (not a substitute).
    for p in props:
        if p.get("kind") in ("per_key_rows", "per_key_ratio", "detail_rows", "detail_ratio") or (
            (p.get("rebuild") or {}).get("shape") in ("per_key", "detail")
        ):
            assert p.get("key") == "ord_k", p
