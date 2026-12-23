"""Card 3: engine follow-up — remove remaining judging/labels, retire candidates & followup, add aib note.

Fictional data only (stores North/South, channels Online/Store). Positive and negative pairs.
Must fail twice on card 2 HEAD (4d85d506) and pass after card 3 changes.
"""

from __future__ import annotations

import datetime as dt
import importlib
import json
import re
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, evolve, explain, quality, residual, workspace
from aib.workspace import Workspace

ENGINE = Path(__file__).resolve().parents[1] / "skills" / "analyst-in-a-box" / "scripts" / "aib"
FORBIDDEN_KEYS = {"pass", "status", "suspect", "fail", "looks_renamed", "looks_like_rate", "repeats_per_entity"}
NAME_LIST_RE = re.compile(
    r"""sync_candidates|promote_candidate_dimension|undo_candidate_promotion|"candidates"|'candidates'|candidate_slots|search\.candidate|from \.route"""
)


def _all_keys(obj) -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(str(k))
            keys |= _all_keys(v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            keys |= _all_keys(item)
    return keys


def _make_ws(tmp_path: Path, rows: list[dict], *, extra_world: dict | None = None,
             extra_metrics: dict | None = None, key_col: str | None = "order_id") -> Workspace:
    df = pd.DataFrame(rows)
    csv_path = tmp_path / "sales.csv"
    df.to_csv(csv_path, index=False)
    src_spec = {"type": "csv", "path": "sales.csv", "date_columns": ["date"]}
    if key_col:
        src_spec["key"] = key_col
    (tmp_path / "project.yaml").write_text(yaml.safe_dump({
        "name": "fictional-shop",
        "lang": "en",
        "sources": {"sales": src_spec},
    }), encoding="utf-8")
    metrics = {
        "revenue": {"measure": "rev", "kind": "amount", "status": "confirmed"},
        "orders": {"measure": "ord", "kind": "amount", "status": "confirmed"},
    }
    if extra_metrics:
        metrics.update(extra_metrics)
    (tmp_path / "model.yaml").write_text(yaml.safe_dump({
        "measures": {
            "rev": {"source": "sales", "date": "date", "column": "amount", "agg": "sum", "dimensions": ["region", "channel"]},
            "ord": {"source": "sales", "date": "date", "column": "order_id", "agg": "count", "dimensions": ["region", "channel"]},
        },
        "metrics": metrics,
        "dimensions": {
            "region": {"column": "region"},
            "channel": {"column": "channel"},
        },
    }), encoding="utf-8")
    (tmp_path / "rules.yaml").write_text(yaml.safe_dump({"params": {}}), encoding="utf-8")
    world = {
        "entities": [
            {"id": "ent_north", "dimension": "region", "key": "North"},
            {"id": "ent_south", "dimension": "region", "key": "South"},
        ],
        "mechanisms": [],
        "events": [],
        "actions": [],
        "findings": [],
    }
    if extra_world:
        world.update(extra_world)
    (tmp_path / "world.yaml").write_text(yaml.safe_dump(world), encoding="utf-8")
    return Workspace(tmp_path)


def _daily_rows(start: dt.date, n_days: int, *, amount: float = 100.0,
                jump_day: dt.date | None = None, jump_mult: float = 1.0,
                skip_days: set[dt.date] | None = None, dup_day: dt.date | None = None) -> list[dict]:
    rows = []
    oid = 1
    skip_days = skip_days or set()
    for i in range(n_days):
        d = start + dt.timedelta(days=i)
        if d in skip_days:
            continue
        amt = amount * jump_mult if d == jump_day else amount
        rows.append({"order_id": f"o{oid}", "date": d.isoformat(), "region": "North", "channel": "Online", "amount": amt})
        if d == dup_day:
            rows.append({"order_id": f"o{oid}", "date": d.isoformat(), "region": "North", "channel": "Online", "amount": amt})
        oid += 1
        rows.append({"order_id": f"o{oid}", "date": d.isoformat(), "region": "South", "channel": "Store", "amount": amount})
        oid += 1
    return rows


# ---------- 1. quality.py J10-J17 ----------

def test_quality_promo_jump_5_5x_returns_ratio_without_judging(tmp_path):
    start = dt.date(2026, 1, 5)
    promo = dt.date(2026, 3, 2)
    rows = _daily_rows(start, 63, amount=100.0, jump_day=promo, jump_mult=5.5)
    ws = _make_ws(tmp_path, rows)
    res = quality.assess(ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 3, 1)),
                         (dt.date(2026, 3, 2), dt.date(2026, 3, 8)), {})
    assert not (_all_keys(res) & FORBIDDEN_KEYS)
    assert "suspect" not in res and "status" not in res and "failed" not in res
    val_check = next(c for c in res["checks"] if c["check"] == "daily_value_steady")
    promo_hit = next(d for d in val_check["days"] if d["day"] == promo.isoformat())
    assert promo_hit["ratio"] == pytest.approx(3.25, rel=0.05) or promo_hit["ratio"] > 3.0


