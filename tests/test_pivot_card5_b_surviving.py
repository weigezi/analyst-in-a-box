"""Rewritten Class-B tests for Card 5: surviving calculation and evidence behaviour.

Every test here corresponds 1-to-1 to one of the 29 Class-B deleted legacy tests.
Each test supplies explicit caller answers (no script judging/auto-pick) and asserts
only objective calculation results or raw evidence numbers.
"""

from __future__ import annotations

import datetime as dt
import numpy as np
import pandas as pd
import pytest
import yaml

from aib import draft, intake
from aib.ops import additive
from aib.validate import all_problems
from aib.workspace import Workspace, window


def _write_csv(path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)


def _init_tables(tmp_path, tables: dict[str, pd.DataFrame], lang: str = "en"):
    tdir = tmp_path / "tables"
    tdir.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        _write_csv(tdir / f"{name}.csv", df)
    ws = tmp_path / "ws"
    return intake.init([tdir], ws, lang=lang), ws


def _parent_child_frames():
    orders = pd.DataFrame({
        "order_id": ["O1", "O2", "O3", "O4"],
        "day": ["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04"],
        "total_amt": [30.0, 50.0, 20.0, 40.0],
        "region": ["N", "S", "N", "S"],
    })
    items = pd.DataFrame({
        "line_id": ["L1", "L2", "L3", "L4", "L5", "L6"],
        "order_id": ["O1", "O1", "O2", "O2", "O3", "O4"],
        "day": ["2025-01-01", "2025-01-01", "2025-01-02", "2025-01-02", "2025-01-03", "2025-01-04"],
        "price": [10.0, 20.0, 25.0, 25.0, 20.0, 40.0],
        "sku": ["A", "B", "A", "C", "B", "A"],
    })
    return orders, items


# B-01 (test_grain::test_a_child_that_adds_up_to_its_parent_makes_the_parent_the_suggested_main_table)
def test_b01_grain_evidence_when_child_sums_match_parent(tmp_path):
    orders, items = _parent_child_frames()
    d, _ = _init_tables(tmp_path, {"orders": orders, "items": items})
    g = next(x for x in d["grain"] if x["child"] == "items" and x["parent"] == "orders")
    assert g["child_rows"] == len(items)
    assert g["parent_rows"] == len(orders)
    s = next(x for x in g["sums"] if x["child_column"] == "price" and x["parent_column"] == "total_amt")
    assert s["parent_rows_matching"] == pytest.approx(1.0)
    assert s["child_total"] == pytest.approx(float(items["price"].sum()))
    assert s["parent_total"] == pytest.approx(float(orders["total_amt"].sum()))


# B-02 (test_grain::test_a_child_whose_rows_do_not_add_up_leaves_the_biggest_table_as_main)
def test_b02_grain_evidence_when_child_sums_partially_mismatch_parent(tmp_path):
    orders, items = _parent_child_frames()
    items.loc[items["order_id"].isin(["O2", "O3", "O4"]), "price"] += 99.0  # only order 1 matches (1/4 = 0.25)
    d, _ = _init_tables(tmp_path, {"orders": orders, "items": items})
    g = next(x for x in d["grain"] if x["child"] == "items" and x["parent"] == "orders")
    s = next(x for x in g["sums"] if x["child_column"] == "price" and x["parent_column"] == "total_amt")
    assert s["parent_rows_matching"] == pytest.approx(0.25)
    assert s["child_total"] == pytest.approx(float(items["price"].sum()))


# B-03 (test_grain::test_a_single_file_is_confirmed_with_the_cancelled_rows_left_out)
def test_b03_single_file_confirm_excludes_reversed_rows(tmp_path):
    df = pd.DataFrame({
        "day": pd.date_range("2025-01-01", periods=20).strftime("%Y-%m-%d"),
        "order_id": list(range(20)),
        "amount": [10.0 * (i + 1) for i in range(20)],
        "state": ["paid"] * 15 + ["cancelled"] * 5,
    })
    csv_path = tmp_path / "sales.csv"
    _write_csv(csv_path, df)
    ws = tmp_path / "ws"
    intake.init([csv_path], ws, lang="en")
    intake.confirm(ws, {
        "main_table": "sales", "date_column": "day", "measure_columns": ["amount"],
        "role:amount": "amount", "order_id": "order_id", "dimensions": ["state"],
        "reversal_column": "state", "reversal_values:state": ["cancelled"],
    })
    W = Workspace(ws)
    w = (dt.date(2025, 1, 1), dt.date(2025, 1, 31))
    kept = df[df["state"] == "paid"]
    assert W.total("amount", w) == pytest.approx(float(kept["amount"].sum()))


