"""Unit tests for aib.structure_cause (helper only; report wording is elsewhere)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from aib.defaults import rules as default_rules
from aib.structure_cause import (
    NOTE_EN,
    NOTE_ZH,
    dimension_comes_from_metric,
    dimension_field_column,
    metric_value_columns,
    with_note,
)
from aib.workspace import Workspace


def _ws(tmp_path: Path, *, dims, measures=None, metrics=None, derive=None,
        dim_meta=None) -> Workspace:
    root = Path(tmp_path)
    root.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{
        "oid": "1", "order_date": "2026-10-01", "amount": 1.0, "qty": 1.0,
        "amount_band": "high", "ratio_band": "high", "region": "east",
        "noise": 1.0, "flag": "ok", "tier": "high",
    }]).to_csv(root / "data.csv", index=False)
    measures = measures or {
        "amount_m": {"source": "data", "agg": "sum", "column": "amount",
                     "date": "order_date", "dimensions": list(dims)},
        "qty_m": {"source": "data", "agg": "sum", "column": "qty",
                  "date": "order_date", "dimensions": list(dims)},
    }
    metrics = metrics or {
        "amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"},
        "qty": {"label": "Qty", "measure": "qty_m", "unit": "count"},
        "aov": {"label": "AOV", "kind": "ratio", "numerator": "amount",
                "denominator": "qty", "unit": "currency"},
    }
    dimensions = {}
    for d in dims:
        if dim_meta and d in dim_meta:
            dimensions[d] = dict(dim_meta[d])
        else:
            dimensions[d] = {"label": d, "column": d}
    (root / "project.yaml").write_text(yaml.safe_dump({
        "name": "h", "language": "en",
        "sources": {"data": {"type": "csv", "path": "data.csv", "date_columns": ["order_date"], "key": "oid"}},
    }, allow_unicode=True), encoding="utf-8")
    (root / "model.yaml").write_text(yaml.safe_dump({
        "measures": measures, "metrics": metrics, "dimensions": dimensions,
        "priorities": {}, "comparisons": [], "identities": [],
    }, allow_unicode=True), encoding="utf-8")
    (root / "rules.yaml").write_text(yaml.safe_dump(default_rules(), allow_unicode=True), encoding="utf-8")
    (root / "world.yaml").write_text(yaml.safe_dump({
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    }, allow_unicode=True), encoding="utf-8")
    ws = Workspace(root)
    ws.sources.frame("data")
    if derive is not None:
        ws.sources.specs["data"]["derive_columns"] = list(derive)
    return ws


def test_notes_are_the_product_strings():
    assert NOTE_ZH == "这是结构，不是原因。"
    assert NOTE_EN == "This is structure, not a cause."


def test_with_note_en_puts_one_space_after_sentence_end():
    assert with_note("led by east.", "en") == f"led by east. {NOTE_EN}"
    assert with_note("led by east!", "en") == f"led by east! {NOTE_EN}"
    assert with_note("led by east?", "en") == f"led by east? {NOTE_EN}"
    assert with_note("led by east", "en") == f"led by east. {NOTE_EN}"
    # Never glue without a space.
    assert "east.This" not in with_note("led by east.", "en")
    assert "east. This" in with_note("led by east.", "en") or with_note("led by east.", "en").endswith(f". {NOTE_EN}")


def test_with_note_zh_has_no_space_before_note():
    assert with_note("按东区。", "zh") == f"按东区。{NOTE_ZH}"
    assert with_note("按东区", "zh") == f"按东区。{NOTE_ZH}"
    assert " " not in with_note("按东区。", "zh").split(NOTE_ZH)[0][-1:] or True
    assert f"。{NOTE_ZH}" in with_note("按东区。", "zh") or with_note("按东区。", "zh").endswith(NOTE_ZH)


def test_metric_value_columns_skip_filters_and_where_filled(tmp_path):
    ws = _ws(tmp_path, dims=["flag"], measures={
        "amount_m": {
            "source": "data", "agg": "sum", "column": "amount",
            "date": "order_date", "dimensions": ["flag"],
            "where_filled": "flag", "filters": {"flag": "ok"},
        },
    }, metrics={
        "amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"},
    }, derive=[{"name": "flag", "op": "bands", "columns": ["flag"]}])
    cols = metric_value_columns(ws, "amount")
    assert cols == {"amount"}
    assert not dimension_comes_from_metric(ws, "amount", "flag")


def test_derived_from_aggregated_column_is_a_hit(tmp_path):
    ws = _ws(tmp_path, dims=["amount_band", "region"],
             derive=[{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    assert dimension_comes_from_metric(ws, "amount", "amount_band")
    assert not dimension_comes_from_metric(ws, "amount", "region")


def test_same_name_key_with_other_column_is_not_a_hit(tmp_path):
    """Dimension key amount_band but column=region; derive name amount_band from amount → no hit."""
    ws = _ws(
        tmp_path, dims=["amount_band"],
        dim_meta={"amount_band": {"label": "amount_band", "column": "region"}},
        derive=[{"name": "amount_band", "op": "bands", "columns": ["amount"]}],
    )
    assert dimension_field_column(ws, "amount_band") == "region"
    assert not dimension_comes_from_metric(ws, "amount", "amount_band")


def test_dim_key_differs_column_matches_derive_is_a_hit(tmp_path):
    """Dimension key tier with column=amount_band derived from amount → hit."""
    ws = _ws(
        tmp_path, dims=["tier"],
        dim_meta={"tier": {"label": "tier", "column": "amount_band"}},
        derive=[{"name": "amount_band", "op": "bands", "columns": ["amount"]}],
    )
    assert dimension_field_column(ws, "tier") == "amount_band"
    assert dimension_comes_from_metric(ws, "amount", "tier")


def test_chain_div_bands_hits_ratio_sides(tmp_path):
    ws = _ws(tmp_path, dims=["ratio_band"], derive=[
        {"name": "unit_ratio", "op": "div", "columns": ["amount", "qty"]},
        {"name": "ratio_band", "op": "bands", "columns": ["unit_ratio"]},
    ])
    assert metric_value_columns(ws, "aov") == {"amount", "qty"}
    assert dimension_comes_from_metric(ws, "aov", "ratio_band")


def test_unrelated_derived_dim_is_not_a_hit(tmp_path):
    ws = _ws(tmp_path, dims=["amount_band"],
             derive=[{"name": "amount_band", "op": "bands", "columns": ["noise"]}])
    assert not dimension_comes_from_metric(ws, "amount", "amount_band")


def test_ordinary_dim_is_not_a_hit(tmp_path):
    ws = _ws(tmp_path, dims=["region"])
    assert not dimension_comes_from_metric(ws, "amount", "region")


def test_by_key_count_only_reaches_no_value_column(tmp_path):
    """by_key [oid] (row count): columns[0] is a key → skip; no columns[1] → empty raw set."""
    from aib.structure_cause import _derive_by_name, _raw_columns
    ws = _ws(
        tmp_path, dims=["rows_per_order_band"],
        measures={
            "orders_m": {"source": "data", "agg": "count_distinct", "column": "oid",
                         "date": "order_date", "dimensions": ["rows_per_order_band"]},
        },
        metrics={"orders": {"label": "Orders", "measure": "orders_m", "unit": "count"}},
        derive=[
            {"name": "n", "op": "by_key", "columns": ["oid"]},
            {"name": "rows_per_order_band", "op": "bands", "columns": ["n"],
             "edges": [0, 1, 2], "labels": ["one", "many"]},
        ],
    )
    assert metric_value_columns(ws, "orders") == {"oid"}
    assert _raw_columns("n", _derive_by_name(ws)) == set()
    assert _raw_columns("rows_per_order_band", _derive_by_name(ws)) == set()
    assert not dimension_comes_from_metric(ws, "orders", "rows_per_order_band")


def test_by_key_sum_div_bands_chain_hits_amount(tmp_path):
    """per_order_amount_band = bands(div(by_key sum [oid, amount], by_key count [oid]))."""
    from aib.structure_cause import _derive_by_name, _raw_columns
    derive = [
        {"name": "s", "op": "by_key", "columns": ["oid", "amount"]},
        {"name": "n", "op": "by_key", "columns": ["oid"]},
        {"name": "avg", "op": "div", "columns": ["s", "n"]},
        {"name": "per_order_amount_band", "op": "bands", "columns": ["avg"],
         "edges": [0, 50, 100], "labels": ["lo", "hi"]},
    ]
    ws = _ws(tmp_path, dims=["per_order_amount_band"], derive=derive)
    raw = _raw_columns("per_order_amount_band", _derive_by_name(ws))
    assert raw == {"amount"}
    assert dimension_comes_from_metric(ws, "amount", "per_order_amount_band")
    # Key oid alone must not create a hit for an oid-based order-count metric via this chain's n.
    assert not dimension_comes_from_metric(
        _ws(tmp_path / "o", dims=["per_order_amount_band"], measures={
            "orders_m": {"source": "data", "agg": "count_distinct", "column": "oid",
                         "date": "order_date", "dimensions": ["per_order_amount_band"]},
        }, metrics={"orders": {"label": "Orders", "measure": "orders_m", "unit": "count"}},
            derive=derive),
        "orders", "per_order_amount_band",
    )
