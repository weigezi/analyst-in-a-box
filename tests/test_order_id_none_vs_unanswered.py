"""Confirm step: order_id answered as none vs order_id unanswered must stay apart.

Path under test: intake.init → confirm (adopt two) → optionally re-read → confirm again
with a different order_id answer. Not internal helpers.

Cases (Chef):
1. Same draft, no re-read: select one + order_id none or unanswered → do not adopt;
   that band must not appear in the model (661bd264). Prior confirmation on this draft
   is not carried over to adopt when this confirm omits or clears order_id.
2. Same workspace re-read: order_id none + derived unanswered → do not keep prior
   adopted detail dims; do not mark them confirmed.
3. Same workspace re-read: order_id unanswered (missing / None / "") and prior
   recorded order_id is still the previously confirmed column → follow derived_dimensions:
   unanswered / None / "" / adopt keep both; select one keeps only that one; explicit
   「不用」 drops. Kept key stays the prior confirmed column.
4. Before this confirm, workspace order_id is already none or never confirmed:
   unanswered order_id → do not keep, do not adopt.
5. This confirm answers a different column than prior dims' key → do not keep those
   dims marked confirmed under the old key.

Every table is invented here; nothing is read from outside tmp_path. No exam table or
column name is hard-coded.
"""

import json
import re

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake


def _bookings_one_customer_many_orders(seed=801, start="2025-03-01", end="2026-02-26", per_day=12):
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


def _omit_order_id(ans):
    """This confirm does not answer order_id (missing key)."""
    out = dict(ans)
    out.pop("order_id", None)
    return out


def _adopted_detail(ws_path):
    rec = json.loads((ws_path / "intake.json").read_text(encoding="utf-8"))["confirmed"].get(
        "derived_dimensions") or []
    return [x for x in rec if x.get("adopted") and x.get("kind") in ("detail_rows", "detail_ratio")]


def _intake_order_id(ws_path):
    data = json.loads((ws_path / "intake.json").read_text(encoding="utf-8"))
    return (data.get("answers") or {}).get("order_id")


def _from_detail(ws_path):
    proj = yaml.safe_load((ws_path / "project.yaml").read_text(encoding="utf-8"))
    return [s for src in proj["sources"].values() for s in (src.get("derive_columns") or [])
            if s.get("op") == "from_detail"]


def _model_dims(ws_path):
    model = yaml.safe_load((ws_path / "model.yaml").read_text(encoding="utf-8"))
    return set((model.get("dimensions") or {}).keys())


def _prep_adopted(tmp_path, seed):
    """First read + confirm adopting two detail-derived dimensions."""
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
    assert _intake_order_id(ws) == "ord_k"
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
    assert _intake_order_id(ws) == "ord_k"
    return d2


@pytest.mark.parametrize(
    "order_id_mode",
    ["none", "omit", "None", "empty"],
    ids=["order_id_none", "order_id_omit", "order_id_None", "order_id_empty"],
)
def test_same_draft_select_one_without_order_id_does_not_adopt(tmp_path, order_id_mode):
    """No re-read: select one + order_id none/unanswered → not adopted; band not in model."""
    ws, d1, dims1, _orders, adopted1 = _prep_adopted(tmp_path, seed=801)
    pick = next(x["dimension"] for x in adopted1 if x["kind"] == "detail_rows")
    ans = _answers_adopt(d1, order_id="ord_k", derived_dimensions=pick)
    if order_id_mode == "none":
        ans["order_id"] = "none"
    elif order_id_mode == "omit":
        ans = _omit_order_id(ans)
    elif order_id_mode == "None":
        ans["order_id"] = None
    else:
        ans["order_id"] = ""
    intake.confirm(ws, ans)
    assert _adopted_detail(ws) == [], (
        f"same draft + order_id {order_id_mode!r} + select one must not adopt; "
        f"got={_adopted_detail(ws)!r}"
    )
    assert pick not in _model_dims(ws), (
        f"selected band must not stay in the model when order_id is {order_id_mode!r}; "
        f"model={_model_dims(ws)!r}"
    )
    assert not (dims1 & _model_dims(ws)), dims1 & _model_dims(ws)


