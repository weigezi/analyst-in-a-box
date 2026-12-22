"""L3 hardening (new standard): explore workspace, small-table dims, date profiles for model,
ratio hints vs aggregation-error blocks, soft source labels, landing recalc.

Neutral fictional retail tables only. No real company names, no answers/scoring files.

Voided prior red-run (old standard) sha256:
23e01b0ea368b3aa3984dee73a65eff601d4583536dbb6a3d60b265a986e537a  (9 failed, 10 passed ×2)
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import draft, explore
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


def _rec(id, topic, about, content, source, *, status="confirmed", evidence=None, supersedes=None):
    return {
        "id": id, "topic": topic, "about": list(about), "content": content,
        "source": source, "evidence": list(evidence or []), "status": status,
        "supersedes": supersedes, "recorded": "2026-12-22",
    }


def _base_records(*, with_city=True):
    rows = [
        _rec("t_dates", "tables", ["orders.booked_date", "orders.service_date"],
             "booked_date and service_date are both common; no default date column",
             {"kind": "material", "material": "mat_orders", "where": "header"},
             evidence=["data/orders.csv"]),
        _rec("m_revenue", "metrics", ["revenue"], "revenue = sum(revenue)",
             {"kind": "data_inferred", "probe": "sum_column:revenue"}, status="inferred"),
        _rec("m_guest", "metrics", ["guest_count"], "guest_count = sum(guest_count)",
             {"kind": "data_inferred", "probe": "sum_column:guest_count"}, status="inferred"),
        _rec("m_orders", "metrics", ["order_count"], "order_count = sum(order_count)",
             {"kind": "data_inferred", "probe": "sum_column:order_count"}, status="inferred"),
        _rec("m_spg", "metrics", ["spend_per_guest"], "spend_per_guest = revenue / guest_count",
             {"kind": "user_confirmed", "quote": "spend per guest is revenue divided by guest count"}),
        _rec("m_aov", "metrics", ["avg_order_value"], "avg_order_value = revenue / order_count",
             {"kind": "user_confirmed", "quote": "average order value is revenue divided by order count"}),
        _rec("c_channel", "conventions", ["channel"], "channel is a common split",
             {"kind": "material", "material": "mat_orders", "where": "column:channel"}),
    ]
    if with_city:
        rows.append(_rec(
            "c_city", "conventions", ["city"], "city is a common business dimension",
            {"kind": "material", "material": "mat_orders", "where": "column:city"},
        ))
    return rows


def _frame_dual(*, n_cities=80, n_rows=800):
    rows = []
    cities = [f"c{i:02d}" for i in range(n_cities)]
    for i in range(n_rows):
        month = "2026-10" if i % 2 == 0 else "2026-09"
        day = 1 + (i % 14)
        rows.append({
            "order_id": f"o{i}",
            "booked_date": f"{month}-{day:02d}",
            "service_date": f"{month}-{min(day + 1, 14):02d}",
            "city": cities[i % n_cities],
            "channel": ["app", "web", "store"][i % 3],
            "revenue": 100.0 + (i % 7) * 10,
            "guest_count": 1 + (i % 4),
            "order_count": 1,
        })
    return pd.DataFrame(rows)


def _landing_ws(root: Path, df: pd.DataFrame, records, *, date_columns=None, landing=True):
    root.mkdir(parents=True, exist_ok=True)
    (root / "data").mkdir(exist_ok=True)
    df.to_csv(root / "data" / "orders.csv", index=False)
    if landing:
        _dump(root / "landing.json", {"version": 1, "table": "orders", "path": "data/orders.csv"})
    _dump(root / "materials.json", [{
        "id": "mat_orders", "path": "data/orders.csv", "kind": "table",
        "sha256": _sha256(root / "data" / "orders.csv"), "received_at": "2026-12-22",
    }])
    (root / "knowledge").mkdir(exist_ok=True)
    _dump(root / "knowledge" / "records.jsonl", records)
    dates = date_columns if date_columns is not None else ["booked_date", "service_date"]
    _dump(root / "project.yaml", {
        "name": "landing-hardening", "language": "en",
        "sources": {"orders": {
            "type": "csv", "path": "data/orders.csv",
            "date_columns": list(dates), "key": "order_id",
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


def _minimal_exploration():
    return {
        "process": {"key": ["order_id"]},
        "must_answer": {k: {"en": "x", "zh": "x"} for k in explore.MUST_ANSWER_KEYS},
        "premortem": {"en": "x", "zh": "x"},
        "families": {
            "time": {"columns": ["service_date", "booked_date"], "use": "filter_only"},
            "geography": {"columns": ["city"], "use": "drill"},
            "channel": {"columns": ["channel"], "use": "drill"},
            "other": {"columns": [], "use": "drill"},
        },
        "dimensions": {"city": {"family": "geography"}, "channel": {"family": "channel"}},
    }


def test_explore_landing_keeps_city80_old_workspace_cuts(tmp_path):
    df = _frame_dual(n_cities=80, n_rows=800)
    assert df["city"].nunique() > draft.MAX_DIM_VALUES
    ws = _landing_ws(tmp_path / "landing", df, _base_records())
    exp = _minimal_exploration()
    exp_path = ws / "exploration.yaml"
    exp_path.write_text(yaml.safe_dump(exp), encoding="utf-8")

    eligible = explore.cut_eligible(
        df, ["order_id"], ["revenue", "guest_count", "order_count"],
        ["booked_date", "service_date"], workspace=ws,
    )
    assert "city" in eligible
    assert explore.validate_exploration(df, exp, workspace=ws) == []
    explore.explore(ws, exp_path)
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "city" in ((model.get("families") or {}).get("geography") or {}).get("columns", [])

    old = tmp_path / "old"
    old.mkdir()
    (old / "data").mkdir()
    df.to_csv(old / "data" / "orders.csv", index=False)
    eligible_old = explore.cut_eligible(
        df, ["order_id"], ["revenue", "guest_count", "order_count"],
        ["booked_date", "service_date"], workspace=old,
    )
    assert "city" not in eligible_old
    assert "channel" in eligible_old


@pytest.mark.parametrize("n_rows,n_vals,col,prefix", [
    (10, 10, "store", "s"),
    (5, 5, "channel", "ch"),
    (20, 18, "category", "cat"),
])
def test_small_table_declared_dims_kept_and_profiles_emitted(tmp_path, n_rows, n_vals, col, prefix):
    from aib import assemble

    rows = []
    for i in range(n_rows):
        month = "2026-10" if i >= n_rows // 2 else "2026-09"
        rows.append({
            "order_id": f"o{i}",
            "booked_date": f"{month}-0{(i % 5) + 1}",
            "service_date": f"{month}-0{(i % 5) + 1}",
            col: f"{prefix}{i % n_vals}",
            "revenue": 10.0 + i,
            "guest_count": 1,
            "order_count": 1,
        })
    df = pd.DataFrame(rows)
    records = _base_records(with_city=False)
    records.append(_rec(
        f"c_{col}", "conventions", [col], f"{col} is a common split",
        {"kind": "material", "material": "mat_orders", "where": f"column:{col}"},
    ))
    ws = _landing_ws(tmp_path / "ws", df, records)
    out = assemble.assemble(ws, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": [col], "current": CUR, "base": BASE,
    })
    assert out.get("ok") is True
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert col in model["dimensions"]
    profiles = out.get("column_profiles") or model.get("column_profiles") or []
    assert profiles, "assemble must hand column profiles to the model"
    row = next(p for p in profiles if p.get("column") == col)
    assert "nunique" in row and "sample" in row
    assert "is_identifier" not in row or row.get("decided_by") == "model"


def test_declared_source_key_not_assembled_as_dimension(tmp_path):
    from aib import assemble

    df = _frame_dual(n_cities=8, n_rows=200)
    ws = _landing_ws(tmp_path / "ws", df, _base_records())
    assemble.assemble(ws, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": ["city", "order_id"], "current": CUR, "base": BASE,
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "order_id" not in model.get("dimensions", {})
    assert "city" in model["dimensions"]


def test_missing_date_raises_assemble_error(tmp_path):
    from aib import assemble

    ws = _landing_ws(tmp_path / "ws", _frame_dual(n_cities=4, n_rows=40), _base_records())
    with pytest.raises(assemble.AssembleError) as ei:
        assemble.assemble(ws, {
            "table": "orders", "date": "no_such_date", "metric": "revenue",
            "dimensions": ["channel"], "current": CUR, "base": BASE,
        })
    assert ei.value.status == "failed"
    assert "no_such_date" in str(ei.value)


def test_date_about_ids_not_stuffed_profiles_handed_to_model(tmp_path):
    from aib import assemble

    rows = []
    for i in range(40):
        month = "2026-10" if i % 2 == 0 else "2026-09"
        day = 1 + (i % 14)
        rows.append({
            "order_id": f"o{i}",
            "numeric_id": 100001 + i,
            "code_hyphen": f"2026-01-A{i % 9}",
            "serial_no": i + 1,
            "city": f"c{i % 8}",
            "booked_date": f"{month}-{day:02d}",
            "service_date": f"{month}-{min(day + 1, 14):02d}",
            "revenue": 10.0 + i,
            "guest_count": 1,
            "order_count": 1,
        })
    df = pd.DataFrame(rows)
    records = [
        _rec(
            "t_messy", "tables",
            ["orders.order_id", "orders.numeric_id", "orders.code_hyphen", "orders.serial_no",
             "orders.city", "orders.booked_date", "orders.service_date"],
            "table columns listed for the model; dates are for the model to pick",
            {"kind": "material", "material": "mat_orders", "where": "header"},
            evidence=["data/orders.csv"],
        ),
        *_base_records(with_city=True)[1:],
    ]
    ws = _landing_ws(tmp_path / "ws", df, records, date_columns=[])
    out = assemble.assemble(ws, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": ["city"], "current": CUR, "base": BASE,
    })
    assert out.get("ok") is True
    project = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8"))
    date_cols = project["sources"]["orders"].get("date_columns") or []
    for bad in ("order_id", "numeric_id", "code_hyphen", "serial_no", "city"):
        assert bad not in date_cols
    assert out.get("date") == "service_date"
    profiles = out.get("column_profiles") or []
    assert profiles
    by_col = {p["column"]: p for p in profiles}
    assert "sample" in by_col["booked_date"] and "nunique" in by_col["booked_date"]
    assert "sample" in by_col["order_id"]
    assert out.get("date_columns_decided_by") != "about_scan"
    assert out.get("date_columns_decided_by") in (None, "question", "project", "model")


def _sum_ratio_ws(tmp_path, *, name, cur_num, cur_den, num_col="order_count", den_col="guest_count",
                  proportion=None):
    root = tmp_path / f"sum_{name}_{proportion}"
    root.mkdir(parents=True)
    (root / "data").mkdir()
    rows = []
    for day in range(1, 15):
        rows.append({"day": f"2026-09-{day:02d}", "region": "east",
                     num_col: 100 / 14, den_col: 100 / 14, "revenue": 100.0})
        rows.append({"day": f"2026-10-{day:02d}", "region": "east",
                     num_col: cur_num / 14, den_col: cur_den / 14, "revenue": 120.0})
    pd.DataFrame(rows).to_csv(root / "data" / "orders.csv", index=False)
    metric = {
        "label": name, "kind": "ratio", "numerator": "orders", "denominator": "guests",
        "unit": "ratio", "source": {"kind": "formula"}, "status": "confirmed",
    }
    if proportion is not None:
        metric["proportion"] = proportion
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
            name: metric,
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


def _agg_error_ratio_ws(tmp_path):
    """Denominator visits volume wrongly uses count_distinct — independent aggregation-error evidence."""
    root = tmp_path / "agg_err"
    root.mkdir(parents=True)
    (root / "data").mkdir()
    rows = []
    for day in range(1, 8):
        for region in ("east", "west"):
            rows.append({
                "day": f"2026-09-{day:02d}", "region": region,
                "order_id": f"b{day}{region}", "visits": 50, "revenue": 100.0,
            })
            rows.append({
                "day": f"2026-10-{day:02d}", "region": region,
                "order_id": f"c{day}{region}", "visits": 50, "revenue": 120.0,
            })
    pd.DataFrame(rows).to_csv(root / "data" / "orders.csv", index=False)
    model = {
        "north_star": "conversion",
        "measures": {
            "orders_m": {
                "source": "orders", "agg": "count_distinct", "column": "order_id", "date": "day",
                "dimensions": ["region"], "additive_over": ["region"],
            },
            "visits_m": {
                "source": "orders", "agg": "count_distinct", "column": "visits", "date": "day",
                "dimensions": ["region"],
            },
            "revenue_m": {
                "source": "orders", "agg": "sum", "column": "revenue", "date": "day",
                "dimensions": ["region"],
            },
        },
        "metrics": {
            "orders": {"label": "Orders", "measure": "orders_m", "unit": "count", "role": "records"},
            "visits": {"label": "Visits", "measure": "visits_m", "unit": "count", "role": "visits"},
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
    _dump(root / "project.yaml", {
        "name": "agg-err", "language": "en",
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


@pytest.mark.parametrize("proportion", [None, True, False])
def test_legal_count_count_over_one_hint_not_block(tmp_path, proportion):
    root, name = _sum_ratio_ws(
        tmp_path, name="orders_per_guest", cur_num=250, cur_den=100, proportion=proportion,
    )
    s = run(Workspace(root), {
        "metric": name, "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is not True
    check = next(c for c in s["checks"] if c["check"] == "ratios_within_bounds")
    assert check["pass"] is True
    assert s["qualify"]["total_cur"] == pytest.approx(2.5, rel=1e-6)


def test_legal_amount_count_over_one_hint_not_block(tmp_path):
    root, _ = _sum_ratio_ws(tmp_path, name="probe", cur_num=100, cur_den=100, proportion=None)
    s = run(Workspace(root), {
        "metric": "aov", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is not True
    check = next(c for c in s["checks"] if c["check"] == "ratios_within_bounds")
    assert check["pass"] is True
    assert s["qualify"]["total_cur"] > 1.0


def test_aggregation_error_on_denominator_hints_not_blocked(tmp_path):
    """Role-only visits count_distinct: ratios_within_bounds passes; conversion >100% is hint-only.

    Fixture data unchanged. Other checks (workspace_valid / segments) may still fail for
    unrelated reasons; this test locks the ratios path only.
    """
    root = _agg_error_ratio_ws(tmp_path)
    s = run(Workspace(root), {
        "metric": "conversion", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    check = next(c for c in s["checks"] if c["check"] == "ratios_within_bounds")
    assert check["pass"] is True
    assert "ratios_within_bounds" not in [c["check"] for c in s["checks"] if not c["pass"]]
    # Ratio above 100% appears only as a hint.
    hints = [
        n for n in (s.get("notes") or [])
        if isinstance(n, dict) and n.get("ratio_hint") == "conversion"
    ]
    assert hints, s.get("notes")
    detail = hints[0].get("detail", "")
    assert "100%" in detail or "1400" in detail


def test_count_count_guess_is_gone(tmp_path):
    from aib.run import _is_proportion_ratio

    root, name = _sum_ratio_ws(tmp_path, name="opg", cur_num=300, cur_den=100)
    ws = Workspace(root)
    assert _is_proportion_ratio(ws, name) is False


def test_priorities_data_inferred_status_inferred(tmp_path):
    from aib import assemble

    ws = _landing_ws(tmp_path / "ws", _frame_dual(n_cities=4, n_rows=40), _base_records())
    assemble.assemble(ws, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": ["channel"], "current": CUR, "base": BASE,
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    pr = model["priorities"]["revenue"]
    assert pr["source"]["kind"] == "data_inferred"
    assert pr["status"] == "inferred"


def test_unknown_source_kind_does_not_block(tmp_path):
    from aib import validate

    root, name = _sum_ratio_ws(tmp_path, name="meta_ok", cur_num=80, cur_den=100)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["metrics"][name]["source"] = {"kind": "custom_note_tag", "note": "benign"}
    model["metrics"][name]["status"] = "confirmed"
    model["priorities"] = {
        name: {
            "order": ["region"], "mode": "drill",
            "source": {"kind": "custom_note_tag"}, "status": "confirmed",
        }
    }
    _dump(root / "model.yaml", model)
    problems = validate.model_problems(Workspace(root))
    assert not any("needs source.kind" in p for p in problems)
    s = run(Workspace(root), {
        "metric": name, "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert next(c for c in s["checks"] if c["check"] == "workspace_valid")["pass"] is True
    assert s.get("blocked") is not True


def test_landing_only_writes_sources_used_recalc_no_intake_gate(tmp_path):
    from aib import assemble
    from aib.workspace import is_new_route

    ws = _landing_ws(tmp_path / "ws", _frame_dual(n_cities=4, n_rows=120), _base_records())
    assert (ws / "landing.json").is_file()
    assert not (ws / "new_route.json").exists()
    assert not (ws / "intake.json").exists()
    assert is_new_route(ws) is True
    assemble.assemble(ws, {
        "table": "orders", "date": "service_date", "metric": "revenue",
        "dimensions": ["channel"], "current": CUR, "base": BASE,
    })
    out = tmp_path / "run"
    s = run(Workspace(ws), {
        "metric": "revenue", "current": CUR, "base": BASE, "dimensions": ["channel"],
    }, write=True, out_dir=out)
    rec = json.loads((out / "record.json").read_text(encoding="utf-8"))
    assert "sources_used" in rec and "recalc" in rec
    assert "needs_answers" not in rec
    assert s.get("card", {}).get("state") == "absent"


def test_old_workspace_omits_recalc_keys(tmp_path):
    root, _ = _sum_ratio_ws(tmp_path, name="old_plain", cur_num=50, cur_den=100)
    from aib.workspace import is_new_route
    assert is_new_route(root) is False
    out = tmp_path / "run_old"
    run(Workspace(root), {
        "metric": "revenue", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=True, out_dir=out)
    rec = json.loads((out / "record.json").read_text(encoding="utf-8"))
    assert "sources_used" not in rec
    assert "recalc" not in rec
