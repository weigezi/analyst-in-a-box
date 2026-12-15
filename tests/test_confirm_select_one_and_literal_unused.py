"""Confirm step: selecting one prior adopted detail dim keeps only that one;
literal 「不用」 / "Do not use" (and list forms) are explicit refusal and drop.

Path under test: intake.init → confirm (adopt two) → optionally re-read without
detail → confirm again with an explicit answer. Not internal helpers.

Cases:
1. Same draft, no re-read: answer = one prior adopted dim name → only that one.
2. Same workspace re-read (missing detail noted), detail file still on disk:
   answer = one prior adopted dim name → only that one (not both, not neither).
3. Literal 「不用」, list 「不用」, "Do not use", list "Do not use" → drop (pre and
   post re-read). Option value none / list none still drop.
4. After re-read: unanswered / None / "" / adopt → keep both (do not regress).

Every table is invented here; nothing is read from outside tmp_path. No exam
table or column name is hard-coded.
"""

import json
import re

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake


def _bookings_one_customer_many_orders(seed=511, start="2025-03-01", end="2026-02-26", per_day=12):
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


def _says_missing_detail(text, detail_name):
    if not text:
        return False
    if detail_name not in text:
        return False
    return bool(
        re.search(r"missing|not in .*inputs|absent|unavailable|缺|没有|不在", text, re.I)
    )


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


def _adopted_detail(ws_path):
    rec = json.loads((ws_path / "intake.json").read_text(encoding="utf-8"))["confirmed"].get(
        "derived_dimensions") or []
    return [x for x in rec if x.get("adopted") and x.get("kind") in ("detail_rows", "detail_ratio")]


def _from_detail(ws_path):
    proj = yaml.safe_load((ws_path / "project.yaml").read_text(encoding="utf-8"))
    return [s for src in proj["sources"].values() for s in (src.get("derive_columns") or [])
            if s.get("op") == "from_detail"]


def _model_dims(ws_path):
    model = yaml.safe_load((ws_path / "model.yaml").read_text(encoding="utf-8"))
    return set((model.get("dimensions") or {}).keys())


def _prep_adopted(tmp_path, seed):
    """First read + confirm adopting two detail-derived dimensions. Returns ws, draft, dims, orders."""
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
    return ws, d1, dims1, orders, adopted1


def _reread_without_detail(tmp_path, ws, orders):
    """Self-built main in another input folder; detail not in this run's inputs."""
    d2 = intake.init([_write_tables(tmp_path / "in2", {"built_main": orders})], ws, lang="en")
    surfaces = [
        str(d2.get("missing_detail") or ""),
        str(d2.get("notes") or ""),
    ]
    q2 = _dd(d2)
    if q2 is not None:
        surfaces.extend([q2.get("ask") or "", q2.get("note") or "", str(q2.get("missing_detail") or "")])
    blob = "\n".join(surfaces)
    assert _says_missing_detail(blob, "people"), surfaces
    assert len(_adopted_detail(ws)) == 2
    assert (tmp_path / "in1" / "people.csv").is_file()
    return d2


def test_same_draft_select_one_keeps_only_chosen(tmp_path):
    """No re-read: answering with one prior adopted dim name keeps only that one."""
    ws, d1, dims1, _orders, adopted1 = _prep_adopted(tmp_path, seed=511)
    pick = next(x["dimension"] for x in adopted1 if x["kind"] == "detail_rows")
    other = (dims1 - {pick}).pop()
    intake.confirm(ws, _answers_adopt(d1, order_id="ord_k", derived_dimensions=pick))
    adopted2 = _adopted_detail(ws)
    assert len(adopted2) == 1, (
        f"select-one on same draft must keep only the chosen dim; got={adopted2!r}"
    )
    assert adopted2[0]["dimension"] == pick
    model = _model_dims(ws)
    assert pick in model
    assert other not in model, (
        f"unselected prior dim must not be added back; still have {other!r} in model={model!r}"
    )


def test_reread_select_one_keeps_only_chosen(tmp_path):
    """After re-read names missing detail: answering one prior dim name keeps only that one."""
    ws, _d1, dims1, orders, adopted1 = _prep_adopted(tmp_path, seed=512)
    pick = next(x["dimension"] for x in adopted1 if x["kind"] == "detail_rows")
    other = (dims1 - {pick}).pop()
    d2 = _reread_without_detail(tmp_path, ws, orders)
    intake.confirm(ws, _answers_adopt(d2, order_id="ord_k", derived_dimensions=pick))
    adopted2 = _adopted_detail(ws)
    assert len(adopted2) == 1, (
        f"select-one after re-read must keep only the chosen dim; got={adopted2!r}"
    )
    assert adopted2[0]["dimension"] == pick
    model = _model_dims(ws)
    assert pick in model
    assert other not in model, (
        f"unselected prior dim must not be added back after re-read; still have {other!r}"
    )