def test_reread_order_id_none_does_not_keep_prior_adopted(tmp_path):
    """After re-read: order_id=none + derived unanswered → do not keep; not confirmed."""
    ws, _d1, dims1, orders, _adopted1 = _prep_adopted(tmp_path, seed=802)
    d2 = _reread_without_detail(tmp_path, ws, orders)
    ans2 = _answers_adopt(d2, order_id="none")
    assert "derived_dimensions" not in ans2
    intake.confirm(ws, ans2)
    assert _adopted_detail(ws) == [], _adopted_detail(ws)
    assert not (dims1 & _model_dims(ws)), dims1 & _model_dims(ws)
    assert not any(x.get("key_status") == "confirmed" for x in (
        json.loads((ws / "intake.json").read_text(encoding="utf-8"))["confirmed"].get(
            "derived_dimensions") or []
    ))


@pytest.mark.parametrize(
    "order_id_mode,dd_mode",
    [
        ("omit", "omit"),
        ("None", "omit"),
        ("empty", "omit"),
        ("omit", "None"),
        ("omit", "empty"),
        ("omit", "adopt"),
    ],
    ids=[
        "oid_omit_dd_omit",
        "oid_None_dd_omit",
        "oid_empty_dd_omit",
        "oid_omit_dd_None",
        "oid_omit_dd_empty",
        "oid_omit_dd_adopt",
    ],
)
def test_reread_order_id_unanswered_keeps_both_when_prior_still_confirmed(tmp_path, order_id_mode, dd_mode):
    """After re-read: unanswered order_id + prior still ord_k → keep both (unanswered/None/\"\"/adopt)."""
    ws, _d1, dims1, orders, _adopted1 = _prep_adopted(tmp_path, seed=803)
    d2 = _reread_without_detail(tmp_path, ws, orders)
    assert _intake_order_id(ws) == "ord_k"
    ans2 = _answers_adopt(d2, order_id="ord_k")
    if order_id_mode == "omit":
        ans2 = _omit_order_id(ans2)
    elif order_id_mode == "None":
        ans2["order_id"] = None
    else:
        ans2["order_id"] = ""
    if dd_mode == "omit":
        assert "derived_dimensions" not in ans2
    elif dd_mode == "None":
        ans2["derived_dimensions"] = None
    elif dd_mode == "empty":
        ans2["derived_dimensions"] = ""
    else:
        ans2["derived_dimensions"] = "adopt"
    intake.confirm(ws, ans2)
    adopted2 = _adopted_detail(ws)
    assert len(adopted2) == 2, adopted2
    assert {x["dimension"] for x in adopted2} == dims1
    assert dims1 <= _model_dims(ws)
    assert all(x.get("key") == "ord_k" for x in adopted2), adopted2


def test_reread_order_id_unanswered_select_one_keeps_only_chosen(tmp_path):
    """After re-read: unanswered order_id + select one → only that one; key stays prior column."""
    ws, _d1, dims1, orders, adopted1 = _prep_adopted(tmp_path, seed=804)
    pick = next(x["dimension"] for x in adopted1 if x["kind"] == "detail_rows")
    other = (dims1 - {pick}).pop()
    d2 = _reread_without_detail(tmp_path, ws, orders)
    ans2 = _omit_order_id(_answers_adopt(d2, order_id="ord_k", derived_dimensions=pick))
    intake.confirm(ws, ans2)
    adopted2 = _adopted_detail(ws)
    assert len(adopted2) == 1, adopted2
    assert adopted2[0]["dimension"] == pick
    assert adopted2[0].get("key") == "ord_k"
    model = _model_dims(ws)
    assert pick in model
    assert other not in model


@pytest.mark.parametrize(
    "refusal",
    ["不用", ["不用"], "Do not use", ["Do not use"], "none", ["none"]],
    ids=["bu_yong", "list_bu_yong", "do_not_use", "list_do_not_use", "none", "list_none"],
)
def test_reread_order_id_unanswered_explicit_unused_still_drops(tmp_path, refusal):
    """After re-read: unanswered order_id + explicit 「不用」 / none still drops."""
    ws, _d1, dims1, orders, _adopted1 = _prep_adopted(tmp_path, seed=805)
    d2 = _reread_without_detail(tmp_path, ws, orders)
    ans2 = _omit_order_id(_answers_adopt(d2, order_id="ord_k", derived_dimensions=refusal))
    intake.confirm(ws, ans2)
    assert _adopted_detail(ws) == [], _adopted_detail(ws)
    assert not (dims1 & _model_dims(ws)), dims1 & _model_dims(ws)


