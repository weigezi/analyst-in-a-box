"""Chef L3 ratio controls (new file). Do not edit test_landing_l3_hardening.py.

Controls:
- legal AOV / per-guest ratios above 1 → hint only, not blocked
- sum of declared source key → ratios_within_bounds blocks
- runtime segment-vs-total non-conservation → segments_add_up_to_total blocks
  (existing _reconcile; not a new name-based rule inside ratios_within_bounds)
- blank-quote user_confirmed stays verbatim and does not fail assemble / self-check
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


def _sum_ratio_ws(tmp_path, *, name, cur_num, cur_den, num_col="order_count", den_col="guest_count"):
    root = tmp_path / f"sum_{name}"
    root.mkdir(parents=True)
    (root / "data").mkdir()
    rows = []
    for day in range(1, 15):
        rows.append({"day": f"2026-09-{day:02d}", "region": "east",
                     num_col: 100 / 14, den_col: 100 / 14, "revenue": 100.0})
        rows.append({"day": f"2026-10-{day:02d}", "region": "east",
                     num_col: cur_num / 14, den_col: cur_den / 14, "revenue": 120.0})
    pd.DataFrame(rows).to_csv(root / "data" / "orders.csv", index=False)
    model = {
        "north_star": name,
        "measures": {
            "orders_m": {"source": "orders", "agg": "sum", "column": num_col, "date": "day",
                         "dimensions": ["region"]},
            "guests_m": {"source": "orders", "agg": "sum", "column": den_col, "date": "day",
                         "dimensions": ["region"]},
            "revenue_m": {"source": "orders", "agg": "sum", "column": "revenue", "date": "day",
                          "dimensions": ["region"]},
        },
        "metrics": {
            "orders": {"label": "Orders", "measure": "orders_m", "unit": "count"},
            "guests": {"label": "Guests", "measure": "guests_m", "unit": "count"},
            "revenue": {"label": "Revenue", "measure": "revenue_m", "unit": "currency"},
            name: {
                "label": name, "kind": "ratio", "numerator": "orders", "denominator": "guests",
                "unit": "ratio", "source": {"kind": "formula"}, "status": "confirmed",
            },
            "aov": {
                "label": "AOV", "kind": "ratio", "numerator": "revenue", "denominator": "orders",
                "unit": "currency", "source": {"kind": "formula"}, "status": "confirmed",
            },
        },
        "dimensions": {"region": {"label": "Region", "column": "region"}},
        "priorities": {}, "comparisons": [], "identities": [],
    }
    _dump(root / "project.yaml", {
        "name": "ratio-ws", "language": "en",
        "sources": {"orders": {"type": "csv", "path": "data/orders.csv", "date_columns": ["day"]}},
    })
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    return root, name


def test_aov_above_one_hint_not_block(tmp_path):
    """人均客单价 / AOV can exceed 1 — ratios_within_bounds passes; note may hint."""
    root, _ = _sum_ratio_ws(tmp_path, name="probe", cur_num=100, cur_den=100)
    s = run(Workspace(root), {
        "metric": "aov", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is not True
    check = next(c for c in s["checks"] if c["check"] == "ratios_within_bounds")
    assert check["pass"] is True
    assert s["qualify"]["total_cur"] > 1.0
    # Over-1 is hint-only when present
    hints = [n for n in (s.get("notes") or []) if isinstance(n, dict) and n.get("ratio_hint") == "aov"]
    assert hints  # hint recorded
    assert "ratios_within_bounds" not in [c["check"] for c in s["checks"] if not c["pass"]]


def test_orders_per_guest_above_one_hint_not_block(tmp_path):
    root, name = _sum_ratio_ws(tmp_path, name="orders_per_guest", cur_num=250, cur_den=100)
    s = run(Workspace(root), {
        "metric": name, "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is not True
    check = next(c for c in s["checks"] if c["check"] == "ratios_within_bounds")
    assert check["pass"] is True
    assert s["qualify"]["total_cur"] == pytest.approx(2.5, rel=1e-6)


def test_sum_of_declared_source_key_blocks_via_ratios(tmp_path):
    """Summing a declared source key is independent aggregation-error evidence."""
    from tests.test_landing_l3_judge_fixes import _ratio_ws

    root = _ratio_ws(
        tmp_path, visits_agg="sum", visits_col="row_key", key="row_key",
        role="other", sum_key=True,
    )
    s = run(Workspace(root), {
        "metric": "conversion", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is True
    failed = [c["check"] for c in s["checks"] if not c["pass"]]
    assert "ratios_within_bounds" in failed
    detail = next(c["detail"] for c in s["checks"] if c["check"] == "ratios_within_bounds")
    assert "aggregat" in detail.lower() or "编号" in detail or "source key" in detail.lower() or "sum" in detail.lower()


def test_runtime_segments_not_conserved_blocks(tmp_path):
    """加总不守恒: existing segments_add_up_to_total (_reconcile) — blank dim values leave rows out of groups."""
    root = tmp_path / "nonconserve"
    root.mkdir()
    (root / "data").mkdir()
    rows = []
    for day in range(1, 15):
        # Two regions with amounts; plus rows with blank region that still contribute to total.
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
            "revenue": {"label": "Revenue", "measure": "revenue_m", "unit": "currency",
                        "source": {"kind": "formula"}, "status": "confirmed"},
        },
        "dimensions": {"region": {"label": "Region", "column": "region"}},
        "priorities": {}, "comparisons": [], "identities": [],
    }
    _dump(root / "project.yaml", {
        "name": "nc", "language": "en",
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
    failed = [c["check"] for c in s["checks"] if not c["pass"]]
    assert "segments_add_up_to_total" in failed
    # Document: ratios_within_bounds is NOT the carrier for this evidence.
    # Runtime conservation lives in segments_add_up_to_total via _reconcile.


def test_blank_quote_user_confirmed_visible_and_does_not_block(tmp_path):
    from aib import assemble

    root = tmp_path / "ws"
    root.mkdir()
    (root / "data").mkdir()
    (root / "knowledge").mkdir()
    rows = []
    for i in range(40):
        month = "2026-10" if i % 2 == 0 else "2026-09"
        rows.append({
            "order_id": f"o{i}", "service_date": f"{month}-0{(i % 5) + 1}",
            "channel": ["app", "web", "store"][i % 3], "revenue": 10.0 + i,
            "guest_count": 1, "order_count": 1,
        })
    pd.DataFrame(rows).to_csv(root / "data" / "orders.csv", index=False)
    _dump(root / "landing.json", {"version": 1, "table": "orders"})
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
            "source": {"kind": "user_confirmed", "quote": "   "},
            "evidence": [], "status": "confirmed", "supersedes": None, "recorded": "2026-12-22",
        },
    ]
    _dump(root / "knowledge" / "records.jsonl", records)
    _dump(root / "project.yaml", {
        "name": "q", "language": "en",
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
    out = assemble.assemble(root, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": ["channel"], "current": CUR, "base": BASE,
    })
    assert out.get("ok") is True
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    src = model["dimensions"]["channel"]["source"]
    assert src.get("kind") == "user_confirmed"
    # Visible: quote present but blank / whitespace only — no demotion.
    assert "quote" in src
    assert not str(src.get("quote") or "").strip()
    s = run(Workspace(root), {
        "metric": "revenue", "current": CUR, "base": BASE, "dimensions": ["channel"],
    }, write=False)
    assert next(c for c in s["checks"] if c["check"] == "workspace_valid")["pass"] is True
    assert s.get("blocked") is not True
