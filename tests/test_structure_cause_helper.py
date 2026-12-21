"""Unit tests for source-aware structure-cause tracing.

Neutral fictional columns only. These checks sit beside the end-to-end report tests:
they pin `(source, column)` tracing for by_key, from_detail, div and bands.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from aib.defaults import rules as default_rules
from aib.structure_cause import (
    KEY_COLUMN_INDEX,
    NOTE_EN,
    NOTE_ZH,
    dimension_comes_from_metric,
    metric_value_columns,
    with_note,
)
from aib.workspace import Workspace


def _ws(tmp_path: Path, *, measures, metrics, dimensions, sources) -> Workspace:
    root = Path(tmp_path)
    root.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{
        "order_id": "1", "dt": "2026-10-01", "amount": 1.0, "channel": "web",
    }]).to_csv(root / "orders.csv", index=False)
    pd.DataFrame([{
        "line_id": "l1", "order_id": "1", "dt": "2026-10-01", "amount": 1.0,
    }]).to_csv(root / "lines.csv", index=False)
    (root / "project.yaml").write_text(yaml.safe_dump({
        "name": "neutral_orders", "language": "en", "sources": sources,
    }, allow_unicode=True), encoding="utf-8")
    (root / "model.yaml").write_text(yaml.safe_dump({
        "measures": measures, "metrics": metrics, "dimensions": dimensions,
        "priorities": {}, "comparisons": [], "identities": [],
    }, allow_unicode=True), encoding="utf-8")
    (root / "rules.yaml").write_text(yaml.safe_dump(default_rules(), allow_unicode=True), encoding="utf-8")
    (root / "world.yaml").write_text(yaml.safe_dump({
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    }, allow_unicode=True), encoding="utf-8")
    return Workspace(root)


def test_notes_and_key_positions():
    assert NOTE_ZH == "这是结构，不是原因。"
    assert NOTE_EN == "This is structure, not a cause."
    assert KEY_COLUMN_INDEX == {"by_key": frozenset({0}), "from_detail": frozenset({0})}


def test_with_note_spacing():
    assert with_note("led by web.", "en") == f"led by web. {NOTE_EN}"
    assert with_note("led by web", "en") == f"led by web. {NOTE_EN}"
    assert with_note("集中在高档。", "zh") == f"集中在高档。{NOTE_ZH}"
    assert with_note("集中在高档", "zh") == f"集中在高档。{NOTE_ZH}"
    assert with_note(f"already. {NOTE_EN}", "en") == f"already. {NOTE_EN}"


def test_by_key_count_does_not_treat_the_key_as_a_value(tmp_path):
    ws = _ws(
        tmp_path,
        measures={
            "m_count": {"source": "orders", "agg": "count_distinct", "column": "order_id",
                        "date": "dt", "dimensions": ["rows_band"]},
            "m_amount": {"source": "orders", "agg": "sum", "column": "amount",
                         "date": "dt", "dimensions": ["rows_band"]},
        },
        metrics={
            "id_count": {"label": "Orders", "measure": "m_count", "unit": "count"},
            "amount": {"label": "Amount", "measure": "m_amount", "unit": "currency"},
        },
        dimensions={"rows_band": {"label": "rows", "column": "rows_band"}},
        sources={"orders": {
            "type": "csv", "path": "orders.csv", "date_columns": ["dt"], "key": "order_id",
            "derive_columns": [
                {"name": "rows_per_order", "op": "by_key", "agg": "count", "columns": ["order_id"]},
                {"name": "rows_band", "op": "bands", "columns": ["rows_per_order"],
                 "edges": [2], "labels": ["lo", "hi"]},
            ],
        }},
    )
    assert metric_value_columns(ws, "id_count") >= {("orders", "order_id")}
    assert dimension_comes_from_metric(ws, "id_count", "rows_band") is False
    assert dimension_comes_from_metric(ws, "amount", "rows_band") is False


def test_div_of_main_amount_and_detail_count_hits_main_amount(tmp_path):
    ws = _ws(
        tmp_path,
        measures={
            "m_amount": {"source": "orders", "agg": "sum", "column": "amount",
                         "date": "dt", "dimensions": ["amount_band"]},
        },
        metrics={"amount": {"label": "Amount", "measure": "m_amount", "unit": "currency"}},
        dimensions={"amount_band": {"label": "band", "column": "amount_band"}},
        sources={
            "orders": {
                "type": "csv", "path": "orders.csv", "date_columns": ["dt"], "key": "order_id",
                "derive_columns": [
                    {"name": "rows_in_lines", "op": "from_detail", "agg": "count",
                     "columns": ["order_id"], "source": "lines", "detail_key": "order_id"},
                    {"name": "amount_per_row", "op": "div", "columns": ["amount", "rows_in_lines"]},
                    {"name": "amount_band", "op": "bands", "columns": ["amount_per_row"],
                     "edges": [10], "labels": ["lo", "hi"]},
                ],
            },
            "lines": {"type": "csv", "path": "lines.csv", "date_columns": ["dt"]},
        },
    )
    assert dimension_comes_from_metric(ws, "amount", "amount_band") is True


def test_from_detail_sum_is_source_aware_when_both_tables_have_amount(tmp_path):
    ws = _ws(
        tmp_path,
        measures={
            "m_orders_amount": {"source": "orders", "agg": "sum", "column": "amount",
                                "date": "dt", "dimensions": ["detail_amount_band"]},
            "m_lines_amount": {"source": "lines", "agg": "sum", "column": "amount",
                               "date": "dt", "dimensions": ["detail_amount_band"]},
        },
        metrics={
            "orders__amount": {"label": "Amount (orders)", "measure": "m_orders_amount", "unit": "currency"},
            "lines__amount": {"label": "Amount (lines)", "measure": "m_lines_amount", "unit": "currency"},
        },
        dimensions={"detail_amount_band": {"label": "detail", "column": "detail_amount_band"}},
        sources={
            "orders": {
                "type": "csv", "path": "orders.csv", "date_columns": ["dt"], "key": "order_id",
                "derive_columns": [
                    {"name": "detail_amount_sum", "op": "from_detail", "agg": "sum",
                     "columns": ["order_id", "amount"], "source": "lines", "detail_key": "order_id"},
                    {"name": "detail_amount_band", "op": "bands", "columns": ["detail_amount_sum"],
                     "edges": [10], "labels": ["lo", "hi"]},
                ],
            },
            "lines": {"type": "csv", "path": "lines.csv", "date_columns": ["dt"]},
        },
    )
    assert dimension_comes_from_metric(ws, "orders__amount", "detail_amount_band") is False
    assert dimension_comes_from_metric(ws, "lines__amount", "detail_amount_band") is True
