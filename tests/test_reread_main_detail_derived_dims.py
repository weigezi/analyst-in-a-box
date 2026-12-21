"""After a first read proposes detail-derived dimensions, re-reading a self-built main must not drop that quietly.

Path under test: intake.init → then intake.init again on a newly written main (re-read), not confirm-time joins
and not direct calls to internal rebuild helpers.

1. Orders + detail: product proposes detail-level derived dimensions and says how they are computed.
2. Re-read a self-built main while the detail table is still in this run's inputs: those detail-derived dimensions
   are still proposed, with how to compute (detail table named).
3. Re-read a self-built main while the detail table is not in this run's inputs: product says the missing piece is
   the detail table; it must not present the earlier detail-derived dimensions as already usable. Per-customer
   dimensions may still be proposed — that must not stand in for the missing-detail notice.
4. Shape differs from a lone orders+lines pair: one customer has many orders.

Every table is invented here (seeds 91–93); nothing is read from outside tmp_path. No exam table or column name
is hard-coded.
"""

import re

import numpy as np
import pandas as pd

from aib import intake


def _bookings_one_customer_many_orders(seed=91, start="2025-03-01", end="2026-02-26", per_day=12):
    """Main: one row per order; a customer books 1–3 orders. Detail: people of each order.

    One customer → many orders is deliberate (not the common 'one order, many line rows on the main table' shape).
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
    """Plain words: the missing piece is the detail table (named), not a silent drop."""
    if not text:
        return False
    if detail_name not in text:
        return False
    return bool(
        re.search(r"missing|not in .*inputs|absent|unavailable|缺|没有|不在", text, re.I)
    )


def test_first_read_proposes_detail_derived_dimensions_and_says_how(tmp_path):
    orders, lines = _bookings_one_customer_many_orders()
    folder = _write_tables(tmp_path / "in1", {"bookings": orders, "people": lines})
    d = intake.init([folder], tmp_path / "ws", lang="en")
    q = _dd(d)
    assert q is not None and q["suggested"] == "adopt"
    kinds = {p["kind"] for p in (q.get("proposals") or [])}
    assert "detail_rows" in kinds and "detail_ratio" in kinds, kinds
    for p in q["proposals"]:
        if p["kind"] in ("detail_rows", "detail_ratio"):
            assert p.get("detail_table") == "people"
            assert (p.get("rebuild") or {}).get("detail_table") == "people"
    ask = q["ask"]
    assert "people" in ask and ("detail" in ask.lower() or "明细" in ask)


def test_reread_self_built_main_with_detail_still_proposes_detail_dims_and_how(tmp_path):
    """Re-read path: first orders+detail, then a self-built main with the detail table still in inputs."""
    orders, lines = _bookings_one_customer_many_orders(seed=92)
    ws = tmp_path / "ws"
    d1 = intake.init([_write_tables(tmp_path / "in1", {"bookings": orders, "people": lines})], ws, lang="en")
    q1 = _dd(d1)
    assert q1 is not None
    kinds1 = {p["kind"] for p in q1["proposals"]}
    assert "detail_rows" in kinds1

    # Self-built main: same order rows written under a new table name; detail still present.
    d2 = intake.init(
        [_write_tables(tmp_path / "in2", {"built_main": orders, "people": lines})],
        ws,
        lang="en",
    )
    q2 = _dd(d2)
    assert q2 is not None, [x["id"] for x in d2["questions"]]
    kinds2 = {p["kind"] for p in (q2.get("proposals") or [])}
    assert "detail_rows" in kinds2 and "detail_ratio" in kinds2, kinds2
    for p in q2["proposals"]:
        if p["kind"] in ("detail_rows", "detail_ratio"):
            assert p.get("detail_table") == "people"
            assert (p.get("rebuild") or {}).get("detail_table") == "people"
    assert "people" in q2["ask"] and ("detail" in q2["ask"].lower() or "明细" in q2["ask"])


def test_reread_self_built_main_without_detail_says_detail_table_missing(tmp_path):
    """Re-read path: after detail dims were proposed, re-read a self-built main without the detail table.

    Must name that the detail table is what is missing. Must not present those detail-derived dimensions as
    already usable. Per-customer (one customer, many orders) dimensions may still appear — that is fine, but
    must not replace the missing-detail notice.
    """
    orders, lines = _bookings_one_customer_many_orders(seed=93)
    ws = tmp_path / "ws"
    d1 = intake.init([_write_tables(tmp_path / "in1", {"bookings": orders, "people": lines})], ws, lang="en")
    q1 = _dd(d1)
    assert q1 is not None
    assert any(p.get("detail_table") == "people" for p in q1["proposals"])
    prior_detail_kinds = {p["kind"] for p in q1["proposals"] if p.get("detail_table") == "people"}
    assert prior_detail_kinds & {"detail_rows", "detail_ratio"}

    # Self-built main only — detail table not in this run's inputs.
    d2 = intake.init([_write_tables(tmp_path / "in2", {"built_main": orders})], ws, lang="en")
    q2 = _dd(d2)

    # Product-visible words: missing piece is the detail table (named). Prefer the derived_dimensions ask;
    # also accept a dedicated note/evidence field on that question or on the draft root.
    surfaces = []
    if q2 is not None:
        surfaces.append(q2.get("ask") or "")
        surfaces.append(q2.get("evidence") or "")
        surfaces.append(q2.get("note") or "")
        surfaces.append(str(q2.get("missing_detail") or ""))
    surfaces.append(str(d2.get("missing_detail") or ""))
    surfaces.append(str(d2.get("notes") or ""))
    blob = "\n".join(surfaces)
    assert _says_missing_detail(blob, "people"), (
        "re-read without the detail table must say the missing piece is that detail table; "
        f"got surfaces={surfaces!r}"
    )

    # Must not present the earlier detail-derived dimensions as already usable.
    if q2 is not None:
        props = q2.get("proposals") or []
        for p in props:
            assert p.get("kind") not in ("detail_rows", "detail_ratio"), p
            assert p.get("detail_table") != "people" or p.get("available") is False
        # If adopt is still suggested, it must not be adopting the missing detail dims as if they were ready.
        if props:
            assert not any(p.get("kind") in ("detail_rows", "detail_ratio") for p in props)

    # Per-customer dims are allowed (one customer → many orders shape); they must not stand in for the notice.
    # (Assertion above already requires the missing-detail words even when per_key proposals exist.)
    if q2 is not None:
        keys = {p.get("key") for p in (q2.get("proposals") or [])}
        # cust_c may appear; that is fine
        assert "people" not in keys or _says_missing_detail(blob, "people")
