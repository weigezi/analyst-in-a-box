"""Same workspace: after re-read says the detail table is missing, confirm without an explicit 「不用」
must keep already-adopted detail-derived dimensions when that detail table is still in the workspace.

Path under test: intake.init → confirm (adopt) → intake.init (re-read without detail) → confirm again
with derived_dimensions unanswered. Not internal helpers; not a different workspace.

Chef: the drop happens at the second confirm, not at re-read. Re-read already says the missing piece is
the detail table, and the two adopted dims are still there then. Unanswered / missing / None / "" must
not be treated as 「不用」. Only an explicit 「不用」 drops them.

Every table is invented here (seeds 401–402); nothing is read from outside tmp_path. No exam table or
column name is hard-coded.
"""

import json
import re

import numpy as np
import pandas as pd
import yaml

from aib import intake


def _bookings_one_customer_many_orders(seed=401, start="2025-03-01", end="2026-02-26", per_day=12):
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
    """Bulk-accept suggestions; confirm order id; leave derived_dimensions unanswered unless given in extra."""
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


def _prep_adopted_then_reread_without_detail(tmp_path, seed):
    """First read + confirm (adopt two detail dims) → re-read self-built main without detail table."""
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

    # Self-built one-row-per-order main in another input folder; detail not in this run's inputs.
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
    # Drop happens at the later confirm, not at re-read: the two adopted dims are still there after re-read.
    assert len(_adopted_detail(ws)) == 2
    assert _from_detail(ws)
    assert dims1 <= _model_dims(ws)
    return ws, d2, dims1, orders


def test_reread_confirm_unanswered_keeps_prior_adopted_detail_dims(tmp_path):
    """After re-read named the missing detail table, confirm without answering derived_dimensions keeps both."""
    ws, d2, dims1, _orders = _prep_adopted_then_reread_without_detail(tmp_path, seed=401)
    ans2 = _answers_adopt(d2, order_id="ord_k")
    assert "derived_dimensions" not in ans2
    # Prior detail table still on disk in the same workspace's earlier input folder.
    assert (tmp_path / "in1" / "people.csv").is_file()
    intake.confirm(ws, ans2)

    adopted2 = _adopted_detail(ws)
    assert len(adopted2) == 2, (
        f"unanswered confirm after re-read dropped prior adopted detail dims; got={adopted2!r}"
    )
    kinds2 = {x["kind"] for x in adopted2}
    assert kinds2 == {"detail_rows", "detail_ratio"}, kinds2
    dims2 = {x["dimension"] for x in adopted2}
    assert dims2 == dims1, (dims1, dims2)
    assert dims2 <= _model_dims(ws), (
        f"model lost the two band dimensions; model={_model_dims(ws)!r} expected={dims2!r}"
    )
    assert _from_detail(ws), "project.yaml lost from_detail specs that read the prior detail table"
    assert any(s.get("source") == "people" for s in _from_detail(ws))


def test_reread_confirm_explicit_none_still_drops_prior_adopted_detail_dims(tmp_path):
    """Explicit 「不用」 after the same re-read still drops; only explicit refusal is respected."""
    ws, d2, dims1, _orders = _prep_adopted_then_reread_without_detail(tmp_path, seed=402)
    assert (tmp_path / "in1" / "people.csv").is_file()
    intake.confirm(ws, _answers_adopt(d2, order_id="ord_k", derived_dimensions="none"))
    assert _adopted_detail(ws) == [], _adopted_detail(ws)
    assert not (dims1 & _model_dims(ws)), (
        f"explicit none must not keep prior detail band dims in the model; still have {dims1 & _model_dims(ws)!r}"
    )
    assert _from_detail(ws) == []
