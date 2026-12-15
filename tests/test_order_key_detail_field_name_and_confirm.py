"""Shape B (one row per order on the main table, detail table elsewhere): field-name clues, and the confirmed order id
in the actual from_detail calculation.

Field names are clues used with shape. General words for order and customer count in English and Chinese; no exam
table or column name is hard-coded. An unconfirmed order key stays a proposal: key-based derived dimensions are not
adopted. When the person has answered which column is one order's id, detail-table derived dimensions use that column
in the specs that compute the bands, not only in the label on the record.

Every table is invented here (seeds 71 and 72); nothing is read from outside tmp_path.
"""

import json

import numpy as np
import pandas as pd
import yaml

from aib import intake


def _bookings_two_unique_ids(seed=71, start="2025-03-01", end="2026-02-26", per_day=12, fine="ticket_a", coarse="ticket_b"):
    """Main: one row per order, two unique id columns with the same values. Detail: people of each order, joined by the
    first id name only. Shape qualifies both main ids equally; names stay neutral so a later rename can set the clue."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    keys = np.array([f"o{i:05d}" for i in range(n)])
    people = rng.choice([1, 2, 3, 4], n, p=[0.3, 0.3, 0.25, 0.15])
    orders = pd.DataFrame({
        fine: keys,
        coarse: keys.copy(),
        "dt": pd.to_datetime(od).strftime("%Y-%m-%d"),
        "grp_c": rng.choice(["u", "v", "w"], n),
        "rev_a": (rng.lognormal(np.log(300.0), 0.6, n) + 10 * people).round(2),
    })
    rep = np.repeat(np.arange(n), people)
    lines = pd.DataFrame({
        "pax_k": [f"p{j}" for j in range(len(rep))],
        fine: keys[rep],
        "dt": orders["dt"].to_numpy()[rep],
    })
    return orders, lines


def _init(tmp_path, frames: dict):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    paths = []
    for name, f in frames.items():
        f.to_csv(folder / f"{name}.csv", index=False)
        paths.append(folder / f"{name}.csv")
    return intake.init(paths, tmp_path / "ws", lang="en")


def _props(d):
    q = next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)
    assert q is not None, [x["id"] for x in d["questions"]]
    return q, {p.get("kind"): p for p in (q.get("proposals") or [q["proposal"]])}


def _answers(d, order_id, skip=("derived_dimensions",), **extra):
    """Bulk-accept every suggested answer; set the order id the person confirmed. derived_dimensions left unanswered
    unless given in extra (unanswered keeps the suggestion: adopt)."""
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] not in skip:
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(date_column="dt", order_id=order_id, template="orders", measure_columns=["rev_a"],
               measure_roles={"rev_a": "amount"}, dimensions=["grp_c"], single_point_share=0.5, _via=via, **extra)
    return ans


def _records(tmp_path):
    return json.loads((tmp_path / "ws" / "intake.json").read_text(encoding="utf-8"))["confirmed"].get(
        "derived_dimensions") or []


def _from_detail_specs(tmp_path):
    proj = yaml.safe_load((tmp_path / "ws" / "project.yaml").read_text(encoding="utf-8"))
    return [s for src in proj["sources"].values() for s in (src.get("derive_columns") or [])
            if s.get("op") == "from_detail"]


def test_among_shape_qualified_detail_keys_an_order_field_name_beats_a_customer_field_name(tmp_path):
    """Both unique main ids join the detail the same way; a general order name on one is the clue that wins, even when
    the customer-named column comes first (column order alone would pick it)."""
    orders, lines = _bookings_two_unique_ids(fine="customer_id", coarse="order_no")
    # put the customer-named column first so shape-plus-order alone would keep it without a name clue
    orders = orders[["customer_id", "order_no", "dt", "grp_c", "rev_a"]]
    _, ps = _props(_init(tmp_path, {"orders": orders, "lines": lines}))
    assert {p["key"] for p in ps.values()} == {"order_no"}, {k: p.get("key") for k, p in ps.items()}


def test_among_shape_qualified_detail_keys_chinese_order_and_customer_field_names_count(tmp_path):
    orders, lines = _bookings_two_unique_ids(fine="客户编号", coarse="订单编号")
    orders = orders[["客户编号", "订单编号", "dt", "grp_c", "rev_a"]]
    _, ps = _props(_init(tmp_path, {"orders": orders, "lines": lines}))
    assert {p["key"] for p in ps.values()} == {"订单编号"}, {k: p.get("key") for k, p in ps.items()}


def test_proposals_mark_the_detail_order_key_as_proposed_until_confirmed(tmp_path):
    orders, lines = _bookings_two_unique_ids()
    q, ps = _props(_init(tmp_path, {"orders": orders, "lines": lines}))
    assert q is not None and q["suggested"] == "adopt"
    for p in ps.values():
        assert p.get("key_status") == "proposed", p
        assert p["kind"] in ("detail_rows", "detail_ratio")


def test_unconfirmed_order_key_is_not_adopted_for_key_based_derived_dimensions(tmp_path):
    """order_id answered as none: the draft order key stays a proposal; key-based bands are not adopted."""
    orders, lines = _bookings_two_unique_ids()
    d = _init(tmp_path, {"orders": orders, "lines": lines})
    q, ps = _props(d)
    assert all(p.get("key") for p in ps.values())
    intake.confirm(tmp_path / "ws", _answers(d, order_id="none"))
    rec = _records(tmp_path)
    assert rec and all(not x.get("adopted") for x in rec), rec
    assert all(x.get("key_status") == "proposed" for x in rec)
    assert _from_detail_specs(tmp_path) == []


def test_detail_derived_dimensions_use_the_confirmed_order_id_in_the_actual_calculation(tmp_path):
    """Shape may propose one unique id; the person's order_id answer must be the column from_detail reads, not only the
    key written on the record."""
    orders, lines = _bookings_two_unique_ids(fine="ticket_a", coarse="ticket_b")
    d = _init(tmp_path, {"orders": orders, "lines": lines})
    q, ps = _props(d)
    proposed = {p["key"] for p in ps.values()}
    assert proposed == {"ticket_a"}, proposed
    assert q["suggested"] == "adopt"
    intake.confirm(tmp_path / "ws", _answers(d, order_id="ticket_b"))
    rec = _records(tmp_path)
    assert rec and all(x["adopted"] for x in rec)
    assert {x["key"] for x in rec} == {"ticket_b"}, [(x["kind"], x.get("key")) for x in rec]
    assert all(x.get("key_status") == "confirmed" for x in rec)
    specs = _from_detail_specs(tmp_path)
    assert specs, "expected from_detail specs after adopt"
    assert {tuple(s["columns"]) for s in specs} == {("ticket_b",)}, specs
    assert all(s.get("detail_key") == "ticket_a" for s in specs)


def test_after_order_id_confirmed_unanswered_derived_dimensions_still_default_to_adopt(tmp_path):
    """Order id confirmed and derived_dimensions left unanswered: still the suggestion (adopt), as before."""
    orders, lines = _bookings_two_unique_ids()
    d = _init(tmp_path, {"orders": orders, "lines": lines})
    assert _props(d)[0]["suggested"] == "adopt"
    intake.confirm(tmp_path / "ws", _answers(d, order_id="ticket_a"))
    rec = _records(tmp_path)
    assert rec and all(x["adopted"] for x in rec)
    assert all(x.get("via") == "suggested_default" for x in rec)
    assert all(x.get("key_status") == "confirmed" for x in rec)


def test_answering_none_for_derived_dimensions_is_still_respected(tmp_path):
    orders, lines = _bookings_two_unique_ids()
    d = _init(tmp_path, {"orders": orders, "lines": lines})
    intake.confirm(tmp_path / "ws", _answers(d, order_id="ticket_a", skip=(), derived_dimensions="none"))
    rec = _records(tmp_path)
    assert rec and all(not x.get("adopted") for x in rec)
    assert _from_detail_specs(tmp_path) == []
