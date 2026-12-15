"""Behavioural report checks: metric-derived dimensions get the structure note once, not main-cause.

Uses only public entry points (run + report.render). Note strings are literals so red can
fail on assertions against unchanged code. Fictional shop tables only.

By design: a pre-banded CSV column with no derive_columns lineage is not detected.
Real bands/div/by_key end-to-end (loader-applied) waits on the sources PR; until then,
band/div chains are declared on specs after frame cache for detection-only cases.
The real `add` op is exercised with derive_columns in project.yaml (no injection).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from aib import report
from aib.defaults import rules as default_rules
from aib.run import run
from aib.workspace import Workspace

NOTE_ZH = "这是结构，不是原因。"
NOTE_EN = "This is structure, not a cause."

BASE = ["2026-09-01", "2026-09-07"]
CUR = ["2026-10-01", "2026-10-07"]


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _rows(*, extra_cols=None):
    rows = []
    for d in pd.date_range("2026-09-01", "2026-09-07"):
        day = str(d.date())
        for i in range(3):
            rows.append({
                "oid": f"b-h-{day}-{i}", "order_date": day, "amount": 10.0, "qty": 2.0,
                "amount_band": "high", "ratio_band": "high", "region": "east",
                "noise": 1.0, "flag": "ok", "pre_band": "high",
            })
            rows.append({
                "oid": f"b-l-{day}-{i}", "order_date": day, "amount": 100.0, "qty": 2.0,
                "amount_band": "low", "ratio_band": "low", "region": "west",
                "noise": 9.0, "flag": "ok", "pre_band": "low",
            })
    for d in pd.date_range("2026-10-01", "2026-10-07"):
        day = str(d.date())
        for i in range(3):
            rows.append({
                "oid": f"c-h-{day}-{i}", "order_date": day, "amount": 200.0, "qty": 2.0,
                "amount_band": "high", "ratio_band": "high", "region": "east",
                "noise": 1.0, "flag": "ok", "pre_band": "high",
            })
            rows.append({
                "oid": f"c-l-{day}-{i}", "order_date": day, "amount": 100.0, "qty": 2.0,
                "amount_band": "low", "ratio_band": "low", "region": "west",
                "noise": 9.0, "flag": "ok", "pre_band": "low",
            })
    df = pd.DataFrame(rows)
    if extra_cols:
        for k, v in extra_cols.items():
            df[k] = v(df) if callable(v) else v
    return df


def build_ws(root: Path, *, dims: list[str], measures=None, metrics=None,
             derive_columns=None, dim_meta=None, frame=None) -> Path:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (frame if frame is not None else _rows()).to_csv(root / "data.csv", index=False)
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
    dimensions = {}
    for d in dims:
        if dim_meta and d in dim_meta:
            dimensions[d] = dict(dim_meta[d])
        else:
            dimensions[d] = {"label": d, "column": d}
    src = {
        "type": "csv", "path": "data.csv",
        "date_columns": ["order_date"], "key": "oid",
    }
    if derive_columns is not None:
        src["derive_columns"] = list(derive_columns)
    _dump(root / "project.yaml", {
        "name": "structure_shop", "language": "en",
        "sources": {"data": src},
    })
    _dump(root / "model.yaml", {
        "measures": measures, "metrics": metrics, "dimensions": dimensions,
        "priorities": {}, "comparisons": [], "identities": [],
    })
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    return root


def _inject_derive(ws: Workspace, specs: list) -> None:
    """Attach forthcoming ops (bands/div) on specs after the frame is cached."""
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


def _note_count(text: str, note: str) -> int:
    return text.count(note)


# ---------- (a)(b)(e) behavioural ----------

def test_a_derived_dim_from_metric_column_note_once_not_main_cause(tmp_path):
    root = build_ws(tmp_path / "a", dims=["amount_band", "region"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    s = _run(ws, "amount", ["amount_band"], tmp_path, "a_hit")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert _note_count(zh, NOTE_ZH) == 1
    assert _note_count(en, NOTE_EN) == 1
    assert not _main_cause_line(_conclusion(zh), "zh")
    assert not _main_cause_line(_conclusion(en), "en")
    main = (s.get("narrative") or {}).get("main")
    assert main is None or main.get("dimension") != "amount_band"


def test_b_chain_div_bands_hits_ratio_note_once(tmp_path):
    root = build_ws(tmp_path / "b", dims=["ratio_band", "region"])
    ws = Workspace(root)
    _inject_derive(ws, [
        {"name": "unit_ratio", "op": "div", "columns": ["amount", "qty"]},
        {"name": "ratio_band", "op": "bands", "columns": ["unit_ratio"]},
    ])
    s = _run(ws, "aov", ["ratio_band"], tmp_path, "b_hit")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert _note_count(zh, NOTE_ZH) == 1
    assert _note_count(en, NOTE_EN) == 1
    main = (s.get("narrative") or {}).get("main")
    assert main is None or main.get("dimension") != "ratio_band"
    assert not _main_cause_line(_conclusion(zh), "zh")


def test_e_filter_column_only_has_no_note(tmp_path):
    dims = ["flag", "region"]
    root = build_ws(tmp_path / "e", dims=dims, measures={
        "amount_m": {
            "source": "data", "agg": "sum", "column": "amount",
            "date": "order_date", "dimensions": dims,
            "where_filled": "flag", "filters": {"flag": "ok"},
        },
    }, metrics={
        "amount": {"label": {"en": "Amount", "zh": "金额"}, "measure": "amount_m", "unit": "currency"},
    })
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "flag", "op": "bands", "columns": ["flag"]}])
    s = _run(ws, "amount", ["flag"], tmp_path, "e_filter")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH not in zh and NOTE_EN not in en


# ---------- main-cause guard (RED if narrative.py reverted) ----------

def test_guard_metric_derived_dim_is_not_narrative_main_or_main_cause_sentence(tmp_path):
    """Passes on the branch; fails if narrative again promotes a metric-derived dim to main."""
    root = build_ws(tmp_path / "guard", dims=["amount_band", "region"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    s = _run(ws, "amount", ["amount_band"], tmp_path, "guard")
    main = (s.get("narrative") or {}).get("main")
    assert main is None or main.get("dimension") != "amount_band"
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert "过线的解释格是" not in _conclusion(zh)
    assert "explanation cell that clears the gates" not in _conclusion(en)


# ---------- real add op in project.yaml (no injection) ----------

def test_real_add_amt_n_from_amount_is_hit_note_once(tmp_path):
    dims = ["amt_n", "region"]
    root = build_ws(
        tmp_path / "add_hit", dims=dims,
        derive_columns=[{"name": "amt_n", "op": "add", "columns": ["amount", "noise"]}],
    )
    ws = Workspace(root)
    s = _run(ws, "amount", ["amt_n"], tmp_path, "add_hit")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert _note_count(zh, NOTE_ZH) == 1
    assert _note_count(en, NOTE_EN) == 1
    main = (s.get("narrative") or {}).get("main")
    assert main is None or main.get("dimension") != "amt_n"
    assert not _main_cause_line(_conclusion(zh), "zh")


def test_real_add_q_n_from_qty_with_metric_amount_is_no_hit(tmp_path):
    dims = ["q_n", "region"]
    root = build_ws(
        tmp_path / "add_miss", dims=dims,
        derive_columns=[{"name": "q_n", "op": "add", "columns": ["qty", "noise"]}],
    )
    ws = Workspace(root)
    s = _run(ws, "amount", ["q_n"], tmp_path, "add_miss")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH not in zh and NOTE_EN not in en


# ---------- regression matrix ----------

def test_reg_band_of_amount_metric_amount_hit(tmp_path):
    root = build_ws(tmp_path / "r1", dims=["amount_band"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    s = _run(ws, "amount", ["amount_band"], tmp_path, "r1")
    assert _note_count(report.render(ws, s, "zh", out_dir=None), NOTE_ZH) == 1


def test_reg_band_of_qty_metric_amount_no(tmp_path):
    root = build_ws(tmp_path / "r2", dims=["amount_band"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["qty"]}])
    s = _run(ws, "amount", ["amount_band"], tmp_path, "r2")
    assert NOTE_ZH not in report.render(ws, s, "zh", out_dir=None)


def test_reg_metric_qty_band_of_amount_no(tmp_path):
    root = build_ws(tmp_path / "r3", dims=["amount_band"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    s = _run(ws, "qty", ["amount_band"], tmp_path, "r3")
    assert NOTE_ZH not in report.render(ws, s, "zh", out_dir=None)


def test_reg_prebanded_csv_without_derive_lineage_no_note(tmp_path):
    """By design: pre-banded column with no derive_columns lineage is not detected."""
    root = build_ws(tmp_path / "r4", dims=["pre_band", "region"])
    ws = Workspace(root)
    assert not (ws.sources.specs["data"].get("derive_columns"))
    s = _run(ws, "amount", ["pre_band"], tmp_path, "r4")
    assert NOTE_ZH not in report.render(ws, s, "zh", out_dir=None)
    assert NOTE_EN not in report.render(ws, s, "en", out_dir=None)


def test_reg_region_cut_while_other_derived_dim_exists_no(tmp_path):
    root = build_ws(tmp_path / "r5", dims=["region", "amount_band"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    s = _run(ws, "amount", ["region"], tmp_path, "r5")
    assert NOTE_ZH not in report.render(ws, s, "zh", out_dir=None)


def test_reg_aov_band_of_numerator_amount_hit(tmp_path):
    root = build_ws(tmp_path / "r6", dims=["amount_band"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    s = _run(ws, "aov", ["amount_band"], tmp_path, "r6")
    assert _note_count(report.render(ws, s, "zh", out_dir=None), NOTE_ZH) == 1


def test_reg_aov_band_of_noise_no(tmp_path):
    root = build_ws(tmp_path / "r7", dims=["amount_band"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["noise"]}])
    s = _run(ws, "aov", ["amount_band"], tmp_path, "r7")
    assert NOTE_ZH not in report.render(ws, s, "zh", out_dir=None)


def test_reg_two_level_chain_b2_from_amount_hit(tmp_path):
    root = build_ws(tmp_path / "r8", dims=["b2", "region"])
    # b2 values already in CSV as amount_band labels; declare chain for detection.
    frame = _rows()
    frame = frame.rename(columns={"amount_band": "b2"})
    root = build_ws(tmp_path / "r8b", dims=["b2", "region"], frame=frame)
    ws = Workspace(root)
    _inject_derive(ws, [
        {"name": "b1", "op": "bands", "columns": ["amount"]},
        {"name": "b2", "op": "bands", "columns": ["b1"]},
    ])
    s = _run(ws, "amount", ["b2"], tmp_path, "r8")
    assert _note_count(report.render(ws, s, "zh", out_dir=None), NOTE_ZH) == 1


def test_reg_chain_from_noise_no(tmp_path):
    frame = _rows()
    frame = frame.rename(columns={"amount_band": "b2"})
    root = build_ws(tmp_path / "r9", dims=["b2"], frame=frame)
    ws = Workspace(root)
    _inject_derive(ws, [
        {"name": "b1", "op": "bands", "columns": ["noise"]},
        {"name": "b2", "op": "bands", "columns": ["b1"]},
    ])
    s = _run(ws, "amount", ["b2"], tmp_path, "r9")
    assert NOTE_ZH not in report.render(ws, s, "zh", out_dir=None)


def test_reg_region_and_amount_band_in_one_run_note_once(tmp_path):
    root = build_ws(tmp_path / "r10", dims=["region", "amount_band"])
    ws = Workspace(root)
    _inject_derive(ws, [{"name": "amount_band", "op": "bands", "columns": ["amount"]}])
    # mode=each cuts every listed dim once so both region and amount_band appear.
    s = run(ws, {
        "metric": "amount", "current": CUR, "base": BASE,
        "dimensions": ["region", "amount_band"], "id": "r10",
        "mode": "each",
    }, out_dir=tmp_path / "r10")
    assert {c["dimension"] for c in s["cuts"]} >= {"region", "amount_band"}
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert _note_count(zh, NOTE_ZH) == 1
    assert _note_count(en, NOTE_EN) == 1


# ---------- by_key chains (declarations injected; loader ops not on main yet) ----------

def test_by_key_count_band_with_order_count_metric_no_note(tmp_path):
    """rows_per_order_band = bands(by_key count [oid]); metric = count_distinct(oid) → no note."""
    frame = _rows()
    frame = frame.rename(columns={"amount_band": "rows_per_order_band"})
    dims = ["rows_per_order_band", "region"]
    root = build_ws(
        tmp_path / "bk_miss", dims=dims, frame=frame,
        measures={
            "orders_m": {
                "source": "data", "agg": "count_distinct", "column": "oid",
                "date": "order_date", "dimensions": dims,
            },
        },
        metrics={
            "orders": {
                "label": {"en": "Orders", "zh": "订单"},
                "measure": "orders_m", "unit": "count",
            },
        },
    )
    ws = Workspace(root)
    _inject_derive(ws, [
        {"name": "n", "op": "by_key", "columns": ["oid"]},
        {"name": "rows_per_order_band", "op": "bands", "columns": ["n"],
         "edges": [0, 1, 2], "labels": ["one", "many"]},
    ])
    s = _run(ws, "orders", ["rows_per_order_band"], tmp_path, "bk_miss")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert NOTE_ZH not in zh and NOTE_EN not in en


def test_by_key_sum_div_bands_amount_hit_note_once_not_main(tmp_path):
    """per_order_amount_band = bands(div(by_key sum [oid, amount], by_key count [oid]))."""
    frame = _rows()
    frame = frame.rename(columns={"amount_band": "per_order_amount_band"})
    dims = ["per_order_amount_band", "region"]
    root = build_ws(tmp_path / "bk_hit", dims=dims, frame=frame)
    ws = Workspace(root)
    _inject_derive(ws, [
        {"name": "s", "op": "by_key", "columns": ["oid", "amount"]},
        {"name": "n", "op": "by_key", "columns": ["oid"]},
        {"name": "avg", "op": "div", "columns": ["s", "n"]},
        {"name": "per_order_amount_band", "op": "bands", "columns": ["avg"],
         "edges": [0, 50, 200], "labels": ["lo", "hi"]},
    ])
    s = _run(ws, "amount", ["per_order_amount_band"], tmp_path, "bk_hit")
    zh = report.render(ws, s, "zh", out_dir=None)
    en = report.render(ws, s, "en", out_dir=None)
    assert _note_count(zh, NOTE_ZH) == 1
    assert _note_count(en, NOTE_EN) == 1
    main = (s.get("narrative") or {}).get("main")
    assert main is None or main.get("dimension") != "per_order_amount_band"
    assert not _main_cause_line(_conclusion(zh), "zh")
    assert not _main_cause_line(_conclusion(en), "en")
