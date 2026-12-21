"""Same workspace: consecutive re-reads must keep a previously confirmed order column.

Path under test: intake.init → confirm (order column + two detail-derived dimensions)
→ intake.init again (re-read) → confirm without answering order_id → intake.init a
third time → confirm again without answering order_id. Not internal helpers.

A confirmed order column is workspace state. Re-reading, with or without the detail
table, does not ask the person to name that column again. Missing / None / "" on
this confirm is unanswered, not an explicit "none". Only an explicit "none" (or
answering a different column) changes it. After an explicit "none", a later re-read
that leaves order_id unanswered must not restore the earlier column or dimensions.

Every table is invented here; nothing is read from outside tmp_path. No exam table
or column name is hard-coded.
"""

import json

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake


def _bookings_one_customer_many_orders(seed=901, start="2025-03-01", end="2026-02-26", per_day=12):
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


def _answers_adopt(d, order_id="ord_k", **extra):
    """Bulk-accept suggestions; leave derived_dimensions unanswered unless given in extra."""
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] != "derived_dimensions":
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(
        date_column="dt", order_id=order_id, template="orders",
        measure_columns=["rev_a"], measure_roles={"rev_a": "amount"},
        dimensions=["grp_c"], single_point_share=0.5, _via=via, **extra,
    )
    return ans


def _unanswered_order_id(ans, mode):
    """This confirm does not answer order_id: missing key, None, or empty string."""
    out = dict(ans)
    if mode == "omit":
        out.pop("order_id", None)
    elif mode == "None":
        out["order_id"] = None
    elif mode == "empty":
        out["order_id"] = ""
    else:
        raise ValueError(mode)
    return out


def _intake(ws_path):
    return json.loads((ws_path / "intake.json").read_text(encoding="utf-8"))


def _adopted_detail(ws_path):
    rec = _intake(ws_path)["confirmed"].get("derived_dimensions") or []
    return [x for x in rec if x.get("adopted") and x.get("kind") in ("detail_rows", "detail_ratio")]


def _from_detail(ws_path):
    proj = yaml.safe_load((ws_path / "project.yaml").read_text(encoding="utf-8"))
    return [s for src in proj["sources"].values() for s in (src.get("derive_columns") or [])
            if s.get("op") == "from_detail"]


def _model_dims(ws_path):
    model = yaml.safe_load((ws_path / "model.yaml").read_text(encoding="utf-8"))
    return set((model.get("dimensions") or {}).keys())


def _main_source_key(ws_path):
    data = _intake(ws_path)
    main = data["confirmed"]["main"]
    proj = yaml.safe_load((ws_path / "project.yaml").read_text(encoding="utf-8"))
    src = (proj.get("sources") or {}).get(main) or {}
    if src.get("type") == "join":
        base = src.get("base")
        src = (proj.get("sources") or {}).get(base) or src
    return src.get("key")


def _prep_adopted(tmp_path, seed):
    """First read + confirm adopting two detail-derived dimensions on the order column."""
    orders, lines = _bookings_one_customer_many_orders(seed=seed)
    ws = tmp_path / "ws"
    d1 = intake.init([_write_tables(tmp_path / "in1", {"bookings": orders, "people": lines})], ws, lang="en")
    q1 = _dd(d1)
    assert q1 is not None and q1["suggested"] == "adopt"
    kinds1 = {p["kind"] for p in q1["proposals"]}
    assert "detail_rows" in kinds1 and "detail_ratio" in kinds1
    ans1 = _answers_adopt(d1, order_id="ord_k")
    assert "derived_dimensions" not in ans1
    intake.confirm(ws, ans1)
    adopted1 = _adopted_detail(ws)
    assert len(adopted1) == 2, adopted1
    dims1 = {x["dimension"] for x in adopted1}
    assert dims1 <= _model_dims(ws)
    assert _from_detail(ws)
    assert all(x.get("key") == "ord_k" for x in adopted1), adopted1
    assert all(x.get("key_status") == "confirmed" for x in adopted1), adopted1
    assert _main_source_key(ws) == "ord_k"
    return ws, dims1, orders, lines, adopted1


def _assert_kept(ws, dims1, where):
    adopted = _adopted_detail(ws)
    assert len(adopted) == 2, f"{where}: adopted detail dims dropped; got={adopted!r}"
    assert {x["dimension"] for x in adopted} == dims1, (where, dims1, adopted)
    assert all(x.get("key") == "ord_k" for x in adopted), (where, adopted)
    assert all(x.get("key_status") == "confirmed" for x in adopted), (where, adopted)
    assert dims1 <= _model_dims(ws), (
        f"{where}: model lost band dimensions; model={_model_dims(ws)!r} expected={dims1!r}"
    )
    assert _from_detail(ws), f"{where}: project.yaml lost from_detail specs"
    assert _main_source_key(ws) == "ord_k", (
        f"{where}: confirmed order column was not kept; key={_main_source_key(ws)!r}"
    )


def _reread_without_detail(folder, ws, orders):
    return intake.init([_write_tables(folder, {"built_main": orders})], ws, lang="en")


