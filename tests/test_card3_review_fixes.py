"""Card 3 review fixes: residual closed/rel_gap/tol, evolve no hardcoded yes/no, cmd_note guards,
quality not_computed reasons & scope_facts, exact promo ratio & real repeats_per_entity data, explain docstrings.

Fictional data only. Positive and negative pairs.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, evolve, explain, quality, residual
from aib.workspace import Workspace


def _make_ws(tmp_path: Path, rows: list[dict], *, extra_world: dict | None = None) -> Workspace:
    pd.DataFrame(rows).to_csv(tmp_path / "sales.csv", index=False)
    (tmp_path / "project.yaml").write_text(yaml.safe_dump({
        "name": "fictional-shop",
        "lang": "en",
        "sources": {"sales": {"type": "csv", "path": "sales.csv", "date_columns": ["date"], "key": "order_id"}},
    }), encoding="utf-8")
    (tmp_path / "model.yaml").write_text(yaml.safe_dump({
        "measures": {
            "rev": {"source": "sales", "date": "date", "column": "amount", "agg": "sum",
                    "dimensions": ["region", "channel"]},
        },
        "metrics": {
            "revenue": {"measure": "rev", "kind": "amount", "status": "confirmed"},
        },
        "dimensions": {
            "region": {"column": "region"},
            "channel": {"column": "channel"},
        },
    }), encoding="utf-8")
    (tmp_path / "rules.yaml").write_text(yaml.safe_dump({"params": {}}), encoding="utf-8")
    world = {"entities": [], "mechanisms": [], "events": [], "actions": [], "findings": []}
    if extra_world:
        world.update(extra_world)
    (tmp_path / "world.yaml").write_text(yaml.safe_dump(world), encoding="utf-8")
    return Workspace(tmp_path)


# ---------- 1. residual.py: drop closure_ok / unstable / status; keep closed, rel_gap, explicit tol ----------

def test_residual_closure_flags_uses_closed_rel_gap_and_explicit_tol():
    assert not hasattr(residual, "RESIDUAL_UNSTABLE_REL")
    exact = residual.closure_flags(10.0, [4.0, 6.0], 100.0, 110.0)
    assert set(exact) >= {"closure_gap", "rel_gap", "scale", "tol", "closed"}
    assert not (set(exact) & {"closure_ok", "unstable", "status"})
    assert exact["closure_gap"] == pytest.approx(0.0)
    assert exact["rel_gap"] == pytest.approx(0.0)
    assert exact["tol"] == pytest.approx(1e-9)  # S3: the tolerance actually used (REL_TOL), not None
    assert exact["closed"] is True

    # Gap = 0.5 on scale 100 -> rel_gap = 0.005
    loose = residual.closure_flags(10.5, [10.0], 100.0, 100.0, tol=0.01)
    tight = residual.closure_flags(10.5, [10.0], 100.0, 100.0, tol=0.001)
    assert loose["tol"] == pytest.approx(0.01) and loose["closed"] is True
    assert tight["tol"] == pytest.approx(0.001) and tight["closed"] is False
    assert loose["rel_gap"] == pytest.approx(0.005)


def test_residual_compute_omits_three_tier_labels_and_returns_closed(tmp_path):
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "North", "channel": "Online", "amount": 100.0},
        {"order_id": "2", "date": "2026-03-02", "region": "North", "channel": "Online", "amount": 140.0},
    ]
    ws = _make_ws(tmp_path, rows)
    res = residual.compute(
        ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 2, 23)),
        (dt.date(2026, 3, 2), dt.date(2026, 3, 2)), {},
        in_network_cells=[{"region": "North"}], in_network_dims=["region"], tol=1e-6,
    )
    assert not (set(res) & {"closure_ok", "unstable", "status", "revise_card_suggested"})
    assert res["closed"] is True
    assert res["tol"] == pytest.approx(1e-6)
    assert res["rel_gap"] == pytest.approx(0.0)


# ---------- 2. evolve.py: no hardcoded yes/no wordlist, never default None to confirmed ----------

def test_evolve_confirm_keeps_answer_verbatim_without_guessing_status(tmp_path):
    assert not hasattr(evolve, "_status_from_answer")
    rows = [{"order_id": "1", "date": "2026-03-01", "region": "North", "channel": "Online", "amount": 100.0}]
    _make_ws(tmp_path, rows, extra_world={
        "mechanisms": [
            {"id": "m_dot", "status": "proposed", "claim": {"en": "A"}},
            {"id": "m_zh", "status": "proposed", "claim": {"en": "B"}},
            {"id": "m_y", "status": "proposed", "claim": {"en": "C"}},
            {"id": "m_none", "status": "proposed", "claim": {"en": "D"}},
        ],
    })
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_dot", "answer": "Yes."})
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_zh", "answer": "是"})
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_y", "answer": "y"})
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_none", "answer": None})
    world = yaml.safe_load((tmp_path / "world.yaml").read_text(encoding="utf-8"))
    by_id = {m["id"]: m for m in world["mechanisms"]}
    assert by_id["m_dot"]["answer"] == "Yes." and by_id["m_dot"]["status"] is None
    assert by_id["m_zh"]["answer"] == "是" and by_id["m_zh"]["status"] is None
    assert by_id["m_y"]["answer"] == "y" and by_id["m_y"]["status"] is None
    assert by_id["m_none"]["answer"] is None and by_id["m_none"]["status"] is None


def test_evolve_confirm_uses_explicit_status_when_caller_gives_it(tmp_path):
    rows = [{"order_id": "1", "date": "2026-03-01", "region": "North", "channel": "Online", "amount": 100.0}]
    _make_ws(tmp_path, rows, extra_world={
        "mechanisms": [
            {"id": "m_ok", "status": "proposed", "claim": {"en": "A"}},
            {"id": "m_rej", "status": "proposed", "claim": {"en": "B"}},
        ],
    })
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_ok",
                            "answer": "是", "status": "confirmed"})
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m_rej",
                            "answer": "不对", "status": "rejected"})
    world = yaml.safe_load((tmp_path / "world.yaml").read_text(encoding="utf-8"))
    by_id = {m["id"]: m for m in world["mechanisms"]}
    assert by_id["m_ok"]["status"] == "confirmed" and by_id["m_ok"]["answer"] == "是"
    assert by_id["m_rej"]["status"] == "rejected" and by_id["m_rej"]["answer"] == "不对"


def test_evolve_confirm_metric_does_not_guess_status_from_words(tmp_path, monkeypatch):
    rows = [{"order_id": "1", "date": "2026-03-01", "region": "North", "channel": "Online", "amount": 100.0}]
    _make_ws(tmp_path, rows)

    def _fake_apply(ws_root, metric, answers, quote, today=None):
        return {"metric": metric, "denominator": None, "numerator": None}

    monkeypatch.setattr("aib.metric_def.apply_metric_definition", _fake_apply)
    r = evolve.apply(tmp_path, {
        "type": "confirm_metric", "metric": "revenue",
        "answers": {"metric:revenue:confirm_formula": "Yes."},
    })
    reg = yaml.safe_load(Path(r["regression"]).read_text(encoding="utf-8"))
    assert not any("status_of" in e for e in reg["expect"])  # no status given: no expectation is written

    r2 = evolve.apply(tmp_path, {
        "type": "confirm_metric", "metric": "revenue",
        "status": "confirmed",
        "answers": {"metric:revenue:confirm_formula": "是"},
    })
    reg2 = yaml.safe_load(Path(r2["regression"]).read_text(encoding="utf-8"))
    assert {"status_of": "revenue", "equals": "confirmed"} in reg2["expect"]


# ---------- 3. cli.py cmd_note guards ----------

def test_cli_note_missing_record_json_reports_error_nonzero(tmp_path, capsys):
    rows = [{"order_id": "1", "date": "2026-03-01", "region": "North", "channel": "Online", "amount": 100.0}]
    _make_ws(tmp_path, rows)
    empty_run = tmp_path / "runs" / "missing_rec"
    empty_run.mkdir(parents=True)
    note_f = tmp_path / "n.yaml"
    note_f.write_text(yaml.safe_dump({"findings": [{"id": "n1", "observation": {"en": "hi"}}]}), encoding="utf-8")
    rc = cli.main(["note", "--workspace", str(tmp_path), "--from", str(empty_run), "--file", str(note_f)])
    assert rc != 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert "record.json" in out["message"]


def test_cli_note_invalid_world_yaml_refuses_without_overwriting(tmp_path, capsys):
    rows = [{"order_id": "1", "date": "2026-03-01", "region": "North", "channel": "Online", "amount": 100.0}]
    _make_ws(tmp_path, rows)
    world_p = tmp_path / "world.yaml"
    note_f = tmp_path / "n.yaml"
    note_f.write_text(yaml.safe_dump({"findings": [{"id": "n1", "observation": {"en": "hi"}}]}), encoding="utf-8")

    # Case A: world.yaml is a list, not a mapping
    bad_list = "- keep_this_entry\n- and_this_one\n"
    world_p.write_text(bad_list, encoding="utf-8")
    rc1 = cli.main(["note", "--workspace", str(tmp_path), "--file", str(note_f)])
    assert rc1 != 0
    assert json.loads(capsys.readouterr().out)["ok"] is False
    assert world_p.read_text(encoding="utf-8") == bad_list

    # Case B: findings is not a list
    bad_findings = "findings: keep_string_value\n"
    world_p.write_text(bad_findings, encoding="utf-8")
    rc2 = cli.main(["note", "--workspace", str(tmp_path), "--file", str(note_f)])
    assert rc2 != 0
    assert json.loads(capsys.readouterr().out)["ok"] is False
    assert world_p.read_text(encoding="utf-8") == bad_findings


# ---------- 4. quality.py: not_computed reasons, zero-day ratio, scope_facts missing key ----------

def test_quality_jump_reports_not_computed_reasons_and_zero_day_ratio(tmp_path):
    start = dt.date(2026, 1, 5)
    zero_day = dt.date(2026, 3, 2)
    hol_day = dt.date(2026, 3, 3)
    rows = []
    oid = 1
    for i in range(63):
        d = start + dt.timedelta(days=i)
        amt = 0.0 if d == zero_day else 100.0
        rows.append({"order_id": f"o{oid}", "date": d.isoformat(), "region": "North", "channel": "Online", "amount": amt})
        oid += 1
    ws = _make_ws(tmp_path, rows)
    res = quality.assess(
        ws, "revenue",
        (dt.date(2026, 2, 23), dt.date(2026, 3, 1)),
        (dt.date(2026, 3, 2), dt.date(2026, 3, 8)),
        {},
        holidays=frozenset({hol_day}),
        jump_lookback_weeks=8, top_rows=5,
    )
    val_check = next(c for c in res["checks"] if c["check"] == "daily_value_steady")
    # Zero-value day is reported with ratio == 0.0, not silently dropped
    z = next(d for d in val_check["days"] if d["day"] == zero_day.isoformat())
    assert z["ratio"] == pytest.approx(0.0)
    # Holiday is explicitly reported under not_computed
    nc = val_check["not_computed"]
    assert any(x["day"] == hol_day.isoformat() and x["reason"] == "holiday" for x in nc)

    # Fewer than 3 historical pairs -> typical_change_note explains why
    sr = next(c for c in res["checks"] if c["check"] == "no_single_row_dominates")
    assert sr["typical_change"] is None
    assert "not computed" in (sr.get("typical_change_note") or "")


def test_quality_scope_facts_reports_missing_checks_key(tmp_path):
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "North", "channel": "Online", "amount": 100.0},
        {"order_id": "2", "date": "2026-03-02", "region": "North", "channel": "Online", "amount": 120.0},
    ]
    ws = _make_ws(tmp_path, rows)
    rec_missing = {
        "metric": "revenue",
        "base": (dt.date(2026, 2, 23), dt.date(2026, 2, 23)),
        "current": (dt.date(2026, 3, 2), dt.date(2026, 3, 2)),
    }
    sf_miss = quality.scope_facts(ws, rec_missing)
    assert sf_miss["checks"]["ran"] is None
    assert "not computed" in sf_miss["checks"]["note"]

    sf_ok = quality.scope_facts(ws, {**rec_missing, "checks": [{"check": "c1", "tier": "core"}]})
    assert sf_ok["checks"]["ran"] == 1


# ---------- 5. Tightened assertions: exact promo ratio & real repeats_per_entity data ----------

def test_quality_promo_jump_exact_3_25x_and_5_5x(tmp_path):
    start = dt.date(2026, 1, 5)
    promo_one = dt.date(2026, 3, 2)
    promo_both = dt.date(2026, 3, 3)
    rows = []
    oid = 1
    for i in range(63):
        d = start + dt.timedelta(days=i)
        a_north = 550.0 if d in (promo_one, promo_both) else 100.0
        a_south = 550.0 if d == promo_both else 100.0
        rows.append({"order_id": f"o{oid}", "date": d.isoformat(), "region": "North", "channel": "Online", "amount": a_north})
        oid += 1
        rows.append({"order_id": f"o{oid}", "date": d.isoformat(), "region": "South", "channel": "Store", "amount": a_south})
        oid += 1
    ws = _make_ws(tmp_path, rows)
    res = quality.assess(
        ws, "revenue",
        (dt.date(2026, 2, 23), dt.date(2026, 3, 1)),
        (dt.date(2026, 3, 2), dt.date(2026, 3, 8)),
        {},
        jump_lookback_weeks=8, top_rows=5,
    )
    val_check = next(c for c in res["checks"] if c["check"] == "daily_value_steady")
    hit_one = next(d for d in val_check["days"] if d["day"] == promo_one.isoformat())
    hit_both = next(d for d in val_check["days"] if d["day"] == promo_both.isoformat())
    assert hit_one["ratio"] == pytest.approx(3.25, rel=1e-6)
    assert hit_both["ratio"] == pytest.approx(5.5, rel=1e-6)


def test_quality_data_notes_real_repeats_per_entity_data_gets_no_label(tmp_path):
    # 25 distinct entities (the old _repeats_per_entity only labelled from 20 entities up), each repeating the exact same
    # amount across 4 dates -> the old code attached a repeats_per_entity label here.
    rows = []
    oid = 1
    for ent_idx in range(25):
        fixed_amt = 100.0 * (ent_idx + 1)
        for day_off in range(4):
            d = dt.date(2026, 2, 25) + dt.timedelta(days=day_off)
            rows.append({
                "order_id": f"o{oid}", "date": d.isoformat(),
                "region": f"Shop_{ent_idx}", "channel": "Online", "amount": fixed_amt,
            })
            oid += 1
    ws = _make_ws(tmp_path, rows)
    notes = quality.data_notes(
        ws, ["revenue"],
        (dt.date(2026, 2, 25), dt.date(2026, 2, 26)),
        (dt.date(2026, 2, 27), dt.date(2026, 2, 28)),
        {},
    )
    assert not any(n.get("note") == "repeats_per_entity" for n in notes)
    assert any(n.get("column") == "amount" and n.get("rows") == 50 and n.get("base_rows") == 50 for n in notes)


# ---------- 6. explain.py docstring updated ----------

def test_explain_docstrings_have_no_obsolete_verdict_claims():
    mod_doc = (explain.__doc__ or "").lower()
    ext_doc = (explain.external_checks.__doc__ or "").lower()
    assert "supported" not in mod_doc
    assert "not judged" not in ext_doc
