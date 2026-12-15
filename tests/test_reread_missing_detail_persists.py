"""Same workspace: every re-read without the detail table must still say the missing piece is that detail table.

The earlier check (test_reread_main_detail_derived_dims) only covered the first re-read without the detail table.
This file covers what that missed:

1. After a first re-read without the detail table already said it was missing, a consecutive second re-read
   without the detail table must still say so.
2. After the person confirms and adopts the detail-derived dimensions, re-reading without the detail table
   three times: the 2nd and 3rd times must still say the missing piece is the detail table (not only the 1st).

Path under test: intake.init → intake.init again (re-read / re-init) on the same workspace. Not internal helpers,
and not a check that only differs by order-id vs draft key.

Shape: one customer → many orders (not a lone orders+lines-on-the-main shape). Every table is invented here
(seeds 94–95); nothing is read from outside tmp_path. No exam table or column name is hard-coded.
"""

import re

import numpy as np
import pandas as pd

from aib import intake


def _bookings_one_customer_many_orders(seed=94, start="2025-03-01", end="2026-02-26", per_day=12):
    """Main: one row per order; a customer books 1–3 orders. Detail: people of each order."""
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
    if not text:
        return False
    if detail_name not in text:
        return False
    return bool(
        re.search(r"missing|not in .*inputs|absent|unavailable|缺|没有|不在", text, re.I)
    )


def _surfaces(d):
    q = _dd(d)
    parts = []
    if q is not None:
        parts.append(q.get("ask") or "")
        parts.append(q.get("evidence") or "")
        parts.append(q.get("note") or "")
        parts.append(str(q.get("missing_detail") or ""))
    parts.append(str(d.get("missing_detail") or ""))
    parts.append(str(d.get("notes") or ""))
    return parts


def _assert_says_missing_detail(d, detail_name, *, which):
    surfaces = _surfaces(d)
    blob = "\n".join(surfaces)
    assert _says_missing_detail(blob, detail_name), (
        f"{which}: re-read without the detail table must say the missing piece is that detail table; "
        f"got surfaces={surfaces!r}"
    )
    q = _dd(d)
    if q is not None:
        for p in q.get("proposals") or []:
            assert p.get("kind") not in ("detail_rows", "detail_ratio"), p
            assert p.get("detail_table") != detail_name or p.get("available") is False


def _answers_adopt(d, order_id="ord_k"):
    """Bulk-accept suggestions; confirm order id; leave derived_dimensions unanswered so adopt is the default."""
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


def test_second_reread_without_detail_still_says_detail_table_missing(tmp_path):
    """Same workspace: first re-read without detail says missing; consecutive second re-read must still say so."""
    orders, lines = _bookings_one_customer_many_orders(seed=94)
    ws = tmp_path / "ws"
    d1 = intake.init([_write_tables(tmp_path / "in1", {"bookings": orders, "people": lines})], ws, lang="en")
    q1 = _dd(d1)
    assert q1 is not None
    assert any(p.get("detail_table") == "people" for p in q1["proposals"])

    d2 = intake.init([_write_tables(tmp_path / "in2", {"built_main": orders})], ws, lang="en")
    _assert_says_missing_detail(d2, "people", which="first re-read without detail")

    d3 = intake.init([_write_tables(tmp_path / "in3", {"built_main_again": orders})], ws, lang="en")
    _assert_says_missing_detail(d3, "people", which="second consecutive re-read without detail")


def test_after_adopt_later_rereads_without_detail_still_say_missing(tmp_path):
    """Confirm and adopt detail dims, then re-read without the detail table three times: 2nd and 3rd must still say."""
    orders, lines = _bookings_one_customer_many_orders(seed=95)
    ws = tmp_path / "ws"
    d1 = intake.init([_write_tables(tmp_path / "in1", {"bookings": orders, "people": lines})], ws, lang="en")
    q1 = _dd(d1)
    assert q1 is not None and q1["suggested"] == "adopt"
    assert any(p.get("kind") in ("detail_rows", "detail_ratio") for p in q1["proposals"])
    intake.confirm(ws, _answers_adopt(d1, order_id="ord_k"))

    drafts = []
    for i in range(1, 4):
        d = intake.init(
            [_write_tables(tmp_path / f"in_miss_{i}", {"built_main": orders})],
            ws,
            lang="en",
        )
        drafts.append(d)
        _assert_says_missing_detail(d, "people", which=f"post-adopt re-read without detail #{i}")

    # Explicitly require the later ones (the regression): not only the first post-adopt re-read.
    _assert_says_missing_detail(drafts[1], "people", which="post-adopt re-read without detail #2")
    _assert_says_missing_detail(drafts[2], "people", which="post-adopt re-read without detail #3")
