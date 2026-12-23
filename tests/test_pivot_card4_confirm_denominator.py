"""Card 4 follow-up, review items: a change of denominator with no boolean confirmed answer never rewrites the
source or the reason of a formula that was already confirmed; the change is written to the history and reported as
evidence (formula, old denominator, new denominator). Nothing is blocked and no status is changed on its own.
Neutral invented data only.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
import yaml

from aib import evolve, metric_def

TODAY = "2026-01-02"
ORIG_SOURCE = {"kind": "user", "date": "2025-12-01", "quote": "original words"}
ORIG_REASON = {"en": "confirmed by user before first use", "zh": "首次使用前经人确认"}
DEN = {"metric:rate_a:denominator": "visits"}

NO_BOOLEAN = [
    pytest.param("no", id="no"), pytest.param("否", id="fou"), pytest.param("yes", id="yes"),
    pytest.param("是", id="shi"), pytest.param({"foo": "bar"}, id="foo-bar"), pytest.param(0, id="zero"),
    pytest.param([], id="empty-list"), pytest.param({}, id="empty-dict"), pytest.param(None, id="None"),
    pytest.param("\u200b", id="zero-width-space"),
]


def _root(tmp_path, *, status="confirmed", name="ws"):
    root = tmp_path / name
    root.mkdir(parents=True)
    rate = {"label": "Rate A", "kind": "ratio", "numerator": "amount", "denominator": "qty"}
    if status == "confirmed":
        rate.update(status="confirmed", source=dict(ORIG_SOURCE), status_reason=dict(ORIG_REASON))
    elif status is not None:
        rate.update(status=status, source={"kind": "formula"})
    (root / "model.yaml").write_text(yaml.safe_dump({"metrics": {
        "qty": {"label": "Qty", "unit": "count"}, "visits": {"label": "Visits", "unit": "count"},
        "amount": {"label": "Amount", "unit": "currency"}, "rate_a": rate}}, allow_unicode=True, sort_keys=False),
        encoding="utf-8")
    return root


def _rate(root):
    return yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))["metrics"]["rate_a"]


def _apply(root, answers, quote="switch to visits"):
    return metric_def.apply_metric_definition(root, "rate_a", answers, quote, today=TODAY)


CHANGE = {"formula": "rate_a", "old_denominator": "qty", "new_denominator": "visits"}


def _changes(out):
    return [{k: c[k] for k in CHANGE} for c in out["denominator_changes_on_confirmed"]]


def test_only_a_denominator_on_a_confirmed_ratio_keeps_its_source_and_reason(tmp_path):
    root = _root(tmp_path)
    out = _apply(root, dict(DEN))
    saved = _rate(root)
    assert saved["status"] == "confirmed" and out["status"] == "confirmed"  # no status change of its own
    assert saved["source"] == ORIG_SOURCE and saved["status_reason"] == ORIG_REASON
    assert saved["denominator"] == "visits"
    assert saved["history"][-1]["quote"] == "switch to visits" and saved["history"][-1]["answers"] == DEN
    assert _changes(out) == [CHANGE]
    assert out["denominator_changes_on_confirmed"][0]["note"]


@pytest.mark.parametrize("value", NO_BOOLEAN)
def test_a_denominator_beside_something_that_is_not_a_boolean_is_the_same_case(tmp_path, value):
    root = _root(tmp_path)
    out = _apply(root, {**DEN, "confirmed": value}, quote="否")
    saved = _rate(root)
    assert saved["status"] == "confirmed"  # a word is not a rejection either
    assert saved["source"] == ORIG_SOURCE and saved["status_reason"] == ORIG_REASON
    assert saved["history"][-1]["quote"] == "否" and saved["history"][-1]["answers"]["confirmed"] == value
    assert saved["answered"] == value
    assert _changes(out) == [CHANGE]


def test_the_same_denominator_again_reports_no_change_and_keeps_the_source(tmp_path):
    root = _root(tmp_path)
    out = _apply(root, {"metric:rate_a:denominator": "qty"})
    assert out["denominator_changes_on_confirmed"] == []
    assert _rate(root)["source"] == ORIG_SOURCE and _rate(root)["history"][-1]["quote"] == "switch to visits"


def test_an_unconfirmed_ratio_keeps_its_source_when_only_the_denominator_is_answered(tmp_path):
    root = _root(tmp_path, status="proposed")
    out = _apply(root, dict(DEN))
    saved = _rate(root)
    assert saved["status"] == "proposed" and saved["source"] == {"kind": "formula"}
    assert saved["history"][-1]["quote"] == "switch to visits" and saved["denominator"] == "visits"
    assert out["denominator_changes_on_confirmed"] == []  # it was never confirmed


def test_a_boolean_answer_still_records_the_person_as_the_source(tmp_path):
    root = _root(tmp_path)
    out = _apply(root, {**DEN, "confirmed": True})
    saved = _rate(root)
    assert saved["status"] == "confirmed" and saved["source"]["quote"] == "switch to visits"
    assert out["denominator_changes_on_confirmed"] == []  # the change came with its own confirmation
    root2 = _root(tmp_path, name="rej")
    assert _apply(root2, {"confirmed": False})["status"] == "rejected"
    assert _rate(root2)["source"]["quote"] == "switch to visits"


def test_the_correction_command_follows_the_same_rule(tmp_path):
    root = _root(tmp_path)
    res = evolve.apply(root, {"type": "confirm_metric", "metric": "rate_a", "quote": "switch to visits",
                              "denominator": "visits"}, today=dt.date(2026, 1, 2))
    saved = _rate(root)
    assert saved["status"] == "confirmed" and saved["source"] == ORIG_SOURCE and saved["status_reason"] == ORIG_REASON
    assert saved["history"][-1]["quote"] == "switch to visits"
    assert res["target"] == "rate_a"


def test_a_ratio_with_no_status_written_down_leaves_a_trace_in_the_notes_and_the_evidence(tmp_path):
    root = _root(tmp_path, status=None)
    out = _apply(root, {})
    assert out["status"] is None and out["confirmation"]["status_on_record"] is None
    ws = SimpleNamespace(metrics=yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))["metrics"])
    notes = {n["metric"]: n for n in metric_def.unconfirmed_formula_notes(ws, "rate_a")}
    assert notes["rate_a"]["status"] is None and notes["rate_a"]["reason"]
    assert "qty" not in notes and "amount" not in notes  # a plain metric with no status is just a definition
