"""Derived dimensions that come from the analysed metric are structure, not a cause.

Fictional shop tables only. Builds a temp workspace per test; no real company data.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import report
from aib.defaults import rules as default_rules
from aib.run import run
from aib.structure_cause import (
    NOTE_EN,
    NOTE_ZH,
    dimension_comes_from_metric,
    metric_value_columns,
)
from aib.workspace import Workspace

BASE = ["2026-09-01", "2026-09-07"]
CUR = ["2026-10-01", "2026-10-07"]


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _rows():
    """Base: high band small, low band large. Current: high band jumps; low stays."""
    rows = []
    for d in pd.date_range("2026-09-01", "2026-09-07"):
        day = str(d.date())
        for i in range(3):
            rows.append({
                "oid": f"b-h-{day}-{i}", "order_date": day, "amount": 10.0, "qty": 2.0,
                "amount_band": "high", "ratio_band": "high", "region": "east",
                "noise": 1.0, "flag": "ok",
            })
            rows.append({
                "oid": f"b-l-{day}-{i}", "order_date": day, "amount": 100.0, "qty": 2.0,
                "amount_band": "low", "ratio_band": "low", "region": "west",
                "noise": 9.0, "flag": "ok",
            })
    for d in pd.date_range("2026-10-01", "2026-10-07"):
        day = str(d.date())
        for i in range(3):
            rows.append({
                "oid": f"c-h-{day}-{i}", "order_date": day, "amount": 200.0, "qty": 2.0,
                "amount_band": "high", "ratio_band": "high", "region": "east",
                "noise": 1.0, "flag": "ok",
            })
            rows.append({
                "oid": f"c-l-{day}-{i}", "order_date": day, "amount": 100.0, "qty": 2.0,
                "amount_band": "low", "ratio_band": "low", "region": "west",
                "noise": 9.0, "flag": "ok",
            })
    return pd.DataFrame(rows)


def build_ws(root: Path, *, dims: list[str], measures: dict | None = None,
             metrics: dict | None = None) -> Path:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    _rows().to_csv(root / "data.csv", index=False)
    measures = measures or {
        "amount_m": {
            "source": "data", "agg": "sum", "column": "amount",
            "date": "order_date", "dimensions": dims,
        },
        "qty_m": {
            "source": "data", "agg": "sum", "column": "qty",
            "date": "order_date", "dimensions": dims,
        },
    }
    metrics = metrics or {
        "amount": {
            "label": {"en": "Amount", "zh": "金额"},
            "measure": "amount_m", "unit": "currency",
        },
        "qty": {
            "label": {"en": "Qty", "zh": "件数"},
            "measure": "qty_m", "unit": "count",
        },
        "aov": {
            "label": {"en": "AOV", "zh": "客单"},
            "kind": "ratio", "numerator": "amount", "denominator": "qty", "unit": "currency",
        },
    }
    _dump(root / "project.yaml", {
        "name": "structure_shop",
        "language": "en",
        "sources": {
            "data": {
                "type": "csv", "path": "data.csv",
                "date_columns": ["order_date"], "key": "oid",
            },
        },
    })
    _dump(root / "model.yaml", {
        "measures": measures,
        "metrics": metrics,
        "dimensions": {d: {"label": d, "column": d} for d in dims},
        "priorities": {},
        "comparisons": [],
        "identities": [],
    })
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    return root


def _inject_derive(ws: Workspace, specs: list) -> None:
    """Keep derive_columns on the source spec for the report, after the frame is cached.

    Coming ops (div, bands) are not applied by the loader yet; the CSV already holds the
    derived values. The report only needs to read the chain from specs.
    """
    ws.sources.frame("data")
    ws.sources.specs["data"]["derive_columns"] = list(specs)


def _run(ws: Workspace, metric: str, dimensions: list[str], tmp_path: Path, tag: str):
    return run(ws, {
        "metric": metric, "current": CUR, "base": BASE,
        "dimensions": dimensions, "id": tag,
    }, out_dir=tmp_path / tag)


def _conclusion(md: str) -> str:
    parts = md.split("\n## ")
    return parts[1] if len(parts) > 1 else md


def _main_cause_line(md: str, lang: str) -> bool:
    if lang == "zh":
        return "过线的解释格是" in md
    return "explanation cell that clears the gates" in md


# ---------- (a) derived dim from the metric's aggregated column ----------

def test_a_derived_dim_from_metric_column_gets_structure_note_not_main_cause(tmp_path):
    root = build_ws(tmp_path / "a", dims=["amount_band", "region"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    assert dimension_comes_from_metric(ws, "amount", "amount_band")
    assert not dimension_comes_from_metric(ws, "amount", "region")

    s = _run(ws, "amount", ["amount_band"], tmp_path, "a_hit")
    assert (s.get("narrative") or {}).get("main") is None or (
        (s.get("narrative") or {}).get("main", {}).get("dimension") != "amount_band"
    )

    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH in zh
    assert NOTE_EN in en
    # Must appear on the breakdown heading that names the dimension.
    assert f"amount_band。{NOTE_ZH}" in zh or f"amount_band{NOTE_ZH}" in zh
    assert f"amount_band. {NOTE_EN}" in en or f"amount_band {NOTE_EN}" in en
    # Not treated as the main cause in the conclusion.
    assert not _main_cause_line(_conclusion(zh), "zh")
    assert not _main_cause_line(_conclusion(en), "en")


# ---------- (b) chain derived (div → bands) touching a ratio metric ----------

def test_b_chain_div_bands_hits_ratio_numerator_or_denominator(tmp_path):
    root = build_ws(tmp_path / "b", dims=["ratio_band", "region"])
    ws = Workspace(root)
    _inject_derive(ws, [
        {"name": "unit_ratio", "op": "div", "columns": ["amount", "qty"]},
        {"name": "ratio_band", "op": "bands", "columns": ["unit_ratio"]},
    ])
    # Ratio metric uses amount (num) and qty (den); chain reaches both.
    assert "amount" in metric_value_columns(ws, "aov")
    assert "qty" in metric_value_columns(ws, "aov")
    assert dimension_comes_from_metric(ws, "aov", "ratio_band")

    s = _run(ws, "aov", ["ratio_band"], tmp_path, "b_hit")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH in zh
    assert NOTE_EN in en
    assert (s.get("narrative") or {}).get("main") is None or (
        (s.get("narrative") or {}).get("main", {}).get("dimension") != "ratio_band"
    )


# ---------- (c) derived dim from unrelated columns → identical to no-derive ----------

def test_c_unrelated_derived_dim_report_identical(tmp_path):
    root = build_ws(tmp_path / "c", dims=["amount_band", "region"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["noise"]}])
    assert not dimension_comes_from_metric(ws, "amount", "amount_band")

    s = _run(ws, "amount", ["amount_band"], tmp_path, "c_unrelated")
    zh1 = report.render(ws, s, "zh", out_dir=None)
    en1 = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH not in zh1 and NOTE_EN not in en1

    # Clearing derive_columns must not change a no-hit report (byte-for-byte).
    ws.sources.specs["data"]["derive_columns"] = []
    zh2 = report.render(ws, s, "zh", out_dir=None)
    en2 = report.render(ws, s, "en", out_dir=None)
    assert zh1 == zh2
    assert en1 == en2
    assert _main_cause_line(_conclusion(zh1), "zh")


# ---------- (d) ordinary dimension → identical ----------

def test_d_ordinary_dim_report_identical(tmp_path):
    root = build_ws(tmp_path / "d", dims=["region", "amount_band"])
    ws = Workspace(root)
    ws.sources.frame("data")
    assert not dimension_comes_from_metric(ws, "amount", "region")

    s = _run(ws, "amount", ["region"], tmp_path, "d_ordinary")
    zh1 = report.render(ws, s, "zh", out_dir=None)
    en1 = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH not in zh1 and NOTE_EN not in en1

    ws.sources.specs["data"]["derive_columns"] = [
        {"name": "amount_band", "op": "bands", "columns": ["amount"]},
    ]
    # Ordinary dim still not a hit; report for this cut must stay identical.
    assert not dimension_comes_from_metric(ws, "amount", "region")
    zh2 = report.render(ws, s, "zh", out_dir=None)
    en2 = report.render(ws, s, "en", out_dir=None)
    assert zh1 == zh2
    assert en1 == en2
    assert _main_cause_line(_conclusion(zh1), "zh")


# ---------- (e) overlap only a measure filter column → no note ----------

def test_e_derived_dim_from_measure_filter_column_only_is_not_a_hit(tmp_path):
    dims = ["flag", "region"]
    measures = {
        "amount_m": {
            "source": "data", "agg": "sum", "column": "amount",
            "date": "order_date", "dimensions": dims,
            # Filter-only column: must not count toward metric columns.
            "where_filled": "flag",
            "filters": {"flag": "ok"},
        },
    }
    metrics = {
        "amount": {
            "label": {"en": "Amount", "zh": "金额"},
            "measure": "amount_m", "unit": "currency",
        },
    }
    root = build_ws(tmp_path / "e", dims=dims, measures=measures, metrics=metrics)
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "flag", "op": "bands", "columns": ["flag"]}])

    cols = metric_value_columns(ws, "amount")
    assert "amount" in cols
    assert "flag" not in cols
    assert not dimension_comes_from_metric(ws, "amount", "flag")

    s = _run(ws, "amount", ["flag"], tmp_path, "e_filter")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH not in zh
    assert NOTE_EN not in en
