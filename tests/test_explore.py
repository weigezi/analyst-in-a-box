"""C2: E1 explore command — validation, store draft, card.yaml, next step after intake."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, draft, explore
from aib.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
UNDERSTANDING = ROOT / "tests" / "fixtures" / "understanding"


def _minimal_ws(tmp: Path, fixture_dir: Path) -> Path:
    ws = tmp / "ws"
    ws.mkdir()
    shutil.copy(fixture_dir / "data.csv", ws / "data.csv")
    draft._dump(ws / "project.yaml", {
        "name": fixture_dir.name,
        "language": "en",
        "sources": {"data": {"type": "csv", "path": "data.csv"}},
    })
    draft._dump(ws / "model.yaml", {"north_star": "amount", "measures": {}, "metrics": {}, "dimensions": {}})
    draft._dump(ws / "rules.yaml", {"params": {}})
    draft._dump(ws / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    return ws


def _run_explore_cli(ws: Path, exploration_path: Path, depth: str = "full"):
    import io
    import sys
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        code = cli.main(["explore", "--workspace", str(ws), "--file", str(exploration_path), "--depth", depth])
    finally:
        sys.stdout = old
    return code, json.loads(buf.getvalue())


def test_explore_other_too_large_raises(tmp_path):
    ws = _minimal_ws(tmp_path, UNDERSTANDING / "08_course_enrolments")
    exp = yaml.safe_load((UNDERSTANDING / "08_course_enrolments" / "exploration.yaml").read_text(encoding="utf-8"))
    # exploration fixture respects cap; inflate other deliberately
    exp["families"]["other"]["columns"] = list(yaml.safe_load(
        (UNDERSTANDING / "08_course_enrolments" / "expected.yaml").read_text(encoding="utf-8")
    )["cut_eligible_columns"])
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(exp), encoding="utf-8")
    with pytest.raises(explore.ExploreError) as ei:
        explore.explore(ws, bad)
    assert ei.value.error_id == "other_too_large"


def test_explore_invalid_missing_column(tmp_path):
    ws = _minimal_ws(tmp_path, UNDERSTANDING / "01_retail_orders")
    exp = {"process": {"key": ["missing_id"]}, "must_answer": {k: {} for k in explore.MUST_ANSWER_KEYS}, "premortem": {"en": "x"},
           "families": {}}
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(exp), encoding="utf-8")
    with pytest.raises(explore.ExploreError) as ei:
        explore.explore(ws, bad)
    assert ei.value.error_id == "exploration_invalid"


def test_explore_travel_fixture_stores_draft_and_card(tmp_path):
    fix = UNDERSTANDING / "03_travel_bookings"
    ws = _minimal_ws(tmp_path, fix)
    out = explore.explore(ws, fix / "exploration.yaml")
    assert (ws / "card.yaml").exists()
    assert out["grain_suspect"] is False
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["exploration"]["stage"] == "E1"
    assert model["industry"]["suggested"] == "travel"
    assert "route" in (model.get("dimension_fields") or {})
    proj = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8"))
    assert proj["onboarding"]["E1_exploration"] is True


def test_explore_retail_fixture_suggests_retail_ecommerce(tmp_path):
    fix = UNDERSTANDING / "01_retail_orders"
    ws = _minimal_ws(tmp_path, fix)
    explore.explore(ws, fix / "exploration.yaml")
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["industry"]["suggested"] == "retail e-commerce"


def test_explore_generic_table_no_forced_industry(tmp_path):
    fix = UNDERSTANDING / "10_energy_readings"
    ws = _minimal_ws(tmp_path, fix)
    explore.explore(ws, fix / "exploration.yaml")
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["industry"]["suggested"] is None
    assert model["industry"]["template"] == "generic"


def test_explore_rerun_preserves_confirmed_family(tmp_path):
    fix = UNDERSTANDING / "03_travel_bookings"
    ws = _minimal_ws(tmp_path, fix)
    explore.explore(ws, fix / "exploration.yaml")
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["families"]["geography"]["status"] = "confirmed"
    model["families"]["geography"]["source"] = {"kind": "user", "quote": "geo ok", "date": "2026-12-01"}
    model["families"]["geography"]["definition"] = {"en": "locked", "zh": "锁定"}
    draft._dump(ws / "model.yaml", model)
    explore.explore(ws, fix / "exploration.yaml")
    model2 = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    geo = model2["families"]["geography"]
    assert geo["status"] == "confirmed"
    assert geo["definition"]["en"] == "locked"
    assert geo["source"]["kind"] == "user"


def test_confirm_returns_next_explore(tmp_path):
    data = tmp_path / "orders.csv"
    pd.DataFrame({
        "order_id": [f"o{i}" for i in range(20)],
        "order_date": ["2026-10-01"] * 20,
        "channel": ["web"] * 20,
        "revenue": [100.0] * 20,
    }).to_csv(data, index=False)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang="en")
    dj = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    answers = {
        "date_column": "order_date",
        "order_id": "order_id",
        "template": "orders",
        "north_star": "revenue",
        "dimensions": ["channel"],
        "single_point_share": 0.5,
    }
    for q in dj["questions"]:
        if q["id"].startswith("role:"):
            col = q["column"]
            answers[q["id"]] = "amount" if col == "revenue" else "ignore"
        if q["id"].startswith("name:"):
            answers[q["id"]] = q.get("suggested") or q["column"]
    out = draft.confirm(ws, answers)
    assert "explore" in out["next"]


def test_cli_explore_json_ok(tmp_path):
    fix = UNDERSTANDING / "03_travel_bookings"
    ws = _minimal_ws(tmp_path, fix)
    code, payload = _run_explore_cli(ws, fix / "exploration.yaml")
    assert code == 0
    assert payload["ok"] is True
    assert payload["card"].endswith("card.yaml")