@pytest.mark.parametrize(
    "refusal",
    [
        "不用",
        ["不用"],
        "Do not use",
        ["Do not use"],
        "none",
        ["none"],
    ],
    ids=[
        "literal_bu_yong",
        "list_bu_yong",
        "do_not_use",
        "list_do_not_use",
        "none",
        "list_none",
    ],
)
def test_same_draft_literal_unused_drops_prior_adopted(tmp_path, refusal):
    """Same draft re-confirm: literal / list 「不用」 / Do not use / none drop both."""
    ws, d1, dims1, _orders, _adopted1 = _prep_adopted(tmp_path, seed=513)
    intake.confirm(ws, _answers_adopt(d1, order_id="ord_k", derived_dimensions=refusal))
    assert _adopted_detail(ws) == [], _adopted_detail(ws)
    assert not (dims1 & _model_dims(ws)), (
        f"refusal {refusal!r} must not keep prior detail band dims; still have {dims1 & _model_dims(ws)!r}"
    )


@pytest.mark.parametrize(
    "refusal",
    [
        "不用",
        ["不用"],
        "Do not use",
        ["Do not use"],
        "none",
        ["none"],
    ],
    ids=[
        "literal_bu_yong",
        "list_bu_yong",
        "do_not_use",
        "list_do_not_use",
        "none",
        "list_none",
    ],
)
def test_reread_literal_unused_drops_prior_adopted(tmp_path, refusal):
    """After re-read: literal / list 「不用」 / Do not use / none drop both."""
    ws, _d1, dims1, orders, _adopted1 = _prep_adopted(tmp_path, seed=514)
    d2 = _reread_without_detail(tmp_path, ws, orders)
    intake.confirm(ws, _answers_adopt(d2, order_id="ord_k", derived_dimensions=refusal))
    assert _adopted_detail(ws) == [], _adopted_detail(ws)
    assert not (dims1 & _model_dims(ws)), (
        f"refusal {refusal!r} after re-read must not keep prior dims; still have {dims1 & _model_dims(ws)!r}"
    )


def test_reread_unanswered_still_keeps_both(tmp_path):
    """After re-read: missing derived_dimensions key still keeps both (do not regress)."""
    ws, _d1, dims1, orders, _adopted1 = _prep_adopted(tmp_path, seed=515)
    d2 = _reread_without_detail(tmp_path, ws, orders)
    ans2 = _answers_adopt(d2, order_id="ord_k")
    assert "derived_dimensions" not in ans2
    intake.confirm(ws, ans2)
    adopted2 = _adopted_detail(ws)
    assert len(adopted2) == 2, adopted2
    assert {x["dimension"] for x in adopted2} == dims1
    assert dims1 <= _model_dims(ws)


def test_reread_none_value_and_empty_string_still_keep_both(tmp_path):
    """After re-read: None or "" are unanswered, not 「不用」 — keep both."""
    ws, _d1, dims1, orders, _adopted1 = _prep_adopted(tmp_path, seed=516)
    d2 = _reread_without_detail(tmp_path, ws, orders)
    intake.confirm(ws, _answers_adopt(d2, order_id="ord_k", derived_dimensions=None))
    assert len(_adopted_detail(ws)) == 2
    assert dims1 <= _model_dims(ws)
    # Re-adopt path already kept; empty string on a fresh confirm after another re-read setup.
    ws2, _d1b, dims1b, orders_b, _a = _prep_adopted(tmp_path / "empty", seed=517)
    d2b = _reread_without_detail(tmp_path / "empty", ws2, orders_b)
    intake.confirm(ws2, _answers_adopt(d2b, order_id="ord_k", derived_dimensions=""))
    assert len(_adopted_detail(ws2)) == 2
    assert dims1b <= _model_dims(ws2)


def test_reread_explicit_adopt_still_keeps_both(tmp_path):
    """After re-read: explicit adopt keeps both."""
    ws, _d1, dims1, orders, _adopted1 = _prep_adopted(tmp_path, seed=518)
    d2 = _reread_without_detail(tmp_path, ws, orders)
    intake.confirm(ws, _answers_adopt(d2, order_id="ord_k", derived_dimensions="adopt"))
    adopted2 = _adopted_detail(ws)
    assert len(adopted2) == 2, adopted2
    assert {x["dimension"] for x in adopted2} == dims1
    assert dims1 <= _model_dims(ws)
