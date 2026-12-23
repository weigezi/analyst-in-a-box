"""Card 3 review fixes, round 2 (Judge re-review of 568b629c + supervisor S2/S9 rulings).

A   aib note --from must not depend on reportpage.resolve / reportpage._MISSING (same helper names as integration 732a4815).
S1  confirm without status: assert something that can fail (explicit None key, verbatim answer, explicit-status regression that bites).
S2  evolve.confirm_metric must not auto-fill a "yes" confirmation the caller never gave.
S3  residual returns the tolerance it actually used; an unsupported split has closed None (not computed), not False.
S4  an unsupported split says reach == "unsupported".
S9  quality._jump has no hardcoded "fewer than 3 reference days" rule: needs only >= 1 reference day, reports reference_days_used.

Fictional data only.
"""

from __future__ import annotations

import datetime as dt
import inspect
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, evolve, quality, reportpage, residual
from aib.ops.common import REL_TOL
from aib.workspace import Workspace


def _make_ws(tmp_path: Path, rows: list[dict], *, measure: dict | None = None, extra_world: dict | None = None) -> Workspace:
    pd.DataFrame(rows).to_csv(tmp_path / "sales.csv", index=False)
    (tmp_path / "project.yaml").write_text(yaml.safe_dump({
        "name": "fictional-shop", "lang": "en",
        "sources": {"sales": {"type": "csv", "path": "sales.csv", "date_columns": ["date"], "key": "order_id"}},
    }), encoding="utf-8")
    rev = measure or {"source": "sales", "date": "date", "column": "amount", "agg": "sum", "dimensions": ["region", "channel"]}
    (tmp_path / "model.yaml").write_text(yaml.safe_dump({
        "measures": {"rev": rev},
        "metrics": {"revenue": {"measure": "rev", "kind": "amount", "status": "confirmed"}},
        "dimensions": {"region": {"column": "region"}, "channel": {"column": "channel"}},
    }), encoding="utf-8")
    (tmp_path / "rules.yaml").write_text(yaml.safe_dump({"params": {}}), encoding="utf-8")
    world = {"entities": [], "mechanisms": [], "events": [], "actions": [], "findings": []}
    if extra_world:
        world.update(extra_world)
    (tmp_path / "world.yaml").write_text(yaml.safe_dump(world), encoding="utf-8")
    return Workspace(tmp_path)


def _one_row():
    return [{"order_id": "1", "date": "2026-03-01", "region": "North", "channel": "Online", "amount": 100.0}]


# ---------- A. aib note --from without reportpage.resolve ----------

def _note_ws(tmp_path):
    _make_ws(tmp_path, _one_row())
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    (run / "record.json").write_text(json.dumps({"cuts": [{"result": {"got": 5}}]}), encoding="utf-8")
    note_f = tmp_path / "n.yaml"
    note_f.write_text(yaml.safe_dump({"findings": [
        {"id": "n1", "numbers": {"has": "cuts.0.result.got", "lacks": {"path": "cuts.0.result.nope"}}}]}), encoding="utf-8")
    return run, note_f


def test_note_from_works_when_reportpage_has_no_resolve(tmp_path, capsys, monkeypatch):
    monkeypatch.delattr(reportpage, "resolve", raising=False)
    monkeypatch.delattr(reportpage, "_MISSING", raising=False)
    run, note_f = _note_ws(tmp_path)
    rc = cli.main(["note", "--workspace", str(tmp_path), "--from", str(run), "--file", str(note_f)])
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    out = json.loads(captured.out)
    assert out["ok"] is True and out["stored"] == 1
    assert out["missing_paths"] == [{"index": 0, "key": "lacks", "path": "cuts.0.result.nope"}]


def test_note_from_accepts_a_record_file_path_as_well_as_a_run_folder(tmp_path, capsys, monkeypatch):
    monkeypatch.delattr(reportpage, "resolve", raising=False)
    monkeypatch.delattr(reportpage, "_MISSING", raising=False)
    run, note_f = _note_ws(tmp_path)
    rc = cli.main(["note", "--workspace", str(tmp_path), "--from", str(run / "record.json"), "--file", str(note_f)])
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    out = json.loads(captured.out)
    assert [m["key"] for m in out["missing_paths"]] == ["lacks"]


def test_cli_does_not_reach_into_reportpage_for_path_lookup_and_matches_integration_helper_names():
    src = inspect.getsource(cli)
    assert "reportpage.resolve" not in src and "reportpage._MISSING" not in src
    assert cli._resolve_path({"a": [{"b": 1}]}, "a.0.b") == 1
    assert cli._resolve_path({"a": [{"b": 1}]}, "a.1.b") is cli._MISSING
    assert cli._resolve_path({"a": 1}, "a.b") is cli._MISSING


