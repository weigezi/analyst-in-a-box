"""Sparse-date span guards apply only when shape already shows one row per order.

Chef walk (neutral tables only):
1. Bypass: one order, many rows; order-number column repeats; no unique order-number column;
   the only date column is very sparse. First read must still propose that repeating order
   number (baseline e84108b5). Same table with a filled order date added must still propose it.
2. Unique row number + repeating order number: main has a unique row id, the order number
   repeats, and on a filled date the order number looks like one-order-many-rows. Even with an
   extra sparse date, keep proposing that repeating order number (not drop it because a unique
   column exists).
3. Shape recognition is by uniqueness / repeats / filled dates — not by field-name tokens.
   Do not treat "any unique column" alone as "unique order-number column".

Path: intake.init / _order_key. Every table is invented here (seeds 502 / 603 / 704);
nothing is read from outside tmp_path. No exam table or column name is hard-coded.
"""

import re

import numpy as np
import pandas as pd

from aib import draft, intake


def _multi_row_orders_sparse_only(seed=502):
    """Lines: repeating ord_k, no unique id column, only a sparse date (fill << 0.9)."""
    rng = np.random.default_rng(seed)
    n_ord = draft.MAX_DIM_VALUES + 40
    sizes = rng.choice([2, 3, 4], n_ord, p=[0.4, 0.4, 0.2])
    oids = np.repeat(np.arange(n_ord), sizes)
    n = len(oids)
    sparse = pd.Series([pd.NaT] * n, dtype="datetime64[ns]")
    pos = 0
    for oi, sz in enumerate(sizes):
        day = pd.Timestamp("2025-03-01") + pd.Timedelta(days=oi % 60)
        # Only a minority of orders get dates; when filled, two rows share one day (tight).
        if oi % 4 == 0:
            for j in range(min(2, sz)):
                sparse.iloc[pos + j] = day
        pos += sz
    frame = pd.DataFrame({
        "ord_k": [f"o{i}" for i in oids],
        "sparse_dt": sparse,
        "grp_c": rng.choice(["u", "v", "w"], n),
        "rev_a": rng.lognormal(np.log(30), 0.4, n).round(2),
    })
    assert not frame["ord_k"].is_unique
    assert float(frame["sparse_dt"].notna().mean()) < 0.5
    assert float((frame.groupby("ord_k").size() >= 2).mean()) >= 0.1
    return frame, sizes


def _with_filled_order_date(frame, sizes):
    """Same multi-row lines plus a filled order date (same day per order)."""
    odense = []
    for oi, sz in enumerate(sizes):
        base = pd.Timestamp("2025-01-01") + pd.Timedelta(days=int(oi))
        odense.extend([base] * int(sz))
    out = frame.copy()
    out["dt"] = pd.to_datetime(odense).strftime("%Y-%m-%d")
    assert float(pd.to_datetime(out["dt"]).notna().mean()) >= 0.9
    return out


def _unique_row_id_repeating_order(seed=704):
    """Unique row_n + repeating ord_k; filled date shows one-order-many-rows; plus sparse date."""
    frame, sizes = _multi_row_orders_sparse_only(seed=seed)
    frame = _with_filled_order_date(frame, sizes)
    frame = frame.copy()
    frame.insert(0, "row_n", list(range(len(frame))))
    assert frame["row_n"].is_unique
    assert not frame["ord_k"].is_unique
    return frame


def _write(folder, frame, name="lines.csv"):
    folder.mkdir(parents=True, exist_ok=True)
    frame.to_csv(folder / name, index=False)
    return folder


def _dd(d):
    return next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)


def _treats_as_order_key(p, ask, col):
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


def _proposes_order_key(d, col):
    q = _dd(d)
    ask = (q or {}).get("ask") or ""
    props = list((q or {}).get("proposals") or [])
    if any(_treats_as_order_key(p, ask, col) for p in props):
        return True
    if _treats_as_order_key({}, ask, col):
        return True
    return False


def test_multi_row_sparse_only_date_still_proposes_order_key(tmp_path):
    """No unique order-number column; only sparse date → keep proposing repeating ord_k."""
    frame, _sizes = _multi_row_orders_sparse_only()
    d = intake.init([_write(tmp_path / "in", frame)], tmp_path / "ws", lang="en")
    main = d["tables"][d["main"]]
    assert not (main.get("row_keys") or []), (
        "bypass must not invent a unique order-number / row-key column; "
        f"got row_keys={main.get('row_keys')!r}"
    )
    assert "sparse_dt" in (main.get("date_columns") or [])
    assert not _proposes_order_key(d, "cust_c")  # column absent; sanity
    assert _proposes_order_key(d, "ord_k"), (
        "one-order-many-rows with only a sparse date must still propose ord_k "
        "(baseline e84108b5); sparse-date guards must not apply without a unique order-number column"
    )


def test_multi_row_sparse_plus_filled_date_still_proposes_order_key(tmp_path):
    """Same bypass with a filled order date added → still propose ord_k."""
    frame, sizes = _multi_row_orders_sparse_only(seed=603)
    frame = _with_filled_order_date(frame, sizes)
    d = intake.init([_write(tmp_path / "in", frame)], tmp_path / "ws", lang="en")
    assert _proposes_order_key(d, "ord_k"), (
        "repeating ord_k on a filled order date must still be proposed as the order key"
    )


def test_unique_row_id_not_enough_to_drop_repeating_order_key(tmp_path):
    """Unique row_n alone is not a unique order-number column; keep proposing repeating ord_k."""
    frame = _unique_row_id_repeating_order()
    d = intake.init([_write(tmp_path / "in", frame)], tmp_path / "ws", lang="en")
    main = d["tables"][d["main"]]
    assert "row_n" in (main.get("row_keys") or [])
    assert _proposes_order_key(d, "ord_k"), (
        "unique row_n + repeating ord_k that looks like one-order-many-rows on a filled date "
        "must still propose ord_k; do not treat any unique column as a unique order-number column"
    )
