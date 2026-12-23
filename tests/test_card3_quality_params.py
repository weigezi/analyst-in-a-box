"""Card 3 quality explicit params: jump_lookback_weeks & top_rows must be passed by caller.

No hidden defaults, no reading from defaults.py; missing param exits 2 via CLI with clear parameter name.
Fictional data only. Positive and negative pairs.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, quality
from aib.workspace import Workspace

ENGINE = Path(__file__).resolve().parents[1] / "skills" / "analyst-in-a-box" / "scripts" / "aib"


def _make_ws(tmp_path: Path) -> Workspace:
    start = dt.date(2026, 1, 5)
    rows = []
    oid = 1
    for i in range(63):
        d = start + dt.timedelta(days=i)
        rows.append({"order_id": f"o{oid}", "date": d.isoformat(), "region": "North", "amount": 100.0 + (i % 5)})
        oid += 1
    pd.DataFrame(rows).to_csv(tmp_path / "sales.csv", index=False)
    (tmp_path / "project.yaml").write_text(yaml.safe_dump({
        "name": "fictional-shop",
        "lang": "en",
        "sources": {"sales": {"type": "csv", "path": "sales.csv", "date_columns": ["date"], "key": "order_id"}},
    }), encoding="utf-8")
    (tmp_path / "model.yaml").write_text(yaml.safe_dump({
        "measures": {"rev": {"source": "sales", "date": "date", "column": "amount", "agg": "sum", "dimensions": ["region"]}},
        "metrics": {"revenue": {"measure": "rev", "kind": "amount", "status": "confirmed"}},
        "dimensions": {"region": {"column": "region"}},
    }), encoding="utf-8")
    (tmp_path / "rules.yaml").write_text(yaml.safe_dump({"params": {}}), encoding="utf-8")
    (tmp_path / "world.yaml").write_text(yaml.safe_dump({"entities": [], "mechanisms": [], "events": [], "actions": [], "findings": []}), encoding="utf-8")
    return Workspace(tmp_path)


def test_quality_assess_requires_explicit_jump_lookback_weeks(tmp_path):
    ws = _make_ws(tmp_path)
    base = (dt.date(2026, 2, 23), dt.date(2026, 3, 1))
    cur = (dt.date(2026, 3, 2), dt.date(2026, 3, 8))
    with pytest.raises(quality.MissingQualityParam) as exc:
        quality.assess(ws, "revenue", base, cur, {}, top_rows=5)
    assert "jump_lookback_weeks" in str(exc.value)


def test_quality_assess_requires_explicit_top_rows(tmp_path):
    ws = _make_ws(tmp_path)
    base = (dt.date(2026, 2, 23), dt.date(2026, 3, 1))
    cur = (dt.date(2026, 3, 2), dt.date(2026, 3, 8))
    with pytest.raises(quality.MissingQualityParam) as exc:
        quality.assess(ws, "revenue", base, cur, {}, jump_lookback_weeks=8)
    assert "top_rows" in str(exc.value)


def test_quality_single_rows_and_top_note_require_explicit_top_rows(tmp_path):
    ws = _make_ws(tmp_path)
    base = (dt.date(2026, 2, 23), dt.date(2026, 3, 1))
    cur = (dt.date(2026, 3, 2), dt.date(2026, 3, 8))
    with pytest.raises(quality.MissingQualityParam) as exc1:
        quality._single_rows(ws, "revenue", base, cur, {})
    assert "top_rows" in str(exc1.value)
    with pytest.raises(quality.MissingQualityParam) as exc2:
        quality._top_rows_note(ws, "revenue", base, cur, {}, {"rows": [{"effect": 100.0}], "change": 10.0})
    assert "top_rows" in str(exc2.value)


def test_quality_assess_succeeds_with_explicit_params(tmp_path):
    ws = _make_ws(tmp_path)
    base = (dt.date(2026, 2, 23), dt.date(2026, 3, 1))
    cur = (dt.date(2026, 3, 2), dt.date(2026, 3, 8))
    res = quality.assess(ws, "revenue", base, cur, {}, jump_lookback_weeks=8, top_rows=3)
    sr = next(c for c in res["checks"] if c["check"] == "no_single_row_dominates")
    assert len(sr["rows"]) == 3


def test_cli_check_quality_missing_params_exits_2_and_names_param(tmp_path, capsys):
    _make_ws(tmp_path)
    rc1 = cli.main([
        "check", "quality", "--workspace", str(tmp_path), "--metric", "revenue",
        "--base", "2026-02-23", "2026-03-01", "--current", "2026-03-02", "2026-03-08",
        "--top-rows", "5",
    ])
    err1 = capsys.readouterr().err
    assert rc1 == 2
    assert "jump_lookback_weeks" in err1

    rc2 = cli.main([
        "check", "quality", "--workspace", str(tmp_path), "--metric", "revenue",
        "--base", "2026-02-23", "2026-03-01", "--current", "2026-03-02", "2026-03-08",
        "--jump-lookback-weeks", "8",
    ])
    err2 = capsys.readouterr().err
    assert rc2 == 2
    assert "top_rows" in err2


def test_cli_check_quality_with_both_explicit_params_exits_0(tmp_path, capsys):
    _make_ws(tmp_path)
    rc = cli.main([
        "check", "quality", "--workspace", str(tmp_path), "--metric", "revenue",
        "--base", "2026-02-23", "2026-03-01", "--current", "2026-03-02", "2026-03-08",
        "--jump-lookback-weeks", "8", "--top-rows", "3",
    ])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert "checks" in out and "notes" in out


def test_quality_source_has_no_defaults_param_lookups():
    src = (ENGINE / "quality.py").read_text(encoding="utf-8")
    assert "quality_jump_lookback_weeks" not in src
    assert "quality_top_rows" not in src
    assert "from .defaults import param" not in src
