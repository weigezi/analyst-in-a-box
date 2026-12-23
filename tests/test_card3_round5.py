"""Card 3 round 5 (Judge re-review of 8d0ed4c).

A   note --from accepts bracket notation (cuts[0].result.got) as well as dot notation (cuts.0.result.got).
B   aib/paths.py is the one shared helper for both notations; cli.py uses it.
C   quality typical_change needs only 1 past change (no "fewer than 3" rule) and says how many periods it used;
    with none it is undefined with a reason.
S1  confirm / confirm_metric without a status write no status expectation (it used to compare None with None and pass).

Fictional data only.
"""
from __future__ import annotations

import datetime as dt
import inspect
import json
import statistics
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, evolve, quality

try:  # on a commit without aib/paths.py the tests below fail one by one instead of the file failing to import
    from aib import paths
except ImportError:
    paths = None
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


def _weekly_rows():
    """70 fictional days from 2025-12-29; each week is a bit bigger than the last, so past changes differ."""
    start = dt.date(2025, 12, 29)
    return [{"order_id": f"o{i}", "date": (start + dt.timedelta(days=i)).isoformat(), "region": "North",
             "channel": "Online", "amount": 100.0 + 5.0 * (i // 7) ** 2} for i in range(70)]


def _week(k):
    s = dt.date(2025, 12, 29) + dt.timedelta(days=7 * k)
    return (s, s + dt.timedelta(days=6))


def _assess(ws, pairs):
    return quality.assess(ws, "revenue", _week(7), _week(8), {}, pairs=pairs, jump_lookback_weeks=8, top_rows=5)


def _single_row_check(res):
    return next(c for c in res["checks"] if c["check"] == "no_single_row_dominates")


# ---------- B. paths.py: one helper for dot and bracket notation ----------

REC = {"cuts": [{"result": {"got": 5, "x.y": 7}}, {"result": {"got": 6}}], "a": {"0": "zero"}, "m": [[1, 2], [3, 4]]}


@pytest.mark.parametrize("path, expected", [
    ("cuts.0.result.got", [ "cuts", 0, "result", "got"]),
    ("cuts[0].result.got", ["cuts", 0, "result", "got"]),
    ('cuts[0].result["x.y"]', ["cuts", 0, "result", "x.y"]),
    ("cuts[0].result['got']", ["cuts", 0, "result", "got"]),
    ("m[1][0]", ["m", 1, 0]),
    ("[0].x", [0, "x"]),
])
def test_paths_parse_gives_the_same_steps_for_both_notations(path, expected):
    assert paths.parse(path) == expected


@pytest.mark.parametrize("path, expected", [
    ("cuts.0.result.got", 5), ("cuts[0].result.got", 5), ("cuts[1].result.got", 6),
    ('cuts[0].result["x.y"]', 7), ("m[1][0]", 3), ("m.1.0", 3), ("a.0", "zero"), ("a[0]", "zero"),
])
def test_paths_resolve_finds_existing_values_in_either_notation(path, expected):
    assert paths.resolve(REC, path) == expected


@pytest.mark.parametrize("path", [
    "cuts[2].result.got", "cuts.2.result.got", "cuts[0].result.nope", "cuts.result", "m[0][5]", "a.b",
    "", "cuts[", "cuts[0", "cuts..result", "cuts.", "cuts[x]", "cuts[-1]", 'cuts["0]', "cuts[0]result",
])
def test_paths_resolve_says_missing_for_absent_or_malformed_paths_and_never_raises(path):
    assert paths.resolve(REC, path) is paths.MISSING
    assert paths.is_missing(paths.resolve(REC, path))


@pytest.mark.parametrize("path", ["", "cuts[", "cuts..result", "cuts.", "cuts[x]", "cuts[-1]", 'cuts["0]'])
def test_paths_parse_rejects_malformed_paths_with_a_named_error(path):
    with pytest.raises(paths.PathError):
        paths.parse(path)


def test_paths_a_present_none_or_falsy_value_is_not_missing():
    rec = {"a": [None, 0, ""]}
    assert [paths.resolve(rec, f"a[{i}]") for i in range(3)] == [None, 0, ""]


def test_cli_uses_the_shared_paths_helper(monkeypatch):
    assert cli._MISSING is paths.MISSING
    monkeypatch.setattr(paths, "resolve", lambda obj, path: ("via paths.resolve", obj, path))
    assert cli._resolve_path({"a": 1}, "a") == ("via paths.resolve", {"a": 1}, "a")


# ---------- A. note --from accepts bracket notation too ----------

def test_cli_resolve_path_finds_an_existing_path_written_with_brackets():
    assert cli._resolve_path({"cuts": [{"result": {"got": 5}}]}, "cuts[0].result.got") == 5
    assert cli._resolve_path({"cuts": [{"result": {"got": 5}}]}, 'cuts[0].result["got"]') == 5
    assert cli._resolve_path({"cuts": [{"result": {"got": 5}}]}, "cuts[1].result.got") is cli._MISSING


def test_note_from_reports_only_the_really_missing_paths_for_dot_and_bracket_forms(tmp_path, capsys):
    pd.DataFrame(_one_row()).to_csv(tmp_path / "sales.csv", index=False)
    (tmp_path / "world.yaml").write_text(yaml.safe_dump({"findings": []}), encoding="utf-8")
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    (run / "record.json").write_text(json.dumps({"cuts": [{"result": {"got": 5}}]}), encoding="utf-8")
    note_f = tmp_path / "n.yaml"
    note_f.write_text(yaml.safe_dump({"findings": [{"id": "n1", "numbers": {
        "dot": "cuts.0.result.got", "bracket": "cuts[0].result.got", "quoted": {"path": 'cuts[0].result["got"]'},
        "lacks_dot": "cuts.1.result.got", "lacks_bracket": "cuts[1].result.got"}}]}), encoding="utf-8")
    rc = cli.main(["note", "--workspace", str(tmp_path), "--from", str(run), "--file", str(note_f)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["ok"] is True
    assert sorted(m["key"] for m in out["missing_paths"]) == ["lacks_bracket", "lacks_dot"]


# ---------- C. typical_change needs only 1 past change and says how many periods it used ----------

def test_typical_change_with_one_past_change_gives_a_value_and_says_one_period_used(tmp_path):
    ws = _make_ws(tmp_path, _weekly_rows())
    res = _assess(ws, pairs=[(_week(6), _week(5))])
    sr = _single_row_check(res)
    assert sr["typical_change_periods_used"] == 1
    assert sr["typical_change_status"] == "computed"
    assert sr["typical_change"] == pytest.approx(0.0)  # one change: its median absolute deviation is 0
    assert "typical_change_note" not in sr


def test_typical_change_with_two_and_three_past_changes_reports_the_count_and_the_mad_value(tmp_path):
    ws = _make_ws(tmp_path, _weekly_rows())
    pairs = [(_week(k), _week(k - 1)) for k in (2, 3, 4)]
    changes = [ws.total("revenue", w, {}) - ws.total("revenue", b, {}) for w, b in pairs]
    for n in (2, 3):
        sr = _single_row_check(_assess(ws, pairs=pairs[:n]))
        vals = changes[:n]
        med = statistics.median(vals)
        assert sr["typical_change_periods_used"] == n
        assert sr["typical_change"] == pytest.approx(1.4826 * statistics.median(abs(v - med) for v in vals))
        assert sr["typical_change"] > 0


def test_typical_change_with_no_past_change_is_undefined_with_a_reason_and_a_zero_count(tmp_path):
    ws = _make_ws(tmp_path, _weekly_rows())
    sr = _single_row_check(_assess(ws, pairs=()))
    assert sr["typical_change"] is None
    assert sr["typical_change_status"] == "undefined"
    assert sr["typical_change_periods_used"] == 0
    assert sr["typical_change_note"].startswith("not computed") and "no past change" in sr["typical_change_note"]


def test_typical_change_counts_past_windows_it_could_not_compute_instead_of_hiding_them(tmp_path, monkeypatch):
    ws = _make_ws(tmp_path, _weekly_rows())
    bad = _week(3)
    real_total = ws.total

    def _total(metric, w, filters=None, copies=None):
        if w == bad:
            raise RuntimeError("cannot compute")
        return real_total(metric, w, filters, copies)

    monkeypatch.setattr(ws, "total", _total)
    d = quality.typical_change_detail(ws, "revenue", [(_week(2), _week(1)), (bad, _week(2))], {})
    assert d["periods_used"] == 1 and d["periods_not_computed"] == 1 and d["status"] == "computed"
    d0 = quality.typical_change_detail(ws, "revenue", [(bad, _week(2))], {})
    assert d0["status"] == "undefined" and d0["value"] is None and d0["periods_used"] == 0 and d0["periods_not_computed"] == 1
    assert d0["reason"].startswith("not computed")


def test_quality_has_no_minimum_period_count_rule_for_typical_change(tmp_path):
    ws = _make_ws(tmp_path, _weekly_rows())
    d = quality.typical_change_detail(ws, "revenue", [(_week(2), _week(1))], {})
    assert d["status"] == "computed" and d["periods_used"] == 1 and d["value"] is not None


# ---------- S1. confirm without a status writes no no-op expectation ----------

def test_confirm_without_status_writes_no_expectation_and_regress_replays_nothing(tmp_path):
    _make_ws(tmp_path, _one_row(), extra_world={"mechanisms": [{"id": "m1", "status": "proposed", "claim": {"en": "A"}}]})
    r = evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m1", "answer": "Yes, as written."})
    case = yaml.safe_load(Path(r["regression"]).read_text(encoding="utf-8"))
    assert case["expect"] == []
    assert evolve.regress(tmp_path) == []  # nothing is replayed, so nothing can pass by comparing None with None


def test_confirm_metric_without_status_writes_no_status_expectation(tmp_path, monkeypatch):
    _make_ws(tmp_path, _one_row())
    monkeypatch.setattr("aib.metric_def.apply_metric_definition",
                        lambda ws_root, metric, answers, quote, today=None: {"metric": metric, "denominator": None, "numerator": None})
    r = evolve.apply(tmp_path, {"type": "confirm_metric", "metric": "revenue", "answers": {"metric:revenue:confirm_formula": "Yes."}})
    case = yaml.safe_load(Path(r["regression"]).read_text(encoding="utf-8"))
    assert not any("status_of" in e for e in case["expect"])


def test_confirm_with_a_status_still_writes_an_expectation_that_bites(tmp_path):
    _make_ws(tmp_path, _one_row(), extra_world={"mechanisms": [{"id": "m1", "status": "proposed", "claim": {"en": "A"}}]})
    r = evolve.apply(tmp_path, {"type": "confirm", "bucket": "mechanisms", "id": "m1", "answer": "ok", "status": "confirmed"})
    assert yaml.safe_load(Path(r["regression"]).read_text(encoding="utf-8"))["expect"] == [{"status_of": "m1", "equals": "confirmed"}]
    rows = evolve.regress(tmp_path)
    assert len(rows) == 1 and rows[0]["status"] == "pass"
