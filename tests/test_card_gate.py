"""C3: E2 confirm-card. The card is evidence for the reader; nothing here stops a run."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
import yaml

from aib import cli, confirm_card, draft, explore
from aib.card import card_hash
from aib.run import run

ROOT = Path(__file__).resolve().parent.parent
UNDERSTANDING = ROOT / "tests" / "fixtures" / "understanding"
BUSINESS_NUM = re.compile(r"1\.19\d|38907|42780|planted_share")


def _minimal_ws(tmp: Path, fixture_dir: Path) -> Path:
    ws = tmp / "ws"
    ws.mkdir()
    shutil = __import__("shutil")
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


def _explored_ws(tmp_path):
    fix = UNDERSTANDING / "03_travel_bookings"
    ws = _minimal_ws(tmp_path, fix)
    explore.explore(ws, fix / "exploration.yaml")
    return ws, fix


def _approve(ws: Path, quote: str = "direction ok"):
    confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": quote})


def test_approve_direction_leaves_inferred(tmp_path):
    ws, _ = _explored_ws(tmp_path)
    _approve(ws)
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    geo = model["families"]["geography"]
    assert geo["source"]["kind"] == "inferred"
    assert geo["status"] == "proposed"


def test_edit_card_yaml_ignored(tmp_path):
    ws, _ = _explored_ws(tmp_path)
    before = card_hash(yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8")))
    (ws / "card.yaml").write_text("families:\n  geography:\n    definition:\n      en: tampered\n", encoding="utf-8")
    _approve(ws)
    after = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))["card_approval"]["card_hash"]
    assert after == before


def test_policy_switch_true_confirms_all(tmp_path, monkeypatch):
    ws, _ = _explored_ws(tmp_path)
    monkeypatch.setattr(confirm_card, "ACCEPT_ALL_CONFIRMS", True)
    monkeypatch.setattr("aib.workspace.ACCEPT_ALL_CONFIRMS", True)
    confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": "all"})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    geo = model["families"]["geography"]
    assert geo["status"] == "confirmed"
    assert geo["source"]["kind"] == "user"


def test_legacy_absent_record(tmp_path):
    from test_quality import demo_copy  # noqa: PLC0415

    demo = demo_copy(tmp_path, "store")
    first = {"metric": "revenue", "current": ["2026-10-01", "2026-10-07"], "base": "yoy", "id": "card-legacy"}
    s = run(demo, first, out_dir=tmp_path / "out", write=True)
    assert s["card"]["state"] == "absent"
    assert s["card"]["reason"] == "no exploration"
    rec = json.loads((tmp_path / "out" / "record.json").read_text(encoding="utf-8"))
    assert rec["card"]["state"] == "absent"
    assert {"card": "absent", "reason": "no exploration"} in rec["notes"]
    en = (tmp_path / "out" / "report.en.md").read_text(encoding="utf-8")
    assert "skipped the direction check in Confirm the map" in en


def test_intake_next_explore_unchanged(tmp_path):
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


def test_explore_confirm_output_has_no_business_numbers(tmp_path, capsys):
    fix = UNDERSTANDING / "03_travel_bookings"
    ws = _minimal_ws(tmp_path, fix)
    code = cli.main(["explore", "--workspace", str(ws), "--file", str(fix / "exploration.yaml")])
    out = capsys.readouterr().out
    assert code == 0
    assert not BUSINESS_NUM.search(out)
    code2 = cli.main(["confirm-card", "--workspace", str(ws), "--answers", json.dumps({"card": "approve_direction"})])
    out2 = capsys.readouterr().out
    assert code2 == 0
    assert not BUSINESS_NUM.search(out2)


def test_edit_invalidates_until_reapproved(tmp_path):
    ws, _ = _explored_ws(tmp_path)
    _approve(ws)
    confirm_card.confirm_card(ws, {"family:geography": {"action": "edit", "definition": {"en": "edited"}, "quote": "edit"}})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "card_approval" not in model


def test_industry_pack_only_when_selected(tmp_path):
    ws, _ = _explored_ws(tmp_path)
    confirm_card.confirm_card(ws, {"card": "approve_direction", "industry": "travel"})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["industry"].get("selected") == "travel"