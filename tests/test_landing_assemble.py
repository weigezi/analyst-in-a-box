"""L3: assemble run config from landing.json + knowledge/records.jsonl; drop 50-cap for landing.

Neutral fictional wide tables only. No answers files, no scoring fixtures.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, draft, explore, route
from aib.defaults import rules as default_rules
from aib.run import run
from aib.workspace import Workspace

CUR = ["2026-10-01", "2026-10-14"]
BASE = ["2026-09-01", "2026-09-14"]
TOPICS = {
    "tables", "relations", "metrics", "conventions", "sql-patterns",
    "pitfalls", "glossary", "open-questions",
}
SOURCE_KINDS = {"user_confirmed", "material", "data_inferred"}
STATUSES = {"confirmed", "inferred", "open"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _invoke(capsys, *argv):
    try:
        rc = cli.main(list(argv))
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1
    cap = capsys.readouterr()
    payload = None
    if cap.out.strip():
        try:
            payload = json.loads(cap.out)
        except json.JSONDecodeError:
            payload = cap.out
    return rc, payload, cap.err


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".json":
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif path.suffix == ".jsonl":
        lines = [json.dumps(r, ensure_ascii=False) for r in obj]
        path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _rec(
    *,
    id: str,
    topic: str,
    about: list,
    content: str,
    source: dict,
    evidence: list | None = None,
    status: str = "confirmed",
    supersedes=None,
    recorded: str = "2026-12-22",
) -> dict:
    assert topic in TOPICS
    assert source.get("kind") in SOURCE_KINDS
    assert status in STATUSES
    return {
        "id": id,
        "topic": topic,
        "about": list(about),
        "content": content,
        "source": source,
        "evidence": list(evidence or []),
        "status": status,
        "supersedes": supersedes,
        "recorded": recorded,
    }


def _dual_date_frame(n_cities: int = 80, n_rows: int = 600, seed: int = 1) -> pd.DataFrame:
    rng = pd.Series(range(n_rows))
    cities = [f"c{i:02d}" for i in range(n_cities)]
    channels = ["app", "web", "store"]
    rows = []
    for i in range(n_rows):
        month = "2026-10" if i % 2 == 0 else "2026-09"
        day = 1 + (i % 14)
        city = cities[i % n_cities]
        ch = channels[i % 3]
        revenue = 100.0 + (i % 7) * 10 + (5 if city == "c00" and month == "2026-10" else 0)
        guests = 1 + (i % 4)
        rows.append({
            "order_id": f"o{i}",
            "booked_date": f"{month}-{day:02d}",
            "service_date": f"{month}-{min(day + 1, 14):02d}",
            "city": city,
            "channel": ch,
            "revenue": revenue,
            "guest_count": guests,
            "order_count": 1,
        })
    return pd.DataFrame(rows)


def _wide34_frame(n_rows: int = 5000, seed: int = 2) -> pd.DataFrame:
    """34 business dims + dual dates + amounts + one >50 city + order_id key."""
    cities = [f"city{i:02d}" for i in range(80)]
    dim_names = [f"d{i:02d}" for i in range(32)]
    rows = []
    for i in range(n_rows):
        month = "2026-10" if (i // 200) % 2 == 0 else "2026-09"
        day = 1 + (i % 14)
        row = {
            "order_id": f"oid{i}",
            "booked_date": f"{month}-{day:02d}",
            "service_date": f"{month}-{min(day + 1, 14):02d}",
            "city": cities[i % 80],
            "revenue": 50.0 + (i % 9),
            "guest_count": 1 + (i % 3),
            "order_count": 1,
        }
        for di, name in enumerate(dim_names):
            row[name] = f"{name}_v{(i + di) % 4}"
        rows.append(row)
    return pd.DataFrame(rows)


def _landing_ws(
    root: Path,
    df: pd.DataFrame,
    records: list,
    *,
    materials=None,
    landing=None,
    date_columns=("booked_date", "service_date"),
    key="order_id",
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "data").mkdir(exist_ok=True)
    df.to_csv(root / "data" / "orders.csv", index=False)
    _dump(root / "landing.json", landing if landing is not None else {
        "version": 1,
        "table": "orders",
        "path": "data/orders.csv",
    })
    if materials is None:
        materials = [{
            "id": "mat_orders",
            "path": "data/orders.csv",
            "kind": "table",
            "sha256": _sha256(root / "data" / "orders.csv"),
            "received_at": "2026-12-22",
        }]
    _dump(root / "materials.json", materials)
    know = root / "knowledge"
    know.mkdir(exist_ok=True)
    _dump(know / "records.jsonl", records)
    # Minimal stubs so Workspace can load before assemble overwrites.
    _dump(root / "project.yaml", {
        "name": "landing-test",
        "language": "en",
        "sources": {
            "orders": {
                "type": "csv",
                "path": "data/orders.csv",
                "date_columns": list(date_columns),
                "key": key,
            }
        },
    })
    _dump(root / "model.yaml", {
        "north_star": "revenue",
        "measures": {},
        "metrics": {},
        "dimensions": {},
        "priorities": {},
        "comparisons": [],
    })
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    return root


def _base_records(*, default_date=None, city_dim=True) -> list:
    date_about = ["orders.booked_date", "orders.service_date"]
    content = "booked_date and service_date are both common; no default date column"
    if default_date:
        content = f"default date column is {default_date}"
    out = [
        _rec(
            id="t_dates",
            topic="tables",
            about=date_about,
            content=content,
            source={"kind": "material", "material": "mat_orders", "where": "header"},
            evidence=["data/orders.csv"],
            status="confirmed",
        ),
        _rec(
            id="m_revenue",
            topic="metrics",
            about=["revenue"],
            content="revenue = sum(revenue)",
            source={"kind": "data_inferred", "probe": "sum_column:revenue"},
            evidence=["data/orders.csv"],
            status="inferred",
        ),
        _rec(
            id="m_guest",
            topic="metrics",
            about=["guest_count"],
            content="guest_count = sum(guest_count)",
            source={"kind": "data_inferred", "probe": "sum_column:guest_count"},
            evidence=["data/orders.csv"],
            status="inferred",
        ),
        _rec(
            id="m_orders",
            topic="metrics",
            about=["order_count"],
            content="order_count = sum(order_count)",
            source={"kind": "data_inferred", "probe": "sum_column:order_count"},
            evidence=["data/orders.csv"],
            status="inferred",
        ),
        _rec(
            id="m_spg",
            topic="metrics",
            about=["spend_per_guest"],
            content="spend_per_guest = revenue / guest_count",
            source={
                "kind": "user_confirmed",
                "quote": "spend per guest is revenue divided by guest count",
            },
            evidence=["data/orders.csv"],
            status="confirmed",
        ),
        _rec(
            id="m_aov",
            topic="metrics",
            about=["avg_order_value"],
            content="avg_order_value = revenue / order_count",
            source={
                "kind": "user_confirmed",
                "quote": "average order value is revenue divided by order count",
            },
            evidence=["data/orders.csv"],
            status="confirmed",
        ),
        _rec(
            id="c_channel",
            topic="conventions",
            about=["channel"],
            content="channel is a common split dimension",
            source={"kind": "material", "material": "mat_orders", "where": "column:channel"},
            evidence=["data/orders.csv"],
            status="confirmed",
        ),
    ]
    if city_dim:
        out.append(_rec(
            id="c_city",
            topic="conventions",
            about=["city"],
            content="city is a common business dimension even with many values",
            source={"kind": "material", "material": "mat_orders", "where": "column:city"},
            evidence=["data/orders.csv"],
            status="confirmed",
        ))
    if default_date:
        out.append(_rec(
            id="t_default_date",
            topic="conventions",
            about=[f"orders.{default_date}"],
            content=f"use {default_date} as the default analysis date",
            source={"kind": "user_confirmed", "quote": f"analyse by {default_date}"},
            evidence=["data/orders.csv"],
            status="confirmed",
        ))
    return out


# ---------------------------------------------------------------------------
# Positive
# ---------------------------------------------------------------------------


def test_assemble_binds_specified_service_date(tmp_path, capsys):
    from aib import assemble

    ws = _landing_ws(tmp_path / "ws", _dual_date_frame(), _base_records())
    question = {
        "table": "orders",
        "date": "service_date",
        "metric": "revenue",
        "dimensions": ["city", "channel"],
        "current": CUR,
        "base": BASE,
    }
    out = assemble.assemble(ws, question)
    assert out.get("status") in ("ok", "assembled", True) or out.get("ok") is True
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    dates = {m.get("date") for m in (model.get("measures") or {}).values() if isinstance(m, dict)}
    assert "service_date" in dates
    assert "booked_date" not in dates or all(
        m.get("date") == "service_date" for m in model["measures"].values() if m.get("date")
    )
    rc, payload, err = _invoke(
        capsys, "assemble", "--workspace", str(ws), "--json", json.dumps(question),
    )
    assert rc == 0, err
    assert isinstance(payload, dict)
    assert payload.get("ok") is True or payload.get("status") in ("ok", "assembled")


def test_assemble_derived_ratios_are_separate(tmp_path):
    from aib import assemble

    ws = _landing_ws(tmp_path / "ws", _dual_date_frame(n_cities=8, n_rows=200), _base_records())
    question = {
        "table": "orders",
        "date": "service_date",
        "metric": "spend_per_guest",
        "dimensions": ["channel"],
        "current": CUR,
        "base": BASE,
    }
    out = assemble.assemble(ws, question)
    assert out.get("ok") is True or out.get("status") in ("ok", "assembled")
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    metrics = model["metrics"]
    assert metrics["spend_per_guest"]["kind"] == "ratio"
    assert metrics["spend_per_guest"]["numerator"] == "revenue"
    assert metrics["spend_per_guest"]["denominator"] == "guest_count"
    assert metrics["avg_order_value"]["kind"] == "ratio"
    assert metrics["avg_order_value"]["numerator"] == "revenue"
    assert metrics["avg_order_value"]["denominator"] == "order_count"
    # Run both ratios; values must differ (guest_count != order_count in the planted data).
    rec_spg = run(Workspace(ws), {
        "metric": "spend_per_guest", "current": CUR, "base": BASE, "dimensions": ["channel"],
    }, write=False)
    rec_aov = run(Workspace(ws), {
        "metric": "avg_order_value", "current": CUR, "base": BASE, "dimensions": ["channel"],
    }, write=False)
    assert rec_spg["qualify"]["total_cur"] != rec_aov["qualify"]["total_cur"]
    assert rec_spg["qualify"]["total_base"] != rec_aov["qualify"]["total_base"]


def test_landing_keeps_city_with_80_values(tmp_path):
    from aib import assemble

    df = _dual_date_frame(n_cities=80, n_rows=800)
    assert df["city"].nunique() == 80
    assert df["city"].nunique() > draft.MAX_DIM_VALUES
    ws = _landing_ws(tmp_path / "ws", df, _base_records())
    assemble.assemble(ws, {
        "table": "orders",
        "date": "service_date",
        "metric": "revenue",
        "dimensions": ["city", "channel"],
        "current": CUR,
        "base": BASE,
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "city" in model["dimensions"]
    assert "city" in (model["measures"]["revenue_m"]["dimensions"] or [])
    # Execution / selection paths must not drop city for nunique > 50.
    w = Workspace(ws)
    frame = w.sources.frame("orders")
    eligible = assemble.cut_eligible(frame, key_cols=["order_id"],
                                     measure_cols=["revenue", "guest_count", "order_count"],
                                     date_cols=["booked_date", "service_date"],
                                     workspace=ws)
    assert "city" in eligible
    # route outside-scan style eligibility for landing must keep city
    assert assemble.dim_value_ok(frame["city"], workspace=ws) is True


def test_wide34_common_dims_run_under_60s(tmp_path):
    from aib import assemble

    df = _wide34_frame(5000)
    assert sum(1 for c in df.columns if c.startswith("d")) == 32
    assert df["city"].nunique() > draft.MAX_DIM_VALUES
    common = ["city", "d00", "d01"]
    records = _base_records()
    for d in common:
        if d == "city":
            continue
        records.append(_rec(
            id=f"c_{d}",
            topic="conventions",
            about=[d],
            content=f"{d} is a common split for this question",
            source={"kind": "material", "material": "mat_orders", "where": f"column:{d}"},
            evidence=["data/orders.csv"],
        ))
    ws = _landing_ws(tmp_path / "ws", df, records)
    assemble.assemble(ws, {
        "table": "orders",
        "date": "service_date",
        "metric": "revenue",
        "dimensions": common,
        "current": CUR,
        "base": BASE,
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    # Only common dims hang on the measure — not all 34.
    mdims = model["measures"]["revenue_m"]["dimensions"]
    assert set(mdims) == set(common)
    assert len(mdims) < 10
    t0 = time.perf_counter()
    out_dir = tmp_path / "run"
    rec = run(Workspace(ws), {
        "metric": "revenue", "current": CUR, "base": BASE, "dimensions": common,
    }, write=True, out_dir=out_dir)
    elapsed = time.perf_counter() - t0
    assert elapsed < 60.0, f"wide34 run took {elapsed:.1f}s"
    assert (out_dir / "record.json").is_file()
    assert rec.get("qualify") and rec["qualify"].get("total_cur") is not None
    assert (out_dir / "report.en.md").is_file() or (out_dir / "report.zh.md").is_file()


# ---------------------------------------------------------------------------
# Negative
# ---------------------------------------------------------------------------


def test_dual_date_without_choice_needs_clarification(tmp_path, capsys):
    from aib import assemble

    ws = _landing_ws(tmp_path / "ws", _dual_date_frame(n_cities=8, n_rows=120), _base_records())
    question = {
        "table": "orders",
        # no date
        "metric": "revenue",
        "dimensions": ["channel"],
        "current": CUR,
        "base": BASE,
    }
    out = assemble.assemble(ws, question)
    assert out.get("ok") is not True
    assert out.get("status") in ("needs_clarification", "needs_date", "failed", "error")
    assert "date" in json.dumps(out).lower() or "clarif" in json.dumps(out).lower()
    # Must not silently bind a date in measures.
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    measures = model.get("measures") or {}
    assert not measures or all(not m.get("date") for m in measures.values() if isinstance(m, dict))
    rc, payload, err = _invoke(
        capsys, "assemble", "--workspace", str(ws), "--json", json.dumps(question),
    )
    assert rc != 0
    assert isinstance(payload, dict)
    assert payload.get("ok") is not True


def test_order_id_still_excluded_without_50_cap(tmp_path):
    from aib import assemble

    df = _dual_date_frame(n_cities=80, n_rows=400)
    assert df["order_id"].nunique() == len(df)
    ws = _landing_ws(tmp_path / "ws", df, _base_records())
    assemble.assemble(ws, {
        "table": "orders",
        "date": "service_date",
        "metric": "revenue",
        "dimensions": ["city", "order_id"],  # ask for id; must still drop it
        "current": CUR,
        "base": BASE,
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "order_id" not in (model.get("dimensions") or {})
    frame = Workspace(ws).sources.frame("orders")
    eligible = assemble.cut_eligible(
        frame,
        key_cols=["order_id"],
        measure_cols=["revenue", "guest_count", "order_count"],
        date_cols=["booked_date", "service_date"],
        workspace=ws,
    )
    assert "order_id" not in eligible
    assert "city" in eligible


def test_user_confirmed_without_quote_kept_verbatim(tmp_path):
    """Source labels are presentation-only: do not rewrite kind when quote is blank."""
    from aib import assemble

    records = _base_records()
    records.append(_rec(
        id="bad_confirm",
        topic="conventions",
        about=["channel"],
        content="channel preferred first",
        source={"kind": "user_confirmed", "quote": "   "},
        evidence=["data/orders.csv"],
        status="confirmed",
    ))
    ws = _landing_ws(tmp_path / "ws", _dual_date_frame(n_cities=8, n_rows=100), records)
    judged = assemble.load_active_records(ws)
    bad = next(r for r in judged if r["id"] == "bad_confirm")
    assert bad["source"]["kind"] == "user_confirmed"
    assert bad["status"] == "confirmed"
    assert "quote" in bad["source"]


# ---------------------------------------------------------------------------
# Supersedes + provenance + materials
# ---------------------------------------------------------------------------


def test_superseded_record_not_assembled(tmp_path):
    from aib import assemble

    records = _base_records()
    records.append(_rec(
        id="old_city_label",
        topic="glossary",
        about=["city"],
        content="city means metro area (old)",
        source={"kind": "material", "material": "mat_orders", "where": "note"},
        evidence=["data/orders.csv"],
        status="confirmed",
    ))
    records.append(_rec(
        id="new_city_label",
        topic="glossary",
        about=["city"],
        content="city means store city (new)",
        source={"kind": "user_confirmed", "quote": "city is the store city"},
        evidence=["data/orders.csv"],
        status="confirmed",
        supersedes="old_city_label",
    ))
    ws = _landing_ws(tmp_path / "ws", _dual_date_frame(n_cities=8, n_rows=100), records)
    active = assemble.load_active_records(ws)
    ids = {r["id"] for r in active}
    assert "new_city_label" in ids
    assert "old_city_label" not in ids
    out = assemble.assemble(ws, {
        "table": "orders",
        "date": "service_date",
        "metric": "revenue",
        "dimensions": ["city"],
        "current": CUR,
        "base": BASE,
    })
    assert out.get("ok") is True or out.get("status") in ("ok", "assembled")
    # Assembled config must carry the new glossary text / id, not the superseded one.
    blob = json.dumps(out, ensure_ascii=False) + (ws / "model.yaml").read_text(encoding="utf-8")
    assert "store city" in blob or "new_city_label" in blob
    assert "metro area (old)" not in blob
    assert "old_city_label" not in blob or "supersedes" in blob.lower()


def test_source_kinds_preserved_in_assembled_config(tmp_path):
    from aib import assemble

    ws = _landing_ws(tmp_path / "ws", _dual_date_frame(n_cities=8, n_rows=120), _base_records())
    out = assemble.assemble(ws, {
        "table": "orders",
        "date": "service_date",
        "metric": "revenue",
        "dimensions": ["city", "channel"],
        "current": CUR,
        "base": BASE,
    })
    assert out.get("ok") is True or out.get("status") in ("ok", "assembled")
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    # Provenance on metrics / dimensions must keep kind + origin fields.
    spg = model["metrics"]["spend_per_guest"]
    src = spg.get("source") or {}
    assert src.get("kind") == "user_confirmed"
    assert "quote" in src and str(src["quote"]).strip()
    ch = model["dimensions"]["channel"]
    csrc = ch.get("source") or {}
    assert csrc.get("kind") == "material"
    assert csrc.get("material") == "mat_orders"
    assert csrc.get("where")
    rev = model["metrics"]["revenue"]
    rsrc = rev.get("source") or {}
    assert rsrc.get("kind") == "data_inferred"
    assert rsrc.get("probe")


def test_materials_json_read_without_error(tmp_path):
    from aib import assemble

    ws = _landing_ws(tmp_path / "ws", _dual_date_frame(n_cities=4, n_rows=80), _base_records())
    mats = assemble.load_materials(ws)
    assert mats and mats[0]["id"] == "mat_orders"
    for key in ("id", "path", "kind", "sha256", "received_at"):
        assert key in mats[0]
    # Missing materials.json is fine.
    (ws / "materials.json").unlink()
    assert assemble.load_materials(ws) == []


# ---------------------------------------------------------------------------
# Neutral: old workspaces unchanged
# ---------------------------------------------------------------------------


def test_old_workspace_without_landing_keeps_max_dim_values(tmp_path):
    """No landing.json: explore.cut_eligible and draft.MAX_DIM_VALUES stay as before."""
    assert draft.MAX_DIM_VALUES == 50
    assert explore.MAX_DIM_VALUES == 50
    assert route.MAX_DIM_VALUES == 50
    df = pd.DataFrame({
        "order_id": [f"o{i}" for i in range(120)],
        "order_date": ["2026-09-01"] * 60 + ["2026-10-01"] * 60,
        "city": [f"c{i % 80}" for i in range(120)],
        "channel": ["app", "web"] * 60,
        "revenue": [10.0] * 120,
    })
    root = tmp_path / "old"
    root.mkdir()
    (root / "data").mkdir()
    df.to_csv(root / "data" / "orders.csv", index=False)
    # No landing.json
    eligible = explore.cut_eligible(
        df, key_cols=["order_id"], measure_cols=["revenue"], date_cols=["order_date"],
    )
    assert "city" not in eligible  # 80 > 50
    assert "channel" in eligible


def test_max_dim_values_symbol_unchanged():
    assert draft.MAX_DIM_VALUES == 50