def test_note_from_missing_record_still_exits_nonzero_without_writing(tmp_path, capsys):
    _make_ws(tmp_path, _one_row())
    world_before = (tmp_path / "world.yaml").read_text(encoding="utf-8")
    empty = tmp_path / "runs" / "empty"
    empty.mkdir(parents=True)
    note_f = tmp_path / "n.yaml"
    note_f.write_text(yaml.safe_dump({"findings": [{"id": "n1"}]}), encoding="utf-8")
    rc = cli.main(["note", "--workspace", str(tmp_path), "--from", str(empty), "--file", str(note_f)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out["ok"] is False and out["error"] == "no_record"
    assert (tmp_path / "world.yaml").read_text(encoding="utf-8") == world_before


# ---------- S1. confirm without status: tests that can fail ----------

def test_confirm_without_status_records_an_explicit_empty_status_and_the_answer_verbatim(tmp_path):
    _make_ws(tmp_path, _one_row(), extra_world={"mechanisms": [{"id": "m1", "status": "proposed", "claim": {"en": "A"}}]})
    assert yaml.safe_load((tmp_path / "world.yaml").read_text(encoding="utf-8"))["mechanisms"][0]["status"] == "proposed"
    r = evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m1", "answer": "Yes, as written."})
    entry = yaml.safe_load((tmp_path / "world.yaml").read_text(encoding="utf-8"))["mechanisms"][0]
    assert "status" in entry and entry["status"] is None
    assert entry["answer"] == "Yes, as written."
    case = yaml.safe_load(Path(r["regression"]).read_text(encoding="utf-8"))
    assert case["expect"] == [{"status_of": "m1", "equals": None}]
    assert entry["status"] != "confirmed"


def test_confirm_with_explicit_status_regression_passes_then_fails_when_state_changes(tmp_path):
    _make_ws(tmp_path, _one_row(), extra_world={"mechanisms": [{"id": "m1", "status": "proposed", "claim": {"en": "A"}}]})
    evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m1", "answer": "ok", "status": "confirmed"})
    rows = evolve.regress(tmp_path)
    assert len(rows) == 1 and rows[0]["pass"] is True and rows[0]["detail"] == "status confirmed"
    world = yaml.safe_load((tmp_path / "world.yaml").read_text(encoding="utf-8"))
    world["mechanisms"][0]["status"] = "rejected"
    (tmp_path / "world.yaml").write_text(yaml.safe_dump(world), encoding="utf-8")
    rows = evolve.regress(tmp_path)
    assert rows[0]["pass"] is False and rows[0]["detail"] == "status rejected"


# ---------- S2. confirm_metric does not auto-fill "yes" ----------

def test_confirm_metric_with_denominator_does_not_invent_a_confirm_formula_answer(tmp_path, monkeypatch):
    _make_ws(tmp_path, _one_row())
    seen = {}

    def _fake_apply(ws_root, metric, answers, quote, today=None):
        seen["answers"] = dict(answers)
        return {"metric": metric, "denominator": answers.get(f"metric:{metric}:denominator"), "numerator": None}

    monkeypatch.setattr("aib.metric_def.apply_metric_definition", _fake_apply)
    evolve.apply(tmp_path, {"type": "confirm_metric", "metric": "rate", "denominator": "orders"})
    assert seen["answers"] == {"metric:rate:denominator": "orders"}
    assert not any(k.endswith(":confirm_formula") or k.endswith(":confirm_definition") for k in seen["answers"])
    assert "yes" not in seen["answers"].values()


def test_confirm_metric_passes_the_callers_own_confirmation_through_unchanged(tmp_path, monkeypatch):
    _make_ws(tmp_path, _one_row())
    seen = {}

    def _fake_apply(ws_root, metric, answers, quote, today=None):
        seen["answers"] = dict(answers)
        return {"metric": metric, "denominator": None, "numerator": None}

    monkeypatch.setattr("aib.metric_def.apply_metric_definition", _fake_apply)
    given = {"metric:rate:denominator": "orders", "metric:rate:confirm_formula": "no thanks"}
    evolve.apply(tmp_path, {"type": "confirm_metric", "metric": "rate", "denominator": "other", "answers": dict(given)})
    assert seen["answers"] == given


# ---------- S3 / S4. residual: tolerance actually used; unsupported is "not computed" ----------

def test_residual_closure_flags_reports_the_tolerance_it_used_when_none_given():
    flags = residual.closure_flags(10.0, [4.0, 6.0], 100.0, 110.0)
    assert flags["tol"] == pytest.approx(REL_TOL) and flags["tol"] == pytest.approx(1e-9)
    assert flags["closed"] is True
    explicit = residual.closure_flags(10.5, [10.0], 100.0, 100.0, tol=0.01)
    assert explicit["tol"] == pytest.approx(0.01)


def test_residual_compute_reports_the_tolerance_actually_used(tmp_path):
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "North", "channel": "Online", "amount": 100.0},
        {"order_id": "2", "date": "2026-03-02", "region": "North", "channel": "Online", "amount": 140.0},
    ]
    ws = _make_ws(tmp_path, rows)
    args = (ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 2, 23)), (dt.date(2026, 3, 2), dt.date(2026, 3, 2)), {})
    kw = dict(in_network_cells=[{"region": "North"}], in_network_dims=["region"])
    assert residual.compute(*args, **kw)["tol"] == pytest.approx(1e-9)
    assert residual.compute(*args, **kw, tol=1e-6)["tol"] == pytest.approx(1e-6)