# B-04 (test_grain::test_another_main_table_is_derived_by_confirm_without_running_init_again)
def test_b04_confirm_switches_main_table_without_reinit(tmp_path):
    orders, items = _parent_child_frames()
    _, ws = _init_tables(tmp_path, {"orders": orders, "items": items})
    intake.confirm(ws, {
        "main_table": "items", "date_column": "day", "measure_columns": ["price"],
        "role:price": "amount", "dimensions": ["sku"], "kind:orders": "ignore",
    })
    W = Workspace(ws)
    w = (dt.date(2025, 1, 1), dt.date(2025, 1, 31))
    assert W.total("price", w) == pytest.approx(float(items["price"].sum()))


# B-05 (test_grain::test_the_command_line_shows_the_dropped_dimension_next_to_the_workspace_problems)
def test_b05_confirm_reports_dropped_unreachable_dimension_in_problems(tmp_path):
    orders = pd.DataFrame({
        "order_id": [1, 2, 3, 4],
        "day": ["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04"],
        "amount": [10.0, 20.0, 30.0, 40.0],
        "region": ["N", "S", "N", "S"],
    })
    extra = pd.DataFrame({"tag_id": [100, 200], "segment": ["A", "B"]})
    _, ws = _init_tables(tmp_path, {"orders": orders, "extra": extra})
    out = intake.confirm(ws, {
        "main_table": "orders", "date_column": "day", "measure_columns": ["amount"],
        "role:amount": "amount", "dimensions": ["region", "ghost_dim"], "kind:extra": "ignore",
    })
    assert any("ghost_dim" in str(p) for p in (out.get("problems") or []))


# B-06 (test_intake::test_low_coverage_is_never_linked_by_default)
def test_b06_low_coverage_link_reports_exact_coverage_number(tmp_path):
    left = pd.DataFrame({"k": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], "v": range(10)})
    right = pd.DataFrame({"k": [1, 2], "label": ["a", "b"]})
    d, _ = _init_tables(tmp_path, {"left": left, "right": right})
    lk = next(x for x in d["links"] if x["left_table"] == "left" and x["right_table"] == "right" and x["left_column"] == "k")
    assert lk["coverage"] == pytest.approx(0.2)
    assert lk["matched_rows"] == 2 and lk["rows"] == 10


# B-07 (test_intake_shapes::test_a_whole_number_session_id_links_to_a_dated_sessions_table)
def test_b07_integer_session_id_link_coverage_is_one(tmp_path):
    sessions = pd.DataFrame({
        "session_id": [101, 102, 103, 104],
        "started_at": ["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04"],
        "channel": ["web", "app", "web", "app"],
    })
    orders = pd.DataFrame({
        "order_id": [1, 2, 3],
        "session_id": [101, 102, 104],
        "placed_at": ["2025-01-01", "2025-01-02", "2025-01-04"],
        "amount": [50.0, 60.0, 70.0],
    })
    d, _ = _init_tables(tmp_path, {"orders": orders, "sessions": sessions})
    lk = next(x for x in d["links"] if x["left_table"] == "orders" and x["right_table"] == "sessions" and x["left_column"] == "session_id")
    assert lk["coverage"] == pytest.approx(1.0)