def test_quality_missing_days_and_duplicates_return_raw_counts_only(tmp_path):
    start = dt.date(2026, 2, 16)
    miss = {dt.date(2026, 3, 3), dt.date(2026, 3, 4)}
    dup = dt.date(2026, 3, 5)
    rows = _daily_rows(start, 21, skip_days=miss, dup_day=dup)
    ws = _make_ws(tmp_path, rows)
    res = quality.assess(ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 3, 1)),
                         (dt.date(2026, 3, 2), dt.date(2026, 3, 8)), {})
    assert not (_all_keys(res) & FORBIDDEN_KEYS)
    cal = next(c for c in res["checks"] if c["check"] == "calendar_complete")
    assert sorted(cal["missing"]["current"]) == ["2026-03-03", "2026-03-04"]
    ku = next(c for c in res["checks"] if c["check"] == "key_unique")
    assert ku["duplicates"][0]["duplicates"] == 1


def test_quality_clean_data_returns_zero_missing_zero_dups_and_stats(tmp_path):
    start = dt.date(2026, 2, 16)
    rows = _daily_rows(start, 21)
    ws = _make_ws(tmp_path, rows)
    res = quality.assess(ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 3, 1)),
                         (dt.date(2026, 3, 2), dt.date(2026, 3, 8)), {})
    assert not (_all_keys(res) & FORBIDDEN_KEYS)
    cal = next(c for c in res["checks"] if c["check"] == "calendar_complete")
    assert cal["missing"] == {"base": [], "current": []}
    ku = next(c for c in res["checks"] if c["check"] == "key_unique")
    assert ku["duplicates"] == []
    assert any(n.get("column") == "amount" and n.get("blank") == 0 for n in res["notes"])


def test_quality_dimension_values_no_looks_renamed_label(tmp_path):
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "OldName", "channel": "Online", "amount": 100.0},
        {"order_id": "2", "date": "2026-02-24", "region": "South", "channel": "Online", "amount": 100.0},
        {"order_id": "3", "date": "2026-03-02", "region": "NewName", "channel": "Online", "amount": 100.0},
        {"order_id": "4", "date": "2026-03-03", "region": "South", "channel": "Online", "amount": 100.0},
    ]
    ws = _make_ws(tmp_path, rows)
    res = quality.assess(ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 2, 24)),
                         (dt.date(2026, 3, 2), dt.date(2026, 3, 3)), {})
    assert not (_all_keys(res) & FORBIDDEN_KEYS)
    dv = next(c for c in res["checks"] if c["check"] == "dimension_values_stable")
    reg = next(d for d in dv["dimensions"] if d["dimension"] == "region")
    assert "OldName" in reg["gone"] and "NewName" in reg["new"]
    assert "looks_renamed" not in reg


def test_quality_data_notes_no_looks_like_rate_or_repeats_per_entity(tmp_path):
    rows = []
    for i in range(30):
        d = dt.date(2026, 2, 10) + dt.timedelta(days=i)
        val = 0.15 + (i % 7) * 0.1  # in (0, 1), >= 20 rows
        rows.append({"order_id": f"o{i}", "date": d.isoformat(), "region": f"R{i % 6}",
                     "channel": "Online", "amount": val})
    ws = _make_ws(tmp_path, rows)
    notes = quality.data_notes(ws, ["revenue"], (dt.date(2026, 2, 10), dt.date(2026, 2, 24)),
                               (dt.date(2026, 2, 25), dt.date(2026, 3, 11)), {})
    assert not hasattr(quality, "_repeats_per_entity")
    assert not hasattr(quality, "_status")
    assert not any(n.get("note") in ("looks_like_rate", "repeats_per_entity") for n in notes)
    assert any(n.get("column") == "amount" for n in notes)