def _reread_with_detail(folder, ws, orders, lines):
    return intake.init([_write_tables(folder, {"bookings": orders, "people": lines})], ws, lang="en")


def _confirm_unanswered(ws, draft, mode):
    ans = _unanswered_order_id(_answers_adopt(draft, order_id="ord_k"), mode)
    assert "derived_dimensions" not in ans
    intake.confirm(ws, ans)


@pytest.mark.parametrize("mode1,mode2", [
    ("omit", "omit"),
    ("None", "None"),
    ("empty", "empty"),
    ("omit", "None"),
    ("None", "empty"),
    ("empty", "omit"),
], ids=[
    "omit_then_omit",
    "None_then_None",
    "empty_then_empty",
    "omit_then_None",
    "None_then_empty",
    "empty_then_omit",
])
def test_two_rereads_without_detail_unanswered_order_id_keeps_confirmed(tmp_path, mode1, mode2):
    """Two re-reads without the detail table; both confirms leave order_id unanswered → keep."""
    ws, dims1, orders, _lines, _adopted1 = _prep_adopted(tmp_path, seed=901)
    d2 = _reread_without_detail(tmp_path / "in2", ws, orders)
    _confirm_unanswered(ws, d2, mode1)
    _assert_kept(ws, dims1, f"after first re-read without detail ({mode1})")
    d3 = _reread_without_detail(tmp_path / "in3", ws, orders)
    q3 = _dd(d3)
    props = list((q3 or {}).get("proposals") or [])
    for p in props:
        if p.get("kind") in ("detail_rows", "detail_ratio", "per_key_rows", "per_key_ratio"):
            assert p.get("key") == "ord_k", (
                f"second re-read must still treat the confirmed column as the order; got {p!r}"
            )
            assert p.get("key") != "cust_c"
    _confirm_unanswered(ws, d3, mode2)
    _assert_kept(ws, dims1, f"after second re-read without detail ({mode1} then {mode2})")


@pytest.mark.parametrize("mode1,mode2", [
    ("omit", "omit"),
    ("None", "None"),
    ("empty", "empty"),
    ("omit", "None"),
    ("None", "empty"),
    ("empty", "omit"),
], ids=[
    "omit_then_omit",
    "None_then_None",
    "empty_then_empty",
    "omit_then_None",
    "None_then_empty",
    "empty_then_omit",
])
def test_two_rereads_with_detail_unanswered_order_id_keeps_confirmed(tmp_path, mode1, mode2):
    """Two re-reads that still include the detail table; both confirms leave order_id unanswered → keep."""
    ws, dims1, orders, lines, _adopted1 = _prep_adopted(tmp_path, seed=902)
    d2 = _reread_with_detail(tmp_path / "in2", ws, orders, lines)
    q2 = _dd(d2)
    assert q2 is not None
    assert any(p.get("key") == "ord_k" and p.get("kind") in ("detail_rows", "detail_ratio")
               for p in (q2.get("proposals") or [])), q2
    _confirm_unanswered(ws, d2, mode1)
    _assert_kept(ws, dims1, f"after first re-read with detail ({mode1})")
    d3 = _reread_with_detail(tmp_path / "in3", ws, orders, lines)
    q3 = _dd(d3)
    props = list((q3 or {}).get("proposals") or [])
    for p in props:
        if p.get("kind") in ("detail_rows", "detail_ratio", "per_key_rows", "per_key_ratio"):
            assert p.get("key") == "ord_k", (
                f"second re-read with detail must still treat the confirmed column as the order; got {p!r}"
            )
    _confirm_unanswered(ws, d3, mode2)
    _assert_kept(ws, dims1, f"after second re-read with detail ({mode1} then {mode2})")


def test_explicit_none_then_reread_unanswered_does_not_restore(tmp_path):
    """After a re-read that answers order_id=none, a later unanswered re-read must not restore."""
    ws, dims1, orders, _lines, _adopted1 = _prep_adopted(tmp_path, seed=903)
    d2 = _reread_without_detail(tmp_path / "in2", ws, orders)
    ans2 = _answers_adopt(d2, order_id="none")
    assert "derived_dimensions" not in ans2
    intake.confirm(ws, ans2)
    assert _adopted_detail(ws) == [], _adopted_detail(ws)
    assert not (dims1 & _model_dims(ws)), dims1 & _model_dims(ws)

    d3 = _reread_without_detail(tmp_path / "in3", ws, orders)
    _confirm_unanswered(ws, d3, "omit")
    assert _adopted_detail(ws) == [], (
        f"after explicit none, a later unanswered re-read must not restore detail dims; "
        f"got={_adopted_detail(ws)!r}"
    )
    assert not (dims1 & _model_dims(ws)), dims1 & _model_dims(ws)
    kept_confirmed = [
        x for x in (_intake(ws)["confirmed"].get("derived_dimensions") or [])
        if x.get("key") == "ord_k" and x.get("key_status") == "confirmed" and x.get("adopted")
    ]
    assert kept_confirmed == [], kept_confirmed
