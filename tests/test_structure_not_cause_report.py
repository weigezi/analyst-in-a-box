"""Behavioural report checks: metric-derived dimensions get the structure note, not main-cause.

Uses only public entry points (run + report.render). Note strings are literals here so this
file can fail on assertions against unchanged code that has no structure_cause module.
Fictional shop tables only.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from aib import report
from aib.defaults import rules as default_rules
from aib.run import run
from aib.workspace import Workspace

# Literals — must match the product wording; do not import from aib.structure_cause.
NOTE_ZH = "这是结构，不是原因。"
NOTE_EN = "This is structure, not a cause."

BASE = ["2026-09-01", "2026-09-07"]
CUR = ["2026-10-01", "2026-10-07"]


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _rows():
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
    """Cache the frame, then attach derive_columns for the report to read (ops may be forthcoming)."""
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


def test_a_derived_dim_from_metric_column_gets_structure_note_not_main_cause(tmp_path):
    root = build_ws(tmp_path / "a", dims=["amount_band", "region"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    s = _run(ws, "amount", ["amount_band"], tmp_path, "a_hit")

    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH in zh
    assert NOTE_EN in en
    assert f"amount_band。{NOTE_ZH}" in zh or f"amount_band{NOTE_ZH}" in zh
    assert f"amount_band. {NOTE_EN}" in en or f"amount_band {NOTE_EN}" in en
    assert not _main_cause_line(_conclusion(zh), "zh")
    assert not _main_cause_line(_conclusion(en), "en")
    main = (s.get("narrative") or {}).get("main")
    assert main is None or main.get("dimension") != "amount_band"


def test_b_chain_div_bands_hits_ratio_numerator_or_denominator(tmp_path):
    root = build_ws(tmp_path / "b", dims=["ratio_band", "region"])
    ws = Workspace(root)
    _inject_derive(ws, [
        {"name": "unit_ratio", "op": "div", "columns": ["amount", "qty"]},
        {"name": "ratio_band", "op": "bands", "columns": ["unit_ratio"]},
    ])
    s = _run(ws, "aov", ["ratio_band"], tmp_path, "b_hit")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH in zh
    assert NOTE_EN in en
    main = (s.get("narrative") or {}).get("main")
    assert main is None or main.get("dimension") != "ratio_band"
    assert not _main_cause_line(_conclusion(zh), "zh")
    assert not _main_cause_line(_conclusion(en), "en")


def test_e_derived_dim_from_measure_filter_column_only_has_no_note(tmp_path):
    dims = ["flag", "region"]
    measures = {
        "amount_m": {
            "source": "data", "agg": "sum", "column": "amount",
            "date": "order_date", "dimensions": dims,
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
    s = _run(ws, "amount", ["flag"], tmp_path, "e_filter")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH not in zh
    assert NOTE_EN not in en