def _unsupported_result(tmp_path):
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "North", "channel": "Online", "amount": 10.0},
        {"order_id": "2", "date": "2026-03-02", "region": "North", "channel": "Online", "amount": 20.0},
    ]
    meas = {"source": "sales", "date": "date", "column": "amount", "agg": "mean", "dimensions": ["region", "channel"],
            "additive_over": ["region"], "additivity": "non_additive"}
    ws = _make_ws(tmp_path, rows, measure=meas)
    return residual.compute(ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 2, 23)),
                            (dt.date(2026, 3, 2), dt.date(2026, 3, 2)), {})


def test_residual_unsupported_says_unsupported_and_not_closed_false(tmp_path):
    res = _unsupported_result(tmp_path)
    assert res["kind"] == "not_additive"
    assert res["reach"] == "unsupported"
    assert res["closed"] is None
    assert res["tol"] is None
    assert all(res["sets"][n]["value"] is None for n in "ABCDE")


def test_residual_supported_result_has_no_unsupported_reach(tmp_path):
    rows = [
        {"order_id": "1", "date": "2026-02-23", "region": "North", "channel": "Online", "amount": 100.0},
        {"order_id": "2", "date": "2026-03-02", "region": "North", "channel": "Online", "amount": 140.0},
    ]
    ws = _make_ws(tmp_path, rows)
    res = residual.compute(ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 2, 23)),
                           (dt.date(2026, 3, 2), dt.date(2026, 3, 2)), {},
                           in_network_cells=[{"region": "North"}], in_network_dims=["region"])
    assert res.get("reach") != "unsupported"
    assert res["closed"] is True


# ---------- S9. quality._jump: only the mathematical minimum ----------

def _daily_rows(start: dt.date, days: int, amount=100.0):
    return [{"order_id": f"o{i}", "date": (start + dt.timedelta(days=i)).isoformat(), "region": "North",
             "channel": "Online", "amount": amount} for i in range(days)]


def _assess(ws):
    return quality.assess(ws, "revenue", (dt.date(2026, 2, 23), dt.date(2026, 3, 1)),
                          (dt.date(2026, 3, 2), dt.date(2026, 3, 8)), {}, jump_lookback_weeks=8, top_rows=5)


def test_jump_with_one_reference_day_is_computed_and_says_how_many_days_it_used(tmp_path):
    # data starts 2026-02-23, so 2026-03-02 has exactly one same-weekday reference day (02-23)
    ws = _make_ws(tmp_path, _daily_rows(dt.date(2026, 2, 23), 14, amount=100.0))
    val = next(c for c in _assess(ws)["checks"] if c["check"] == "daily_value_steady")
    day = next((d for d in val["days"] if d["day"] == "2026-03-02"), None)
    assert day is not None, val["not_computed"]
    assert day["reference_days_used"] == 1
    assert day["usual"] == pytest.approx(100.0) and day["ratio"] == pytest.approx(1.0)
    assert not any(x.get("day") == "2026-03-02" for x in val["not_computed"])


def test_jump_with_no_reference_day_is_not_computable_with_a_reason_and_a_count(tmp_path):
    ws = _make_ws(tmp_path, _daily_rows(dt.date(2026, 2, 23), 14, amount=100.0))
    val = next(c for c in _assess(ws)["checks"] if c["check"] == "daily_value_steady")
    nc = next((x for x in val["not_computed"] if x.get("day") == "2026-02-23"), None)
    assert nc is not None
    assert nc["reason"] == "no_reference_days"
    assert nc["reference_days_used"] == 0
    assert not any(d["day"] == "2026-02-23" for d in val["days"])


def test_jump_reports_the_count_for_every_day_and_never_judges_whether_it_is_enough(tmp_path):
    ws = _make_ws(tmp_path, _daily_rows(dt.date(2025, 12, 29), 70, amount=100.0))  # 8 same-weekday days before every checked day
    res = _assess(ws)
    for name in ("daily_volume_steady", "daily_value_steady"):
        chk = next(c for c in res["checks"] if c["check"] == name)
        assert chk["days"], name
        assert all(d.get("reference_days_used") == 8 for d in chk["days"])
        assert not any(k in d for d in chk["days"] for k in ("enough", "sufficient", "reliable", "ok", "pass", "status"))
    text = json.dumps(res, default=str)
    assert "fewer_than_3" not in text
    assert "_jump" in inspect.getsource(quality) and "< 3" not in inspect.getsource(quality._jump)