# ---------- 2. residual.py J31 ----------

def test_residual_returns_a_and_d_standalone_without_revise_card_suggested(tmp_path):
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "North", "channel": "Online", "amount": 100.0},
        {"order_id": "2", "date": "2026-02-23", "region": "South", "channel": "Store", "amount": 100.0},
        {"order_id": "3", "date": "2026-03-02", "region": "North", "channel": "Online", "amount": 110.0},
        {"order_id": "4", "date": "2026-03-02", "region": "South", "channel": "Store", "amount": 300.0},
    ]
    ws = _make_ws(tmp_path, rows)
    res = residual.compute(
        ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 2, 23)),
        (dt.date(2026, 3, 2), dt.date(2026, 3, 2)), {},
        in_network_cells=[{"region": "North"}],
        outside_cells=[{"region": "South"}],
        in_network_dims=["region"],
    )
    assert "revise_card_suggested" not in res
    assert res["sets"]["A"]["value"] == pytest.approx(10.0)
    assert res["d_standalone"] == pytest.approx(200.0)
    assert not hasattr(residual, "attach_residual")


def test_residual_small_outside_cell_also_omits_revise_card_suggested(tmp_path):
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "North", "channel": "Online", "amount": 100.0},
        {"order_id": "2", "date": "2026-02-23", "region": "South", "channel": "Store", "amount": 100.0},
        {"order_id": "3", "date": "2026-03-02", "region": "North", "channel": "Online", "amount": 300.0},
        {"order_id": "4", "date": "2026-03-02", "region": "South", "channel": "Store", "amount": 105.0},
    ]
    ws = _make_ws(tmp_path, rows)
    res = residual.compute(
        ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 2, 23)),
        (dt.date(2026, 3, 2), dt.date(2026, 3, 2)), {},
        in_network_cells=[{"region": "North"}],
        outside_cells=[{"region": "South"}],
        in_network_dims=["region"],
    )
    assert "revise_card_suggested" not in res
    assert res["sets"]["A"]["value"] == pytest.approx(200.0)
    assert res["d_standalone"] == pytest.approx(5.0)


# ---------- 3. explain.py J32-J34 ----------

def test_explain_cite_does_not_filter_by_status(tmp_path):
    rows = _daily_rows(dt.date(2026, 3, 1), 3)
    ws = _make_ws(tmp_path, rows, extra_world={
        "mechanisms": [
            {"id": "m_draft", "status": "draft", "entities": ["ent_north"]},
            {"id": "m_conf", "status": "confirmed", "entities": ["ent_north"]},
        ],
        "events": [
            {"id": "e_custom", "status": "custom_state", "entities": ["ent_north"],
             "start": "2026-03-01", "end": "2026-03-03"},
        ],
        "actions": [
            {"id": "a_ret", "status": "retired", "entities": ["ent_north"]},
        ],
    })
    assert not hasattr(explain, "LIVE")
    world = explain.World(ws)
    mech, evs, acts = world.cite("revenue", {"ent_north"}, (dt.date(2026, 3, 1), dt.date(2026, 3, 3)))
    assert {m["id"] for m in mech} == {"m_draft", "m_conf"}
    assert [e["id"] for e in evs] == ["e_custom"]
    assert [a["id"] for a in acts] == ["a_ret"]


def test_explain_external_checks_45pct_slice_returns_numbers_without_pass_or_status(tmp_path):
    # North delta = +45, South delta = +55 -> total delta = +100 -> North share = 45% (< 50%)
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "North", "channel": "Online", "amount": 100.0},
        {"order_id": "2", "date": "2026-02-23", "region": "South", "channel": "Store", "amount": 100.0},
        {"order_id": "3", "date": "2026-03-02", "region": "North", "channel": "Online", "amount": 145.0},
        {"order_id": "4", "date": "2026-03-02", "region": "South", "channel": "Store", "amount": 155.0},
    ]
    ws = _make_ws(tmp_path, rows)
    world = explain.World(ws)
    ev = {"id": "ev_rain", "entities": ["ent_north"], "start": "2026-03-02", "end": "2026-03-02"}
    out = explain.external_checks(
        ws, world, ev, "revenue",
        (dt.date(2026, 2, 23), dt.date(2026, 2, 23)),
        (dt.date(2026, 3, 2), dt.date(2026, 3, 2)),
        {}, 100.0,
    )
    assert not (_all_keys(out) & {"pass", "status", "threshold"})
    assert out["timing"]["overlap_days"] == 1
    assert out["slice"]["slice_delta"] == pytest.approx(45.0)
    assert out["slice"]["share_of_change"] == pytest.approx(0.45)
    assert out["size"]["change_on_event_days"] == pytest.approx(45.0)


