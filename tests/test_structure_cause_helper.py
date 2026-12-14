"""Unit tests for aib.structure_cause (helper only; report wording is in test_structure_not_cause_report)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from aib.defaults import rules as default_rules
from aib.structure_cause import (
    NOTE_EN,
    NOTE_ZH,
    dimension_comes_from_metric,
    metric_value_columns,
)
from aib.workspace import Workspace


def _ws(tmp_path: Path, *, dims, measures=None, metrics=None, derive=None) -> Workspace:
    root = Path(tmp_path)
    root.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{
        "oid": "1", "order_date": "2026-10-01", "amount": 1.0, "qty": 1.0,
        "amount_band": "high", "ratio_band": "high", "region": "east",
        "noise": 1.0, "flag": "ok",
    }]).to_csv(root / "data.csv", index=False)
    measures = measures or {
        "amount_m": {"source": "data", "agg": "sum", "column": "amount",
                     "date": "order_date", "dimensions": dims},
        "qty_m": {"source": "data", "agg": "sum", "column": "qty",
                  "date": "order_date", "dimensions": dims},
    }
    metrics = metrics or {
        "amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"},
        "qty": {"label": "Qty", "measure": "qty_m", "unit": "count"},
        "aov": {"label": "AOV", "kind": "ratio", "numerator": "amount",
                "denominator": "qty", "unit": "currency"},
    }
    (root / "project.yaml").write_text(yaml.safe_dump({
        "name": "h", "language": "en",
        "sources": {"data": {"type": "csv", "path": "data.csv", "date_columns": ["order_date"], "key": "oid"}},
    }, allow_unicode=True), encoding="utf-8")
    (root / "model.yaml").write_text(yaml.safe_dump({
        "measures": measures, "metrics": metrics,
        "dimensions": {d: {"label": d, "column": d} for d in dims},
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
