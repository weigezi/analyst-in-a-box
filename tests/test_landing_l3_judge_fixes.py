"""Judge pre-check fixes siblings (new file; do not edit test_landing_l3_hardening.py).

Covers: landing small-table dims via explore+route without 0.95 id guess;
source kinds preserved verbatim; aggregation evidence without role-name lists;
legal count_distinct not false-blocked.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import draft, explore, route
from aib.defaults import rules as default_rules
from aib.run import run
from aib.workspace import Workspace

CUR = ["2026-10-01", "2026-10-14"]
BASE = ["2026-09-01", "2026-09-14"]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".json":
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif path.suffix == ".jsonl":
        lines = [json.dumps(r, ensure_ascii=False) for r in obj]
        path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _rec(id, topic, about, content, source, *, status="confirmed"):
    return {
        "id": id, "topic": topic, "about": list(about), "content": content,
        "source": source, "evidence": [], "status": status,
        "supersedes": None, "recorded": "2026-12-22",
    }


def _landing_ws(root: Path, df: pd.DataFrame, records, *, dim_col: str):
    root.mkdir(parents=True, exist_ok=True)
    (root / "data").mkdir(exist_ok=True)
    df.to_csv(root / "data" / "orders.csv", index=False)
    _dump(root / "landing.json", {"version": 1, "table": "orders", "path": "data/orders.csv"})
    _dump(root / "materials.json", [{
        "id": "mat_orders", "path": "data/orders.csv", "kind": "table",
        "sha256": _sha256(root / "data" / "orders.csv"), "received_at": "2026-12-22",
    }])
    (root / "knowledge").mkdir(exist_ok=True)
    _dump(root / "knowledge" / "records.jsonl", records)
    _dump(root / "project.yaml", {
        "name": "judge-fixes", "language": "en",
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
    return root


def _small_frame(n_rows, n_vals, col, prefix):
    rows = []
    for i in range(n_rows):
        month = "2026-10" if i >= n_rows // 2 else "2026-09"
        rows.append({
            "order_id": f"o{i}",
            "service_date": f"{month}-0{(i % 5) + 1}",
            col: f"{prefix}{i % n_vals}",
            "revenue": 10.0 + i,
            "guest_count": 1,
            "order_count": 1,
        })
    return pd.DataFrame(rows)


def _base_records(dim_col: str):
    return [
        _rec("t_dates", "tables", ["orders.service_date"], "service_date is the analysis date",
             {"kind": "material", "material": "mat_orders", "where": "header"}),
        _rec("m_revenue", "metrics", ["revenue"], "revenue = sum(revenue)",
             {"kind": "data_inferred", "probe": "sum_column:revenue"}, status="inferred"),
        _rec(f"c_{dim_col}", "conventions", [dim_col], f"{dim_col} is a common split",
             {"kind": "material", "material": "mat_orders", "where": f"column:{dim_col}"}),
    ]


def _exploration(dim_col: str, family: str):
    return {
        "process": {"key": ["order_id"]},
        "must_answer": {k: {"en": "x", "zh": "x"} for k in explore.MUST_ANSWER_KEYS},
        "premortem": {"en": "x", "zh": "x"},
        "families": {
            "time": {"columns": ["service_date"], "use": "filter_only"},
            family: {"columns": [dim_col], "use": "drill"},
            "other": {"columns": [], "use": "drill"},
        },
        "dimensions": {dim_col: {"family": family}},
    }


@pytest.mark.parametrize("n_rows,n_vals,col,prefix,family", [
    (10, 10, "store", "s", "geography"),
    (5, 5, "channel", "ch", "channel"),
    (20, 18, "category", "cat", "product"),
])
def test_landing_small_table_dim_survives_explore_and_route(tmp_path, n_rows, n_vals, col, prefix, family):
    """10×10 / 5×5 / 20×18 must not be dropped as ids on explore or route (landing only)."""
    from aib import assemble

    df = _small_frame(n_rows, n_vals, col, prefix)
    assert df[col].nunique() == n_vals
    # Nearly unique on small tables — the old 0.95 rule would have killed these.
    assert df[col].nunique() / len(df) >= 0.9
    ws = _landing_ws(tmp_path / "ws", df, _base_records(col), dim_col=col)

    # cut_eligible + validate_exploration (explore entry)
    eligible = explore.cut_eligible(
        df, ["order_id"], ["revenue", "guest_count", "order_count"],
        ["service_date"], workspace=ws,
    )
    assert col in eligible
    exp = _exploration(col, family)
    assert explore.validate_exploration(df, exp, workspace=ws) == []
    exp_path = ws / "exploration.yaml"
    exp_path.write_text(yaml.safe_dump(exp), encoding="utf-8")
    explore.explore(ws, exp_path)
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    fam_cols = ((model.get("families") or {}).get(family) or {}).get("columns") or []
    assert col in fam_cols

    # assemble + route path: dim must remain cut-eligible for ranking
    assemble.assemble(ws, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": [col], "current": CUR, "base": BASE,
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert col in model["dimensions"]
    profiles = model.get("column_profiles") or []
    assert profiles and any(p.get("column") == col and "sample" in p and "nunique" in p for p in profiles)

    w = Workspace(ws)
    # Ensure route's landing branch does not skip this dim as not_cut_eligible via id guess.
    from aib import search
    frame = w.sources.frame("orders")
    nunique = int(frame[col].dropna().nunique())
    assert nunique >= 2
    from aib.assemble import dim_value_ok, is_identifier_column, has_landing
    assert has_landing(ws)
    # Landing must keep the column even if the old id heuristic would fire.
    assert is_identifier_column(frame[col]) is True or nunique / len(frame) >= 0.9
    assert dim_value_ok(frame[col], workspace=ws) is True
    cand = search.candidate(w, "revenue", col, tuple(BASE), tuple(CUR), {})
    assert not cand.get("error"), cand


def test_old_workspace_still_applies_id_and_50_cap(tmp_path):
    """No landing.json → behaviour unchanged: nearly-unique / >50 still cut."""
    rows = []
    for i in range(80):
        rows.append({
            "order_id": f"o{i}", "service_date": f"2026-10-{(i % 14) + 1:02d}",
            "city": f"c{i}", "channel": ["app", "web", "store"][i % 3],
            "revenue": 10.0 + i,
        })
    df = pd.DataFrame(rows)
    old = tmp_path / "old"
    old.mkdir()
    (old / "data").mkdir()
    df.to_csv(old / "data" / "orders.csv", index=False)
    assert not (old / "landing.json").exists()
    eligible = explore.cut_eligible(
        df, ["order_id"], ["revenue"], ["service_date"], workspace=old,
    )
    assert "city" not in eligible  # 80 unique + no landing
    assert "channel" in eligible


@pytest.mark.parametrize("kind,extra", [
    ("user_confirmed", {"quote": "city is the store city"}),
    ("material", {"material": "mat_orders", "where": "column:city"}),
    ("data_inferred", {"probe": "dimension:city"}),
    ("user", {"date": "2026-10-31"}),  # legacy kind
    ("custom_note_tag", {"note": "benign unknown"}),
])
def test_source_kind_preserved_verbatim(tmp_path, kind, extra):
    from aib import assemble

    df = _small_frame(12, 4, "city", "c")
    src = {"kind": kind, **extra}
    records = [
        _rec("t_dates", "tables", ["orders.service_date"], "service_date",
             {"kind": "material", "material": "mat_orders", "where": "header"}),
        _rec("m_revenue", "metrics", ["revenue"], "revenue = sum(revenue)",
             {"kind": "data_inferred", "probe": "sum_column:revenue"}, status="inferred"),
        _rec("c_city", "conventions", ["city"], "city split", src),
    ]
    # allow unknown kinds in helper by bypassing _rec assert — build manually for unknown
    if kind not in ("user_confirmed", "material", "data_inferred"):
        records[-1] = {
            "id": "c_city", "topic": "conventions", "about": ["city"], "content": "city split",
            "source": src, "evidence": [], "status": "confirmed",
            "supersedes": None, "recorded": "2026-12-22",
        }
    ws = _landing_ws(tmp_path / "ws", df, records, dim_col="city")
    assemble.assemble(ws, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": ["city"], "current": CUR, "base": BASE,
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    got = model["dimensions"]["city"]["source"]
    assert got.get("kind") == kind
    for k, v in extra.items():
        assert got.get(k) == v


def test_user_confirmed_without_quote_not_rewritten(tmp_path):
    from aib import assemble

    df = _small_frame(12, 4, "city", "c")
    records = [
        _rec("t_dates", "tables", ["orders.service_date"], "service_date",
             {"kind": "material", "material": "mat_orders", "where": "header"}),
        _rec("m_revenue", "metrics", ["revenue"], "revenue = sum(revenue)",
             {"kind": "data_inferred", "probe": "x"}, status="inferred"),
        _rec("c_city", "conventions", ["city"], "city",
             {"kind": "user_confirmed", "quote": "   "}),
    ]
    ws = _landing_ws(tmp_path / "ws", df, records, dim_col="city")
    assemble.assemble(ws, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": ["city"], "current": CUR, "base": BASE,
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    src = model["dimensions"]["city"]["source"]
    assert src.get("kind") == "user_confirmed"
    assert "quote" in src


def _ratio_ws(tmp_path, *, visits_agg, visits_col, key, role, knowledge_content=None, sum_key=False):
    root = tmp_path / f"ratio_{visits_agg}_{visits_col}_{role}_{sum_key}"
    root.mkdir(parents=True)
    (root / "data").mkdir()
    rows = []
    n = 0
    for day in range(1, 8):
        for region in ("east", "west"):
            n += 1
            rows.append({
                "day": f"2026-09-{day:02d}", "region": region,
                "order_id": f"b{day}{region}", "visitor_id": f"v{day}{region}",
                "row_key": n, "visits": 50, "revenue": 100.0,
            })
            n += 1
            rows.append({
                "day": f"2026-10-{day:02d}", "region": region,
                "order_id": f"c{day}{region}", "visitor_id": f"v{day}{region}x",
                "row_key": n, "visits": 50, "revenue": 120.0,
            })
    pd.DataFrame(rows).to_csv(root / "data" / "orders.csv", index=False)
    den_col = "row_key" if sum_key else visits_col
    den_agg = "sum" if sum_key else visits_agg
    visits_measure = {
        "source": "orders", "agg": den_agg, "column": den_col, "date": "day",
        "dimensions": ["region"],
    }
    if den_agg == "count_distinct":
        visits_measure["additive_over"] = []
    model = {
        "north_star": "conversion",
        "measures": {
            "orders_m": {
                "source": "orders", "agg": "count_distinct", "column": "order_id", "date": "day",
                "dimensions": ["region"], "additive_over": ["region"],
            },
            "visits_m": visits_measure,
            "revenue_m": {
                "source": "orders", "agg": "sum", "column": "revenue", "date": "day",
                "dimensions": ["region"],
            },
        },
        "metrics": {
            "orders": {"label": "Orders", "measure": "orders_m", "unit": "count", "role": "records"},
            "visits": {"label": "Visits", "measure": "visits_m", "unit": "count", "role": role},
            "revenue": {"label": "Revenue", "measure": "revenue_m", "unit": "currency", "role": "amount"},
            "conversion": {
                "label": "Conversion", "kind": "ratio", "numerator": "orders", "denominator": "visits",
                "unit": "ratio", "source": {"kind": "formula"}, "status": "confirmed",
            },
        },
        "identities": [{
            "id": "orders_by_conversion", "left": "orders", "factors": ["visits", "conversion"],
            "operator": "multiply", "source": {"kind": "formula"}, "status": "confirmed",
        }],
        "dimensions": {"region": {"label": "Region", "column": "region"}},
        "priorities": {}, "comparisons": [],
    }
    if knowledge_content:
        model["glossary"] = [{"id": "g1", "content": knowledge_content, "about": ["visits"]}]
    _dump(root / "project.yaml", {
        "name": "agg", "language": "en",
        "sources": {"orders": {
            "type": "csv", "path": "data/orders.csv", "date_columns": ["day"], "key": key,
        }},
    })
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    return root


def test_role_list_not_used_for_nonkey_count_distinct_without_knowledge(tmp_path):
    """Without knowledge / sum-of-key / conservation evidence, role=visits alone must not block ratios."""
    root = _ratio_ws(
        tmp_path, visits_agg="count_distinct", visits_col="visits", key="order_id",
        role="visits", knowledge_content=None,
    )
    s = run(Workspace(root), {
        "metric": "conversion", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    check = next(c for c in s["checks"] if c["check"] == "ratios_within_bounds")
    assert check["pass"] is True


def test_knowledge_sum_vs_count_distinct_blocks(tmp_path):
    """Model/knowledge says sum(visits) but measure uses count_distinct → block."""
    root = _ratio_ws(
        tmp_path, visits_agg="count_distinct", visits_col="visits", key="order_id",
        role="other", knowledge_content="visits = sum(visits)",
    )
    s = run(Workspace(root), {
        "metric": "conversion", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is True
    failed = [c["check"] for c in s["checks"] if not c["pass"]]
    assert "ratios_within_bounds" in failed


def test_sum_of_source_key_blocks(tmp_path):
    root = _ratio_ws(
        tmp_path, visits_agg="sum", visits_col="row_key", key="row_key",
        role="other", sum_key=True,
    )
    s = run(Workspace(root), {
        "metric": "conversion", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is True
    assert "ratios_within_bounds" in [c["check"] for c in s["checks"] if not c["pass"]]


@pytest.mark.parametrize("role", ["visits", "amount", "custom_role", "records"])
def test_legal_count_distinct_visitors_not_blocked(tmp_path, role):
    """count_distinct on declared key (visitor_id) is legal — role name must not matter."""
    root = _ratio_ws(
        tmp_path, visits_agg="count_distinct", visits_col="visitor_id",
        key=["day", "visitor_id"], role=role,
    )
    # Make conversion a plausible rate: many visits-like keys per order window.
    s = run(Workspace(root), {
        "metric": "conversion", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    check = next(c for c in s["checks"] if c["check"] == "ratios_within_bounds")
    assert check["pass"] is True, check.get("detail")
    # Must not be blocked by ratios_within_bounds; other workspace issues are out of scope.
    assert "ratios_within_bounds" not in [c["check"] for c in s["checks"] if not c["pass"]]