def test_explain_fit_returns_evidence_dict_not_verdict_string():
    base = (dt.date(2026, 2, 1), dt.date(2026, 2, 7))
    cur = (dt.date(2026, 3, 1), dt.date(2026, 3, 7))
    standing = explain.fit({"start": "2026-01-01", "end": "2026-12-31", "acts_on": "rate"}, base, cur, "rate")
    changed = explain.fit({"start": "2026-03-01", "end": "2026-03-07", "acts_on": "structure"}, base, cur, "rate")
    assert isinstance(standing, dict) and isinstance(changed, dict)
    assert standing["base_active_share"] == pytest.approx(1.0)
    assert standing["current_active_share"] == pytest.approx(1.0)
    assert standing["acts_on"] == "rate"
    assert changed["base_active_share"] == pytest.approx(0.0)
    assert changed["current_active_share"] == pytest.approx(1.0)
    assert changed["acts_on"] == "structure"


# ---------- 4. followup.py & route.py deleted ----------

def test_followup_and_route_modules_do_not_exist():
    assert not (ENGINE / "followup.py").exists()
    assert not (ENGINE / "route.py").exists()
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("aib.followup")
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("aib.route")


# ---------- 5 & 6. evolve.py & workspace.py candidates retired + confirm answer stored faithfully ----------

def test_workspace_buckets_do_not_contain_candidates():
    assert "candidates" not in workspace.PROMOTE_SOURCE_BUCKETS
    assert "candidates" not in workspace.WORLD_BUCKETS


def test_evolve_confirm_stores_answer_faithfully_yes_no_other(tmp_path):
    rows = _daily_rows(dt.date(2026, 3, 1), 2)
    _make_ws(tmp_path, rows, extra_world={
        "mechanisms": [
            {"id": "m_yes", "status": "proposed", "claim": {"en": "A"}},
            {"id": "m_no", "status": "proposed", "claim": {"en": "B"}},
            {"id": "m_other", "status": "proposed", "claim": {"en": "C"}},
            {"id": "m_default", "status": "proposed", "claim": {"en": "D"}},
        ],
    })
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_yes", "answer": "yes"})
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_no", "answer": "no"})
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_other", "answer": "needs_review"})
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_default"})
    world = yaml.safe_load((tmp_path / "world.yaml").read_text(encoding="utf-8"))
    by_id = {m["id"]: m["status"] for m in world["mechanisms"]}
    assert by_id == {
        "m_yes": "confirmed",
        "m_no": "rejected",
        "m_other": "needs_review",
        "m_default": "confirmed",
    }


def test_evolve_confirm_metric_regression_expect_follows_answer(tmp_path, monkeypatch):
    rows = _daily_rows(dt.date(2026, 3, 1), 2)
    _make_ws(tmp_path, rows)

    def _fake_apply(ws_root, metric, answers, quote, today=None):
        return {"metric": metric, "status": "rejected", "denominator": None, "numerator": None}

    monkeypatch.setattr("aib.metric_def.apply_metric_definition", _fake_apply)
    r_no = evolve.apply(tmp_path, {
        "type": "confirm_metric", "metric": "revenue",
        "answers": {"metric:revenue:confirm_formula": "no"},
    })
    reg_no = yaml.safe_load(Path(r_no["regression"]).read_text(encoding="utf-8"))
    assert {"status_of": "revenue", "equals": "rejected"} in reg_no["expect"]

    r_other = evolve.apply(tmp_path, {
        "type": "confirm_metric", "metric": "revenue",
        "answers": {"metric:revenue:confirm_formula": "defer_later"},
    })
    reg_other = yaml.safe_load(Path(r_other["regression"]).read_text(encoding="utf-8"))
    assert {"status_of": "revenue", "equals": "defer_later"} in reg_other["expect"]


