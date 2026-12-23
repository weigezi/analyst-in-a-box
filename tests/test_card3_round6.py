"""Card 3 round 6: evolve.apply writes only expectations that regress can run.

A correction used to add slot / actions_include expectations that regress can never replay (always not_run), so every
correction made `regress` exit 1. Now such a wanted check goes to `pending_checks` beside the expectations ("needs a
check method"): it is reported, never counted as a regression, never passes or fails. regress itself is not more
lenient: a not_run expectation still counts as not passed.

Fictional data only.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, evolve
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


def _case(result):
    return yaml.safe_load(Path(result["regression"]).read_text(encoding="utf-8"))


def _regress_cli(tmp_path, capsys):
    rc = cli.main(["regress", "--workspace", str(tmp_path)])
    return rc, json.loads(capsys.readouterr().out)


def _mech_ws(tmp_path):
    return _make_ws(tmp_path, _one_row(), extra_world={"mechanisms": [{"id": "m1", "status": "confirmed", "claim": {"en": "A"}}]})


CORRECTIONS_WITH_NO_RUNNABLE_CHECK = [
    {"type": "add_mechanism", "slot": "region=North", "quote": "storm that week", "entry": {"claim": {"en": "Storm"}}},
    {"type": "add_event", "slot": "region=North", "quote": "storm that week", "entry": {"claim": {"en": "Storm"}}},
    {"type": "add_action", "quote": "check the north store", "entry": {"claim": {"en": "Check north"}}},
    {"type": "retire", "bucket": "mechanisms", "id": "m1", "slot": "region=North", "reason": "no longer true"},
]


# ---------- apply writes no expectation that regress cannot run ----------

@pytest.mark.parametrize("correction", CORRECTIONS_WITH_NO_RUNNABLE_CHECK, ids=lambda c: c["type"])
def test_apply_writes_no_expectation_that_regress_can_only_report_as_not_run(tmp_path, correction):
    _mech_ws(tmp_path)
    r = evolve.apply(tmp_path, dict(correction))
    rows = evolve.regress(tmp_path)
    assert [x for x in rows if x["status"] == "not_run"] == [], [x["expect"] for x in rows]
    assert not any("unknown expectation" in x["detail"] for x in rows)
    for e in _case(r)["expect"]:
        assert not ({"slot", "first_cut", "actions_include"} & set(e)), e


def test_a_fresh_correction_does_not_make_regress_exit_nonzero(tmp_path, capsys):
    _mech_ws(tmp_path)
    for c in CORRECTIONS_WITH_NO_RUNNABLE_CHECK[:3]:
        evolve.apply(tmp_path, dict(c))
    evolve.apply(tmp_path, {"type": "set_param", "name": "lookback", "value": 8, "quote": "use 8 weeks"})
    rc, out = _regress_cli(tmp_path, capsys)
    assert rc == 0 and out["not_run"] == 0
    assert out["total"] == out["passed"] == 1  # only the set_param check is a regression


def test_add_scope_without_a_run_does_not_write_a_check_that_can_only_fail(tmp_path):
    _make_ws(tmp_path, _one_row())
    r = evolve.apply(tmp_path, {"type": "add_scope", "quote": "north only",
                                "entry": {"id": "north", "include": {"region": ["North"]}}})
    assert _case(r)["expect"] == []
    assert evolve.regress(tmp_path) == []


def test_add_scope_with_a_full_run_still_writes_its_real_expectation(tmp_path):
    _make_ws(tmp_path, _one_row())
    run = {"metric": "revenue", "current": ["2026-03-02", "2026-03-08"], "base": ["2026-02-23", "2026-03-01"]}
    r = evolve.apply(tmp_path, {"type": "add_scope", "quote": "north only", "run": run,
                                "entry": {"id": "north", "include": {"region": ["North"]}}})
    kinds = [next(iter(e)) for e in _case(r)["expect"]]
    assert kinds == ["scope_resolves_to_same_rows"]
    assert _case(r).get("pending_checks") is None


# ---------- a correction with a runnable check still gets a real expectation that bites ----------

def test_set_param_still_writes_an_expectation_that_fails_when_the_state_is_wrong(tmp_path):
    _make_ws(tmp_path, _one_row())
    r = evolve.apply(tmp_path, {"type": "set_param", "name": "lookback", "value": 8, "quote": "use 8 weeks"})
    assert _case(r)["expect"] == [{"param": "lookback", "equals": 8}]
    rows = evolve.regress(tmp_path)
    assert len(rows) == 1 and rows[0]["pass"] is True and rows[0]["status"] == "pass"
    rules = yaml.safe_load((tmp_path / "rules.yaml").read_text(encoding="utf-8"))
    rules["params"]["lookback"]["value"] = 4
    (tmp_path / "rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    rows = evolve.regress(tmp_path)
    assert rows[0]["pass"] is False and rows[0]["status"] == "fail"


def test_retire_with_a_slot_keeps_its_status_expectation_and_it_bites(tmp_path):
    _mech_ws(tmp_path)
    r = evolve.apply(tmp_path, {"type": "retire", "bucket": "mechanisms", "id": "m1", "slot": "region=North", "reason": "gone"})
    assert _case(r)["expect"] == [{"status_of": "m1", "equals": "retired"}]
    assert [x["pass"] for x in evolve.regress(tmp_path)] == [True]
    world = yaml.safe_load((tmp_path / "world.yaml").read_text(encoding="utf-8"))
    world["mechanisms"][0]["status"] = "confirmed"
    (tmp_path / "world.yaml").write_text(yaml.safe_dump(world), encoding="utf-8")
    assert [x["pass"] for x in evolve.regress(tmp_path)] == [False]


# ---------- guard: regress is not more lenient ----------

def test_regress_still_counts_not_run_as_not_passed(tmp_path, capsys):
    _make_ws(tmp_path, _one_row())
    (tmp_path / "regressions").mkdir()
    (tmp_path / "regressions" / "old.yaml").write_text(yaml.safe_dump(
        {"id": "old", "expect": [{"slot": "region=North", "cites": "m1"}, {"actions_include": "a1"}]}), encoding="utf-8")
    rows = evolve.regress(tmp_path)
    assert [x["status"] for x in rows] == ["not_run", "not_run"]
    assert [x["pass"] for x in rows] == [False, False]
    rc, out = _regress_cli(tmp_path, capsys)
    assert rc == 1 and out["not_run"] == 2 and out["passed"] == 0


def test_pending_items_never_make_a_failing_or_not_run_case_pass(tmp_path, capsys):
    _make_ws(tmp_path, _one_row())
    evolve.apply(tmp_path, {"type": "add_action", "quote": "check north", "entry": {"claim": {"en": "Check north"}}})
    (tmp_path / "regressions" / "old.yaml").write_text(yaml.safe_dump(
        {"id": "old", "expect": [{"first_cut": "region"}]}), encoding="utf-8")
    rc, out = _regress_cli(tmp_path, capsys)
    assert rc == 1 and out["not_run"] == 1 and out["pending_checks"] == 1


# ---------- the "needs a check method" item is visible ----------

def test_apply_reports_the_pending_check_and_keeps_it_outside_the_expectations(tmp_path):
    _mech_ws(tmp_path)
    r = evolve.apply(tmp_path, {"type": "add_mechanism", "slot": "region=North", "quote": "storm that week",
                                "entry": {"id": "mech_storm", "claim": {"en": "Storm"}}})
    assert len(r["pending_checks"]) == 1
    p = r["pending_checks"][0]
    assert p["status"] == "needs_check_method"
    assert p["wanted"] == {"slot": "region=North", "cites": "mech_storm"}
    assert "check method" in p["why"]
    case = _case(r)
    assert case["expect"] == [] and case["pending_checks"] == r["pending_checks"]


def test_regress_output_lists_pending_checks_apart_from_the_regression_rows(tmp_path, capsys):
    _mech_ws(tmp_path)
    evolve.apply(tmp_path, {"type": "add_mechanism", "slot": "region=North", "quote": "storm that week",
                            "entry": {"id": "mech_storm", "claim": {"en": "Storm"}}})
    evolve.apply(tmp_path, {"type": "set_param", "name": "lookback", "value": 8, "quote": "use 8 weeks"})
    listed = evolve.pending_checks(tmp_path)
    assert len(listed) == 1 and listed[0]["wanted"]["cites"] == "mech_storm" and listed[0]["case"].endswith("mech_storm")
    rc, out = _regress_cli(tmp_path, capsys)
    assert out["pending_checks"] == 1 and out["pending"] == listed
    assert out["total"] == 1 and len(out["rows"]) == 1  # the pending item is not a regression row
    assert rc == 0


# ---------- confirm_metric: only an explicit human answer confirms ----------

def _ratio_ws(tmp_path):
    ws = _make_ws(tmp_path, _one_row())
    model = yaml.safe_load((tmp_path / "model.yaml").read_text(encoding="utf-8"))
    model["metrics"]["heads"] = {"measure": "rev", "kind": "amount", "unit": "count", "role": "quantity", "status": "confirmed"}
    model["metrics"]["rate_x"] = {"kind": "ratio", "numerator": "revenue", "denominator": "heads", "unit": "currency",
                                  "source": {"kind": "formula"}, "status": "proposed"}
    (tmp_path / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return ws


def _status(tmp_path, metric="rate_x"):
    return yaml.safe_load((tmp_path / "model.yaml").read_text(encoding="utf-8"))["metrics"][metric]["status"]


@pytest.mark.parametrize("extra", [
    {}, {"answers": {}}, {"answers": None}, {"answers": {"metric:rate_x:confirm_formula": ""}},
    {"answers": {"metric:rate_x:confirm_formula": "   ", "metric:rate_x:confirm_definition": None}},
], ids=["no_answers", "empty_answers", "answers_none", "blank_answer", "blank_and_none"])
def test_confirm_metric_called_with_no_explicit_answer_leaves_the_metric_unconfirmed(tmp_path, extra):
    _ratio_ws(tmp_path)
    r = evolve.apply(tmp_path, {"type": "confirm_metric", "metric": "rate_x", "quote": "denominator is heads",
                                "denominator": "heads", **extra})
    assert _status(tmp_path) == "proposed"
    assert r["metric_confirmed"] is False and r["reason"].startswith("not confirmed")
    assert r["correction"]["metric_confirmed"] is False
    assert _case(r)["expect"] == [] and evolve.regress(tmp_path) == []


def test_confirm_metric_with_no_answer_does_not_even_call_the_definition_writer(tmp_path, monkeypatch):
    _make_ws(tmp_path, _one_row())
    called = []
    monkeypatch.setattr("aib.metric_def.apply_metric_definition", lambda *a, **k: called.append(1) or {})
    evolve.apply(tmp_path, {"type": "confirm_metric", "metric": "rate", "denominator": "orders"})
    assert called == []


def test_confirm_metric_with_an_explicit_answer_still_confirms_and_writes_a_biting_expectation(tmp_path):
    _ratio_ws(tmp_path)
    r = evolve.apply(tmp_path, {"type": "confirm_metric", "metric": "rate_x", "quote": "denominator is heads",
                                "denominator": "heads", "answers": {"metric:rate_x:confirm_formula": "yes"}})
    assert _status(tmp_path) == "confirmed" and "metric_confirmed" not in r
    assert {"status_of": "rate_x", "equals": "confirmed"} in _case(r)["expect"]
    assert [x["pass"] for x in evolve.regress(tmp_path)] == [True, True]
    model = yaml.safe_load((tmp_path / "model.yaml").read_text(encoding="utf-8"))
    model["metrics"]["rate_x"]["status"] = "proposed"
    (tmp_path / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    assert not all(x["pass"] for x in evolve.regress(tmp_path))