# B-08 (test_questions::test_the_full_path_reaches_the_same_numbers_as_asking_every_column)
def test_b08_full_path_with_reversal_matches_hand_total(tmp_path):
    df = pd.DataFrame({
        "day": pd.date_range("2025-02-01", periods=12).strftime("%Y-%m-%d"),
        "order_id": list(range(12)),
        "amount": [100.0] * 12,
        "status": ["ok"] * 9 + ["refund"] * 3,
        "region": ["E", "W"] * 6,
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {
        "main_table": "sales", "date_column": "day", "measure_columns": ["amount"],
        "role:amount": "amount", "order_id": "order_id", "dimensions": ["region"],
        "reversal_column": "status", "reversal_values:status": ["refund"],
    })
    W = Workspace(ws)
    w = (dt.date(2025, 2, 1), dt.date(2025, 2, 28))
    assert W.total("amount", w) == pytest.approx(900.0)


# B-09 (test_questions::test_the_role_follow_up_is_asked_for_the_selected_columns_only)
def test_b09_selected_measure_columns_with_roles_compute_exact_total(tmp_path):
    df = pd.DataFrame({
        "day": ["2025-03-01", "2025-03-02", "2025-03-03"],
        "revenue": [12.5, 27.5, 60.0],
        "other_num": [1.0, 2.0, 3.0],
        "channel": ["a", "b", "a"],
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    out = intake.confirm(ws, {
        "main_table": "sales", "date_column": "day",
        "measure_columns": ["revenue"], "role:revenue": "amount", "dimensions": ["channel"],
    })
    assert out["metrics"] == ["revenue"]
    W = Workspace(ws)
    w = (dt.date(2025, 3, 1), dt.date(2025, 3, 31))
    assert W.total("revenue", w) == pytest.approx(float(df["revenue"].sum()))


# B-10 (test_visits::test_a_table_without_numbers_is_counted_by_its_rows)
def test_b10_table_without_numbers_counted_by_rows(tmp_path):
    hits = pd.DataFrame({
        "day": ["2025-01-01", "2025-01-01", "2025-01-02", "2025-01-02", "2025-01-02"],
        "channel": ["web", "app", "web", "web", "app"],
    })
    _, ws = _init_tables(tmp_path, {"page_hits": hits})
    intake.confirm(ws, {
        "main_table": "page_hits", "date_column": "day",
        "dimensions": ["channel"], "exact_copies": "every_row",
    })
    W = Workspace(ws)
    w = (dt.date(2025, 1, 1), dt.date(2025, 1, 2))
    assert W.total("id_count", w) == pytest.approx(5.0)


# B-11 (test_derived::test_room_revenue_is_the_rate_times_the_nights_and_the_average_rate_is_weighted)
def test_b11_sum_columns_and_unit_price_compute_exact_totals_and_weighted_rate(tmp_path):
    df = pd.DataFrame({
        "day": ["2025-04-01", "2025-04-02", "2025-04-03"],
        "wknd_nights": [1, 2, 0],
        "week_nights": [2, 1, 4],
        "rate": [100.0, 200.0, 150.0],
        "region": ["N", "S", "N"],
    })
    _, ws = _init_tables(tmp_path, {"stays": df})
    intake.confirm(ws, {
        "main_table": "stays", "date_column": "day", "dimensions": ["region"],
        "sum_columns": ["wknd_nights", "week_nights"],
        "unit_price": "rate", "unit_price_times": "nights",
        "measure_columns": ["nights", "rate_x_nights"],
        "role:nights": "count", "role:rate_x_nights": "amount",
    })
    W = Workspace(ws)
    w = (dt.date(2025, 4, 1), dt.date(2025, 4, 30))
    exp_nights = float((df["wknd_nights"] + df["week_nights"]).sum())
    exp_rev = float((df["rate"] * (df["wknd_nights"] + df["week_nights"])).sum())
    assert W.total("nights", w) == pytest.approx(exp_nights)
    assert W.total("rate_x_nights", w) == pytest.approx(exp_rev)
    assert (W.total("rate_x_nights", w) / W.total("nights", w)) == pytest.approx(exp_rev / exp_nights)


# B-12 (test_derived::test_the_derived_columns_are_recorded_in_the_source)
def test_b12_derived_columns_add_and_mul_recorded_in_project_source(tmp_path):
    df = pd.DataFrame({
        "day": ["2025-04-01", "2025-04-02"],
        "wknd_nights": [1, 2],
        "week_nights": [2, 3],
        "rate": [100.0, 150.0],
        "region": ["N", "S"],
    })
    _, ws = _init_tables(tmp_path, {"stays": df})
    intake.confirm(ws, {
        "main_table": "stays", "date_column": "day", "dimensions": ["region"],
        "sum_columns": ["wknd_nights", "week_nights"],
        "unit_price": "rate", "unit_price_times": "nights",
        "measure_columns": ["nights", "rate_x_nights"],
        "role:nights": "count", "role:rate_x_nights": "amount",
    })
    proj = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8"))
    dcols = proj["sources"]["stays"]["derive_columns"]
    ops = {c["op"]: c["columns"] for c in dcols}
    assert ops["add"] == ["wknd_nights", "week_nights"]
    assert ops["mul"] == ["rate", "nights"]


# B-13 (test_holiday_calendar_single_day::test_start_end_calendar_regression_guard)
def test_b13_start_end_holiday_calendar_loads_exact_records(tmp_path):
    sales = pd.DataFrame({
        "day": pd.date_range("2025-01-01", periods=10).strftime("%Y-%m-%d"),
        "amount": [10.0] * 10,
        "region": ["N", "S"] * 5,
    })
    cal = pd.DataFrame({
        "name": ["H1", "H2", "H3", "H4"],
        "start_date": ["2025-01-01", "2025-01-03", "2025-01-05", "2025-01-08"],
        "end_date": ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-09"],
    })
    _, ws = _init_tables(tmp_path, {"sales": sales, "holidays": cal})
    intake.confirm(ws, {
        "main_table": "sales", "date_column": "day", "measure_columns": ["amount"],
        "role:amount": "amount", "dimensions": ["region"],
        "kind:holidays": "calendar", "event_text:holidays": "name",
        "calendar_start:holidays": "start_date", "calendar_end:holidays": "end_date",
    })
    W = Workspace(ws)
    frame = W.external.frame("holidays")
    assert len(frame) == 4
    assert list(frame["name"]) == ["H1", "H2", "H3", "H4"]


# B-14 (test_intake::test_the_draft_reads_shapes)
def test_b14_sku_to_products_link_coverage_is_one(tmp_path):
    sales = pd.DataFrame({"day": ["2025-01-01", "2025-01-02"], "sku": ["S1", "S2"], "amount": [10.0, 20.0]})
    products = pd.DataFrame({"sku": ["S1", "S2", "S3"], "cat": ["A", "B", "C"]})
    d, _ = _init_tables(tmp_path, {"sales": sales, "products": products})
    lk = next(x for x in d["links"] if x["left_table"] == "sales" and x["right_table"] == "products" and x["left_column"] == "sku")
    assert lk["coverage"] == pytest.approx(1.0)
    assert "suggested" not in lk


# B-15 (test_grain::test_the_draft_records_which_columns_add_up_and_on_how_many_parent_rows)
def test_b15_draft_grain_records_exact_counts_and_totals(tmp_path):
    orders, items = _parent_child_frames()
    d, _ = _init_tables(tmp_path, {"orders": orders, "items": items})
    g = next(x for x in d["grain"] if x["child"] == "items" and x["parent"] == "orders")
    assert g["child_rows"] == 6 and g["parent_rows"] == 4
    s = g["sums"][0]
    assert s["child_total"] == pytest.approx(140.0)
    assert s["parent_total"] == pytest.approx(140.0)
    assert s["parent_rows_matching"] == pytest.approx(1.0)


# B-16 (test_grain::test_the_main_table_question_shows_both_options_with_rows_what_one_row_is_and_sums)
def test_b16_main_table_question_lists_both_tables_and_row_counts(tmp_path):
    orders, items = _parent_child_frames()
    d, _ = _init_tables(tmp_path, {"orders": orders, "items": items})
    mq = next(q for q in d["questions"] if q["id"] == "main_table")
    assert set(mq["options"]) == {"items", "orders"}
    assert "suggested" not in mq
    assert d["tables"]["orders"]["rows"] == 4 and d["tables"]["items"]["rows"] == 6
    assert "4 rows" in mq["evidence"]["detail"] and "6 rows" in mq["evidence"]["detail"]


# B-17 (test_intake_shapes::test_the_average_per_order_ignores_orders_that_have_no_amount)
def test_b17_average_per_order_ignores_blank_amount_orders(tmp_path):
    df = pd.DataFrame({
        "day": pd.date_range("2025-01-01", periods=10).strftime("%Y-%m-%d"),
        "order_id": list(range(10)),
        "amount": [10.0, 20.0, np.nan, 40.0, np.nan, 60.0, 70.0, np.nan, 90.0, 100.0],
        "region": ["N", "S"] * 5,
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {
        "main_table": "sales", "date_column": "day", "measure_columns": ["amount"],
        "role:amount": "amount", "order_id": "order_id", "dimensions": ["region"],
    })
    # Add caller-declared ratio metric (amount / id_count) since card 5 does not auto-create ratios
    model_path = ws / "model.yaml"
    model = yaml.safe_load(model_path.read_text(encoding="utf-8"))
    model["measures"]["m_avg"] = {"source": "sales", "agg": "mean", "column": "amount", "date": "day", "dimensions": ["region"]}
    model["metrics"]["per_id"] = {"measure": "m_avg", "label": "per_id", "status": "confirmed"}
    model_path.write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    W = Workspace(ws)
    w = (dt.date(2025, 1, 1), dt.date(2025, 1, 31))
    assert W.total("per_id", w) == pytest.approx(float(df["amount"].dropna().mean()))


def _attach_derive_and_dim(ws, source_name: str, specs: list[dict], dim_name: str):
    proj_path = ws / "project.yaml"
    proj = yaml.safe_load(proj_path.read_text(encoding="utf-8"))
    proj["sources"][source_name]["derive_columns"] = [
        *(proj["sources"][source_name].get("derive_columns") or []), *specs
    ]
    proj_path.write_text(yaml.safe_dump(proj, allow_unicode=True, sort_keys=False), encoding="utf-8")
    model_path = ws / "model.yaml"
    model = yaml.safe_load(model_path.read_text(encoding="utf-8"))
    model["dimensions"][dim_name] = {"label": dim_name, "column": dim_name}
    for m in model["measures"].values():
        if dim_name not in m["dimensions"]:
            m["dimensions"].append(dim_name)
    model_path.write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")


# B-18 (test_order_derived_dimension::test_run_cuts_the_derived_dimension_and_the_report_names_it)
def test_b18_bands_derived_dimension_decomposes_closed(tmp_path):
    days = pd.date_range("2025-05-01", periods=14).strftime("%Y-%m-%d")
    df = pd.DataFrame({"day": days, "amount": [20.0, 80.0] * 7, "region": ["N", "S"] * 7})
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {"main_table": "sales", "date_column": "day", "measure_columns": ["amount"], "role:amount": "amount", "dimensions": ["region"]})
    _attach_derive_and_dim(ws, "sales", [{"name": "amt_band", "op": "bands", "columns": ["amount"], "edges": [50], "labels": ["low", "high"]}], "amt_band")
    W = Workspace(ws)
    res = additive.decompose(W.segments("amount", "amt_band", window("2025-05-01", "2025-05-07"), window("2025-05-08", "2025-05-14")))
    assert res["closed"] is True
    assert {s["key"] for s in res["segments"]} == {"low", "high"}


# B-19 (test_order_derived_dimension::test_unattended_answers_register_the_bands_as_a_dimension_and_write_how_they_were_made)
def test_b19_bands_derived_dimension_labels_and_counts(tmp_path):
    df = pd.DataFrame({"day": ["2025-05-01"] * 4, "amount": [10.0, 30.0, 70.0, 120.0], "region": ["N"] * 4})
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {"main_table": "sales", "date_column": "day", "measure_columns": ["amount"], "role:amount": "amount", "dimensions": ["region"]})
    _attach_derive_and_dim(ws, "sales", [{"name": "amt_band", "op": "bands", "columns": ["amount"], "edges": [50, 100], "labels": ["low", "mid", "high"]}], "amt_band")
    W = Workspace(ws)
    vc = W.sources.frame("sales")["amt_band"].value_counts().to_dict()
    assert vc == {"low": 2, "mid": 1, "high": 1}


# B-20 (test_order_derived_dimension_crossday::test_run_cuts_the_cross_day_band_and_the_report_names_it)
def test_b20_crossday_by_key_band_decomposes_closed(tmp_path):
    df = pd.DataFrame({
        "day": ["2025-05-01", "2025-05-02", "2025-05-08", "2025-05-09"],
        "ord": ["o1", "o1", "o2", "o2"],
        "amount": [30.0, 30.0, 10.0, 10.0],
        "region": ["N", "N", "S", "S"],
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {"main_table": "sales", "date_column": "day", "measure_columns": ["amount"], "role:amount": "amount", "dimensions": ["region"]})
    _attach_derive_and_dim(ws, "sales", [
        {"name": "ord_total", "op": "by_key", "agg": "sum", "columns": ["ord", "amount"]},
        {"name": "ord_band", "op": "bands", "columns": ["ord_total"], "edges": [40], "labels": ["small", "big"]},
    ], "ord_band")
    W = Workspace(ws)
    res = additive.decompose(W.segments("amount", "ord_band", window("2025-05-01", "2025-05-07"), window("2025-05-08", "2025-05-14")))
    assert res["closed"] is True
    assert {s["key"] for s in res["segments"]} == {"small", "big"}


# B-21 (test_order_derived_dimension_crossday::test_unattended_registers_the_cross_day_bands_and_an_order_keeps_one_band_across_its_days)
def test_b21_crossday_order_keeps_one_band_across_days(tmp_path):
    df = pd.DataFrame({
        "day": ["2025-05-01", "2025-05-03", "2025-05-02", "2025-05-04"],
        "ord": ["o1", "o1", "o2", "o2"],
        "amount": [30.0, 30.0, 10.0, 5.0],
        "region": ["N", "N", "S", "S"],
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {"main_table": "sales", "date_column": "day", "measure_columns": ["amount"], "role:amount": "amount", "dimensions": ["region"]})
    _attach_derive_and_dim(ws, "sales", [
        {"name": "ord_total", "op": "by_key", "agg": "sum", "columns": ["ord", "amount"]},
        {"name": "ord_band", "op": "bands", "columns": ["ord_total"], "edges": [40], "labels": ["small", "big"]},
    ], "ord_band")
    W = Workspace(ws)
    f = W.sources.frame("sales")
    assert (f.groupby("ord")["ord_band"].nunique() == 1).all()
    assert f.loc[f["ord"] == "o1", "ord_band"].iloc[0] == "big"
    assert f.loc[f["ord"] == "o2", "ord_band"].iloc[0] == "small"


# B-22 (test_order_derived_dimension_lines::test_a_whole_order_amount_repeated_on_each_row_is_not_added_up_again)
def test_b22_repeated_order_amount_per_row_by_key_div(tmp_path):
    df = pd.DataFrame({
        "day": ["2025-05-01"] * 4,
        "ord": ["k3", "k3", "k3", "k1"],
        "order_amt": [90.0, 90.0, 90.0, 40.0],
        "region": ["N"] * 4,
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {"main_table": "sales", "date_column": "day", "measure_columns": ["order_amt"], "role:order_amt": "amount", "dimensions": ["region"]})
    _attach_derive_and_dim(ws, "sales", [
        {"name": "ord_rows", "op": "by_key", "agg": "count", "columns": ["ord"]},
        {"name": "amt_per_row", "op": "div", "columns": ["order_amt", "ord_rows"]},
        {"name": "row_band", "op": "bands", "columns": ["amt_per_row"], "edges": [35], "labels": ["low", "high"]},
    ], "row_band")
    W = Workspace(ws)
    f = W.sources.frame("sales")
    assert list(f.loc[f["ord"] == "k3", "amt_per_row"]) == pytest.approx([30.0, 30.0, 30.0])
    assert f.loc[f["ord"] == "k3", "row_band"].nunique() == 1


# B-23 (test_order_derived_dimension_lines::test_run_cuts_the_amount_per_row_band_and_the_report_names_it)
def test_b23_amount_per_row_band_decomposes_closed(tmp_path):
    df = pd.DataFrame({
        "day": ["2025-05-01", "2025-05-01", "2025-05-08", "2025-05-08"],
        "ord": ["a", "a", "b", "c"],
        "amount": [10.0, 10.0, 80.0, 90.0],
        "region": ["N", "N", "S", "S"],
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {"main_table": "sales", "date_column": "day", "measure_columns": ["amount"], "role:amount": "amount", "dimensions": ["region"]})
    _attach_derive_and_dim(ws, "sales", [
        {"name": "ord_rows", "op": "by_key", "agg": "count", "columns": ["ord"]},
        {"name": "ord_sum", "op": "by_key", "agg": "sum", "columns": ["ord", "amount"]},
        {"name": "amt_per_row", "op": "div", "columns": ["ord_sum", "ord_rows"]},
        {"name": "row_band", "op": "bands", "columns": ["amt_per_row"], "edges": [50], "labels": ["low", "high"]},
    ], "row_band")
    W = Workspace(ws)
    res = additive.decompose(W.segments("amount", "row_band", window("2025-05-01", "2025-05-07"), window("2025-05-08", "2025-05-14")))
    assert res["closed"] is True


# B-24 (test_order_derived_dimension_lines::test_unattended_answers_register_both_bands_and_every_row_of_an_order_shares_its_band)
def test_b24_every_row_of_order_shares_both_derived_bands(tmp_path):
    df = pd.DataFrame({
        "day": ["2025-05-01"] * 5,
        "ord": ["a", "a", "a", "b", "b"],
        "amount": [10.0, 20.0, 30.0, 50.0, 50.0],
        "region": ["N"] * 5,
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {"main_table": "sales", "date_column": "day", "measure_columns": ["amount"], "role:amount": "amount", "dimensions": ["region"]})
    _attach_derive_and_dim(ws, "sales", [
        {"name": "ord_rows", "op": "by_key", "agg": "count", "columns": ["ord"]},
        {"name": "rows_band", "op": "bands", "columns": ["ord_rows"], "edges": [3], "labels": ["short", "long"]},
    ], "rows_band")
    W = Workspace(ws)
    f = W.sources.frame("sales")
    assert (f.groupby("ord")["rows_band"].nunique() == 1).all()
    assert set(f["rows_band"]) == {"short", "long"}


# B-25 (test_order_key_and_detail_table::test_run_cuts_by_rows_per_order_from_the_detail_and_the_report_names_it)
def test_b25_from_detail_rows_per_order_band_decomposes_closed(tmp_path):
    orders = pd.DataFrame({
        "order_id": [1, 2, 3, 4],
        "day": ["2025-05-01", "2025-05-02", "2025-05-08", "2025-05-09"],
        "amount": [30.0, 50.0, 40.0, 60.0],
        "region": ["N", "S", "N", "S"],
    })
    lines = pd.DataFrame({"order_id": [1, 2, 2, 2, 3, 4, 4, 4], "sku": list("abcdefgh")})
    _, ws = _init_tables(tmp_path, {"orders": orders, "lines": lines})
    intake.confirm(ws, {"main_table": "orders", "date_column": "day", "measure_columns": ["amount"], "role:amount": "amount", "dimensions": ["region"], "kind:lines": "ignore"})
    proj_path = ws / "project.yaml"
    proj = yaml.safe_load(proj_path.read_text(encoding="utf-8"))
    proj["sources"]["lines"] = {"type": "csv", "path": "../tables/lines.csv"}
    proj_path.write_text(yaml.safe_dump(proj, allow_unicode=True, sort_keys=False), encoding="utf-8")
    _attach_derive_and_dim(ws, "orders", [
        {"name": "detail_rows", "op": "from_detail", "agg": "count", "source": "lines", "columns": ["order_id"]},
        {"name": "detail_band", "op": "bands", "columns": ["detail_rows"], "edges": [2], "labels": ["single", "multi"]},
    ], "detail_band")
    W = Workspace(ws)
    res = additive.decompose(W.segments("amount", "detail_band", window("2025-05-01", "2025-05-07"), window("2025-05-08", "2025-05-14")))
    assert res["closed"] is True
    assert {s["key"] for s in res["segments"]} == {"single", "multi"}


# B-26 (test_order_key_and_detail_table::test_unattended_e0_adopts_the_detail_bands_attaches_them_by_key_and_says_which_can_be_a_cause)
def test_b26_from_detail_count_matches_hand_count_per_order(tmp_path):
    orders = pd.DataFrame({"order_id": [1, 2, 3], "day": ["2025-05-01"] * 3, "amount": [10.0, 20.0, 30.0], "region": ["N"] * 3})
    lines = pd.DataFrame({"order_id": [1, 1, 1, 2], "sku": ["a", "b", "c", "d"]})
    _, ws = _init_tables(tmp_path, {"orders": orders, "lines": lines})
    intake.confirm(ws, {"main_table": "orders", "date_column": "day", "measure_columns": ["amount"], "role:amount": "amount", "dimensions": ["region"], "kind:lines": "ignore"})
    proj_path = ws / "project.yaml"
    proj = yaml.safe_load(proj_path.read_text(encoding="utf-8"))
    proj["sources"]["lines"] = {"type": "csv", "path": "../tables/lines.csv"}
    proj_path.write_text(yaml.safe_dump(proj, allow_unicode=True, sort_keys=False), encoding="utf-8")
    _attach_derive_and_dim(ws, "orders", [
        {"name": "detail_rows", "op": "from_detail", "agg": "count", "source": "lines", "columns": ["order_id"]},
    ], "detail_rows")
    W = Workspace(ws)
    got = W.sources.frame("orders").set_index("order_id")["detail_rows"].to_dict()
    assert {str(k): v for k, v in got.items()} == {"1": 3.0, "2": 1.0, "3": 0.0}


# B-27 (test_first_use::test_init_asks_and_confirm_builds_a_runnable_workspace)
def test_b27_init_and_confirm_build_runnable_workspace_with_no_problems(tmp_path):
    df = pd.DataFrame({
        "day": pd.date_range("2025-06-01", periods=14).strftime("%Y-%m-%d"),
        "order_id": list(range(14)),
        "amount": [50.0 + i for i in range(14)],
        "region": ["N", "S"] * 7,
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    out = intake.confirm(ws, {
        "main_table": "sales", "date_column": "day", "measure_columns": ["amount"],
        "role:amount": "amount", "order_id": "order_id", "dimensions": ["region"],
    })
    assert set(out["metrics"]) == {"amount", "id_count"}
    W = Workspace(ws)
    assert all_problems(W) == []
    w = (dt.date(2025, 6, 1), dt.date(2025, 6, 14))
    assert W.total("amount", w) == pytest.approx(float(df["amount"].sum()))


# B-28 (test_questions::test_a_key_of_a_small_dated_table_is_offered_as_a_link_target)
def test_b28_small_dated_table_key_link_coverage_is_one(tmp_path):
    campaigns = pd.DataFrame({"camp_id": [1, 2, 3], "start_day": ["2025-01-01", "2025-01-05", "2025-01-10"], "name": ["A", "B", "C"]})
    orders = pd.DataFrame({"day": ["2025-01-02", "2025-01-06", "2025-01-11"], "camp_id": [1, 2, 3], "amount": [10.0, 20.0, 30.0]})
    d, _ = _init_tables(tmp_path, {"orders": orders, "campaigns": campaigns})
    lk = next(x for x in d["links"] if x["left_table"] == "orders" and x["right_table"] == "campaigns" and x["left_column"] == "camp_id")
    assert lk["coverage"] == pytest.approx(1.0)
    assert "suggested" not in lk


# B-29 (test_questions::test_the_old_per_column_answers_still_write_the_same_model)
def test_b29_per_column_role_answers_written_verbatim_to_model(tmp_path):
    df = pd.DataFrame({
        "day": ["2025-01-01", "2025-01-02"],
        "revenue": [100.0, 200.0],
        "units": [2, 4],
        "region": ["N", "S"],
    })
    _, ws = _init_tables(tmp_path, {"sales": df})
    intake.confirm(ws, {
        "main_table": "sales", "date_column": "day",
        "measure_columns": ["revenue", "units"],
        "role:revenue": "amount", "role:units": "count", "dimensions": ["region"],
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["metrics"]["revenue"]["role"] == "amount"
    assert model["metrics"]["units"]["role"] == "count"
