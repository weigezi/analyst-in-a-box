"""L3: missing/empty source.kind or status must not fail workspace_valid or block.

Wider sibling of soft source labels. Do not edit the untracked narrow file
tests/test_landing_l3_missing_source_kind.py.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib.defaults import rules as default_rules
from aib.run import run
from aib.validate import model_problems
from aib.workspace import Workspace

CUR = ["2026-10-01", "2026-10-14"]
BASE = ["2026-09-01", "2026-09-14"]


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".json":
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif path.suffix == ".jsonl":
        lines = [json.dumps(r, ensure_ascii=False) for r in obj]
        path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _base_ws(tmp_path, name: str):
    root = tmp_path / name
    root.mkdir(parents=True)
    (root / "data").mkdir()
    rows = []
    for day in range(1, 15):
        for region in ("east", "west"):
            rows.append({
                "day": f"2026-09-{day:02d}", "region": region,
                "order_id": f"b{day}{region}", "revenue": 10.0,
            })
            rows.append({
                "day": f"2026-10-{day:02d}", "region": region,
                "order_id": f"c{day}{region}", "revenue": 12.0,
            })
    pd.DataFrame(rows).to_csv(root / "data" / "orders.csv", index=False)
    model = {
        "north_star": "revenue",
        "measures": {
            "revenue_m": {
                "source": "orders", "agg": "sum", "column": "revenue", "date": "day",
                "dimensions": ["region"],
            },
        },
        "metrics": {
            "revenue": {
                "label": "Revenue", "measure": "revenue_m", "unit": "currency",
                "source": {"kind": "formula"}, "status": "confirmed",
            },
        },
        "dimensions": {"region": {"label": "Region", "column": "region"}},
        "priorities": {
            "revenue": {
                "order": ["region"], "mode": "drill",
                "source": {"kind": "formula"}, "status": "confirmed",
            },
        },
        "scopes": {},
        "comparisons": [], "identities": [],
    }
    _dump(root / "project.yaml", {
        "name": name, "language": "en",
        "sources": {"orders": {
            "type": "csv", "path": "data/orders.csv", "date_columns": ["day"], "key": "order_id",
        }},
    })
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    return root


def _with_scope(tmp_path, name: str, *, source, status="confirmed", omit_status=False):
    root = _base_ws(tmp_path, name)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    sc = {"include": {}, "exclude": {}, "source": source}
    if not omit_status:
        sc["status"] = status
    model["scopes"]["all"] = sc
    _dump(root / "model.yaml", model)
    return root


def _check(s, name):
    return next(c for c in s["checks"] if c["check"] == name)


def _assert_label_ok(root):
    problems = model_problems(Workspace(root))
    assert not any("needs source.kind" in p for p in problems), problems
    assert not any("needs status" in p for p in problems), problems
    s = run(Workspace(root), {
        "metric": "revenue", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert _check(s, "workspace_valid")["pass"] is True, _check(s, "workspace_valid").get("detail")
    assert s.get("blocked") is not True
    return s


def test_missing_source_kind_does_not_block(tmp_path):
    root = _with_scope(tmp_path, "no_kind", source={"note": "no kind"})
    _assert_label_ok(root)


def test_source_not_a_mapping_does_not_block(tmp_path):
    root = _with_scope(tmp_path, "not_map", source="formula")
    _assert_label_ok(root)


def test_empty_source_kind_does_not_block(tmp_path):
    root = _with_scope(tmp_path, "empty_kind", source={"kind": "   "})
    _assert_label_ok(root)


def test_missing_status_does_not_block(tmp_path):
    root = _with_scope(tmp_path, "no_status", source={"kind": "formula"}, omit_status=True)
    _assert_label_ok(root)


def test_empty_status_does_not_block(tmp_path):
    root = _with_scope(tmp_path, "empty_status", source={"kind": "formula"}, status="  ")
    _assert_label_ok(root)


def test_both_kind_and_status_missing_does_not_block(tmp_path):
    root = _with_scope(tmp_path, "both_missing", source={"note": "neither"}, omit_status=True)
    _assert_label_ok(root)


@pytest.mark.parametrize("status", ["open", "something_else"])
def test_written_status_outside_old_list_does_not_block(tmp_path, status):
    root = _with_scope(tmp_path, f"st_{status}", source={"kind": "formula"}, status=status)
    _assert_label_ok(root)


def test_sum_of_source_key_still_blocks(tmp_path):
    from test_landing_l3_judge_fixes import _ratio_ws

    root = _ratio_ws(
        tmp_path, visits_agg="sum", visits_col="row_key", key="row_key",
        role="other", sum_key=True,
    )
    s = run(Workspace(root), {
        "metric": "conversion", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is True
    assert "ratios_within_bounds" in [c["check"] for c in s["checks"] if not c["pass"]]


def test_blank_dimension_mismatch_still_blocks(tmp_path):
    root = tmp_path / "blank_dim"
    root.mkdir()
    (root / "data").mkdir()
    rows = []
    for day in range(1, 15):
        rows.append({"day": f"2026-09-{day:02d}", "region": "east", "revenue": 10.0})
        rows.append({"day": f"2026-09-{day:02d}", "region": "west", "revenue": 10.0})
        rows.append({"day": f"2026-09-{day:02d}", "region": None, "revenue": 50.0})
        rows.append({"day": f"2026-10-{day:02d}", "region": "east", "revenue": 12.0})
        rows.append({"day": f"2026-10-{day:02d}", "region": "west", "revenue": 12.0})
        rows.append({"day": f"2026-10-{day:02d}", "region": None, "revenue": 60.0})
    pd.DataFrame(rows).to_csv(root / "data" / "orders.csv", index=False)
    model = {
        "north_star": "revenue",
        "measures": {
            "revenue_m": {
                "source": "orders", "agg": "sum", "column": "revenue", "date": "day",
                "dimensions": ["region"],
            },
        },
        "metrics": {
            "revenue": {
                "label": "Revenue", "measure": "revenue_m", "unit": "currency",
                "source": {"kind": "formula"}, "status": "confirmed",
            },
        },
        "dimensions": {"region": {"label": "Region", "column": "region"}},
        "priorities": {}, "comparisons": [], "identities": [],
    }
    _dump(root / "project.yaml", {
        "name": "blank", "language": "en",
        "sources": {"orders": {"type": "csv", "path": "data/orders.csv", "date_columns": ["day"]}},
    })
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    s = run(Workspace(root), {
        "metric": "revenue", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is True
    assert "segments_add_up_to_total" in [c["check"] for c in s["checks"] if not c["pass"]]


def test_user_confirmed_with_quote_stays_confirmed(tmp_path):
    from aib import assemble

    root = tmp_path / "uc"
    root.mkdir()
    (root / "data").mkdir()
    (root / "knowledge").mkdir()
    rows = []
    for i in range(40):
        month = "2026-10" if i % 2 == 0 else "2026-09"
        rows.append({
            "order_id": f"o{i}", "service_date": f"{month}-0{(i % 5) + 1}",
            "channel": ["app", "web", "store"][i % 3], "revenue": 10.0 + i,
        })
    pd.DataFrame(rows).to_csv(root / "data" / "orders.csv", index=False)
    _dump(root / "landing.json", {"version": 1, "table": "orders"})
    _dump(root / "materials.json", [{
        "id": "mat_orders", "path": "data/orders.csv", "kind": "table",
        "sha256": _sha256(root / "data" / "orders.csv"), "received_at": "2026-12-22",
    }])
    records = [
        {
            "id": "t_dates", "topic": "tables", "about": ["orders.service_date"],
            "content": "service_date", "source": {"kind": "material", "material": "m", "where": "h"},
            "evidence": [], "status": "confirmed", "supersedes": None, "recorded": "2026-12-22",
        },
        {
            "id": "m_revenue", "topic": "metrics", "about": ["revenue"],
            "content": "revenue = sum(revenue)",
            "source": {"kind": "data_inferred", "probe": "x"},
            "evidence": [], "status": "inferred", "supersedes": None, "recorded": "2026-12-22",
        },
        {
            "id": "c_channel", "topic": "conventions", "about": ["channel"],
            "content": "channel split",
            "source": {"kind": "user_confirmed", "quote": "channel is the sales channel"},
            "evidence": [], "status": "confirmed", "supersedes": None, "recorded": "2026-12-22",
        },
    ]
    _dump(root / "knowledge" / "records.jsonl", records)
    _dump(root / "project.yaml", {
        "name": "uc", "language": "en",
        "sources": {"orders": {
            "type": "csv", "path": "data/orders.csv",
            "date_columns": ["service_date"], "key": "order_id",
        }},
    })
    _dump(root / "model.yaml", {
        "north_star": "revenue", "measures": {}, "metrics": {}, "dimensions": {},
        "priorities": {}, "comparisons": [],
    })
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    assemble.assemble(root, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": ["channel"], "current": CUR, "base": BASE,
    })
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    src = model["dimensions"]["channel"]["source"]
    assert src.get("kind") == "user_confirmed"
    assert src.get("quote") == "channel is the sales channel"
    assert model["dimensions"]["channel"].get("status") == "confirmed"


def test_unknown_data_source_still_rejected(tmp_path):
    """Unknown table must still fail: blocked run or KeyError — not a silent pass."""
    root = _base_ws(tmp_path, "bad_src")
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["measures"]["revenue_m"]["source"] = "no_such_table"
    _dump(root / "model.yaml", model)
    problems = model_problems(Workspace(root))
    assert any("unknown source" in p for p in problems), problems
    try:
        s = run(Workspace(root), {
            "metric": "revenue", "current": CUR, "base": BASE, "dimensions": ["region"],
        }, write=False)
    except KeyError as e:
        assert "unknown source" in str(e) or "no_such_table" in str(e)
        return
    assert s.get("blocked") is True
    assert _check(s, "workspace_valid")["pass"] is False