# ---------- 8. aib note replaces record-finding ----------

def test_cli_note_stores_verbatim_without_rewriting_knowledge_or_filling_defaults(tmp_path, capsys):
    rows = _daily_rows(dt.date(2026, 3, 1), 2)
    _make_ws(tmp_path, rows)
    note_file = tmp_path / "notes.yaml"
    note_file.write_text(yaml.safe_dump({
        "findings": [
            {"id": "n1", "observation": {"en": "North grew"}, "custom_tag": "keep_me"},
        ]
    }), encoding="utf-8")
    rc = cli.main(["note", "--workspace", str(tmp_path), "--file", str(note_file)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert not (tmp_path / "knowledge.html").exists()
    world = yaml.safe_load((tmp_path / "world.yaml").read_text(encoding="utf-8"))
    saved = world["findings"][0]
    assert saved == {"id": "n1", "observation": {"en": "North grew"}, "custom_tag": "keep_me"}
    assert "status" not in saved and "origin" not in saved and "source" not in saved


def test_cli_note_lists_missing_paths_and_still_stores_all_items_even_if_blocked(tmp_path, capsys):
    rows = _daily_rows(dt.date(2026, 3, 1), 2)
    _make_ws(tmp_path, rows)
    run_dir = tmp_path / "runs" / "r1"
    run_dir.mkdir(parents=True)
    (run_dir / "record.json").write_text(json.dumps({
        "run_id": "r1", "blocked": True, "headline": {"delta": 42.0},
    }), encoding="utf-8")
    note_file = tmp_path / "batch.yaml"
    note_file.write_text(yaml.safe_dump({
        "findings": [
            {"id": "good", "observation": {"en": "Known path"}, "numbers": {"d": "headline.delta"}},
            {"id": "missing", "observation": {"en": "Bad path"}, "numbers": {"x": "no.such.path"}},
        ]
    }), encoding="utf-8")
    rc = cli.main(["note", "--workspace", str(tmp_path), "--from", str(run_dir), "--file", str(note_file)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert len(out["missing_paths"]) == 1
    assert out["missing_paths"][0]["path"] == "no.such.path"
    world = yaml.safe_load((tmp_path / "world.yaml").read_text(encoding="utf-8"))
    assert [x["id"] for x in world["findings"]] == ["good", "missing"]


def test_cli_record_finding_is_retired(tmp_path):
    note_f = tmp_path / "f.yaml"
    note_f.write_text("findings: []\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        cli.main(["record-finding", "--workspace", str(tmp_path), "--from", str(tmp_path), "--file", str(note_f)])
    assert exc.value.code != 0


def test_card3_owned_engine_files_match_zero_on_name_list():
    owned = ("quality.py", "residual.py", "explain.py", "evolve.py", "workspace.py", "cli.py")
    hits = []
    for name in owned:
        text = (ENGINE / name).read_text(encoding="utf-8")
        for m in NAME_LIST_RE.finditer(text):
            hits.append(f"{name}: {m.group(0)}")
    assert hits == []
def test_quality_does_not_scale_by_per_day(tmp_path):
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "North", "channel": "Online", "amount": 100.0},
        {"order_id": "2", "date": "2026-02-24", "region": "North", "channel": "Online", "amount": 100.0},
        {"order_id": "3", "date": "2026-03-02", "region": "North", "channel": "Online", "amount": 300.0},
        {"order_id": "4", "date": "2026-03-03", "region": "North", "channel": "Online", "amount": 100.0},
    ]
    ws = _make_ws(tmp_path, rows)
    ws.per_day = True
    cur = (dt.date(2026, 3, 2), dt.date(2026, 3, 3))
    base = (dt.date(2026, 2, 23), dt.date(2026, 2, 24))
    sr = quality._single_rows(ws, "revenue", base, cur, {})
    assert sr["rows"][0]["effect"] == pytest.approx(300.0)
    top_amts = quality._top_rows_amounts(ws, "revenue", cur, {}, 2)
    assert top_amts[0] == pytest.approx(300.0)
    assert "per_day" not in (ENGINE / "quality.py").read_text(encoding="utf-8")