def test_reread_prior_order_id_already_none_unanswered_does_not_keep(tmp_path):
    """If workspace order_id is already none before this confirm, unanswered does not keep."""
    ws, d1, dims1, orders, adopted1 = _prep_adopted(tmp_path, seed=806)
    pick = next(x["dimension"] for x in adopted1 if x["kind"] == "detail_rows")
    # Same draft: clear order id explicitly (also drops adoption under the new rule).
    intake.confirm(ws, _answers_adopt(d1, order_id="none", derived_dimensions=pick))
    assert _intake_order_id(ws) == "none"
    assert _adopted_detail(ws) == []
    # Re-seed adopted dims with order_id confirmed again, then set answers.order_id to none
    # without going through keep — write none into intake after a fresh adopt.
    ws2, _d1b, dims1b, orders_b, _a = _prep_adopted(tmp_path / "prior_none", seed=807)
    d2 = _reread_without_detail(tmp_path / "prior_none", ws2, orders_b)
    # Force recorded order_id to none while leaving adopted records/files in place.
    intake_path = ws2 / "intake.json"
    data = json.loads(intake_path.read_text(encoding="utf-8"))
    data["answers"] = {**(data.get("answers") or {}), "order_id": "none"}
    intake_path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    assert _intake_order_id(ws2) == "none"
    assert len(_adopted_detail(ws2)) == 2
    ans2 = _omit_order_id(_answers_adopt(d2, order_id="ord_k"))
    assert "derived_dimensions" not in ans2
    intake.confirm(ws2, ans2)
    assert _adopted_detail(ws2) == [], _adopted_detail(ws2)
    assert not (dims1b & _model_dims(ws2)), dims1b & _model_dims(ws2)


def test_reread_never_confirmed_order_id_unanswered_does_not_keep(tmp_path):
    """Never confirmed order_id on workspace: after re-read, unanswered does not keep."""
    orders, lines = _bookings_one_customer_many_orders(seed=808)
    ws = tmp_path / "ws"
    d1 = intake.init([_write_tables(tmp_path / "in1", {"bookings": orders, "people": lines})], ws, lang="en")
    # First confirm with order_id so dims exist, then wipe answers.order_id to simulate
    # "never confirmed" while leaving adopted files — clearer path: confirm with none from start
    # cannot adopt; so build adopted then clear answers.order_id entirely.
    ans1 = _answers_adopt(d1, order_id="ord_k")
    intake.confirm(ws, ans1)
    dims1 = {x["dimension"] for x in _adopted_detail(ws)}
    assert len(dims1) == 2
    d2 = _reread_without_detail(tmp_path, ws, orders)
    data = json.loads((ws / "intake.json").read_text(encoding="utf-8"))
    answers = dict(data.get("answers") or {})
    answers.pop("order_id", None)
    data["answers"] = answers
    (ws / "intake.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    assert "order_id" not in (json.loads((ws / "intake.json").read_text(encoding="utf-8")).get("answers") or {})
    ans2 = _omit_order_id(_answers_adopt(d2, order_id="ord_k"))
    intake.confirm(ws, ans2)
    assert _adopted_detail(ws) == [], _adopted_detail(ws)
    assert not (dims1 & _model_dims(ws)), dims1 & _model_dims(ws)


def test_reread_order_id_different_column_does_not_keep_old_key_confirmed(tmp_path):
    """After re-read: order_id answered as another column → do not keep old-key dims as confirmed."""
    ws, _d1, dims1, orders, adopted1 = _prep_adopted(tmp_path, seed=809)
    pick = next(x["dimension"] for x in adopted1 if x["kind"] == "detail_rows")
    d2 = _reread_without_detail(tmp_path, ws, orders)
    intake.confirm(ws, _answers_adopt(d2, order_id="cust_c", derived_dimensions=pick))
    kept = _adopted_detail(ws)
    assert not any(x.get("key") == "ord_k" and x.get("key_status") == "confirmed" for x in kept), kept
    # Old-key band must not remain confirmed under ord_k in the model either.
    assert pick not in _model_dims(ws) or all(
        x.get("key") != "ord_k" for x in kept if x.get("dimension") == pick
    ), (kept, _model_dims(ws))
