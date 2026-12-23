"""Abstract acceptance checks for the four analysis-product cards.

Fixtures use invented labels only. No exam-question field names, dimension values,
or narrative expected answers.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import explanation_cells, metric_def, waterfall
from aib.evolve import apply as evolve_apply
from aib.run import run
from aib.workspace import Workspace

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws


# ---------- Card 1: metric definition on first use ----------


def test_unconfirmed_metric_stops_before_main_decomposition(tmp_path):
    df = pair([{"region": "a", "amount_base": 100, "amount_cur": 80},
               {"region": "b", "amount_base": 50, "amount_cur": 40}])
    root = write_ws(tmp_path / "m1", df, explored=False)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["metrics"]["amount_per_head"] = {
        "label": {"en": "Amount per head", "zh": "人均金额"},
        "kind": "ratio", "numerator": "amount", "denominator": "amount",
        "unit": "currency", "source": {"kind": "formula", "ref": "templates/formulas/orders.yaml"},
        "status": "proposed", "status_reason": {"en": "not yet confirmed by user", "zh": "尚未经人确认"},
    }
    # Give a proper count denominator candidate.
    model["metrics"]["heads"] = {
        "label": {"en": "Heads", "zh": "人数"}, "measure": model["metrics"]["amount"]["measure"],
        "unit": "count", "role": "quantity", "status": "confirmed",
        "source": {"kind": "user", "date": "2026-01-01", "quote": "heads"},
    }
    model["metrics"]["amount_per_head"]["denominator"] = "heads"
    (root / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    ws = Workspace(root)
    with pytest.raises(metric_def.MetricDefinitionNeeded) as ei:
        run(ws, {"metric": "amount_per_head", "current": list(CUR), "base": list(BASE), "gate": "regress"},
            write=False, gate_caller="regress")
    assert ei.value.error_id == "metric_definition_needed"
    ids = {q["id"] for q in ei.value.questions}
    assert "metric:amount_per_head:denominator" in ids
    dens = [o["value"] for o in ei.value.questions[0]["options"]]
    assert "heads" in dens
    assert "other" in dens  # formula pack must not hide other reasonable denominators


def test_confirmed_metric_reused_without_asking(tmp_path):
    df = pair([{"region": "a", "amount_base": 100, "amount_cur": 120}])
    root = write_ws(tmp_path / "m1ok", df, explored=False)
    s = run(root, {"metric": "amount", "current": list(CUR), "base": list(BASE), "gate": "regress"},
            write=False, gate_caller="regress")
    assert s["metric"] == "amount"
    assert s.get("cuts") is not None


def test_confirm_metric_correction_then_run(tmp_path):
    df = pair([{"region": "a", "amount_base": 100, "amount_cur": 80},
               {"region": "b", "amount_base": 50, "amount_cur": 40}])
    root = write_ws(tmp_path / "m1c", df, explored=False)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["metrics"]["heads"] = {
        "label": {"en": "Heads", "zh": "人数"}, "measure": model["metrics"]["amount"]["measure"],
        "unit": "count", "role": "quantity", "status": "confirmed",
        "source": {"kind": "user", "date": "2026-01-01", "quote": "heads"},
    }
    model["metrics"]["rate_x"] = {
        "label": {"en": "Rate X", "zh": "比率X"}, "kind": "ratio",
        "numerator": "amount", "denominator": "heads", "unit": "currency",
        "source": {"kind": "formula"}, "status": "proposed",
        "status_reason": {"en": "not yet confirmed by user", "zh": "尚未经人确认"},
    }
    (root / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    evolve_apply(root, {
        "type": "confirm_metric", "metric": "rate_x", "quote": "denominator is heads",
        "denominator": "heads", "answers": {"metric:rate_x:confirm_formula": "yes"},
    })
    ws = Workspace(root)
    assert ws.metrics["rate_x"]["status"] == "confirmed"
    assert ws.metrics["rate_x"]["denominator"] == "heads"
    # Must not raise MetricDefinitionNeeded
    s = run(ws, {"metric": "rate_x", "current": list(CUR), "base": list(BASE), "gate": "regress"},
            write=False, gate_caller="regress")
    assert s["metric"] == "rate_x"


def test_counterexample_not_always_quantity_denominator():
    """Rule is 'ask on first use', not 'always switch the denominator to quantity'."""
    qs = metric_def.definition_questions(
        SimpleNamespace(lang="en", metrics={
            "per_id": {"label": "Per unit", "kind": "ratio", "numerator": "amount", "denominator": "id_count",
                       "status": "proposed"},
            "id_count": {"label": "Ids", "unit": "count", "status": "confirmed"},
            "qty": {"label": "Qty", "unit": "count", "role": "quantity", "status": "confirmed"},
        }),
        "per_id",
    )
    dens = [o["value"] for o in qs[0]["options"]]
    assert dens[0] == "id_count"  # pack suggestion stays visible
    assert "qty" in dens


# ---------- Card 2: what counts as a main problem ----------


class _Ws:
    """Minimal workspace stand-in that only supplies params via defaults.param."""

    def __init__(self, overrides=None):
        self.params = {
            k: {"value": v} for k, v in (overrides or {}).items()
        }


def test_two_value_near_even_is_general_change_not_main_secondary_pair():
    """Two values, contribution near half, excess multiple near 1 → general change, no main/secondary pair."""
    result = {
        "operator": "additive",
        "total_base": 100.0, "total_cur": 110.0, "total_delta": 10.0,
        "segments": [
            {"key": "left", "base": 50.0, "cur": 55.0, "delta": 5.0, "abs_share": 0.5, "share": 0.5},
            {"key": "right", "base": 50.0, "cur": 55.0, "delta": 5.0, "abs_share": 0.5, "share": 0.5},
        ],
    }
    ws = _Ws()
    judged = explanation_cells.judge_cut(result, ws, dimension="side")
    assert judged["kind"] == "general_change"
    assert judged["main"] is None
    assert judged["secondary"] is None
    assert judged["distribution"]
    assert "residual" in judged


def test_few_values_can_still_pass_when_excess_and_share_change_large():
    """Counterexample: few values are not banned — clearly large excess multiple + share change may pass."""
    result = {
        "operator": "additive",
        "total_base": 100.0, "total_cur": 200.0, "total_delta": 100.0,
        "segments": [
            {"key": "hot", "base": 10.0, "cur": 100.0, "delta": 90.0, "abs_share": 0.9, "share": 0.9},
            {"key": "cold", "base": 90.0, "cur": 100.0, "delta": 10.0, "abs_share": 0.1, "share": 0.1},
        ],
    }
    ws = _Ws()
    judged = explanation_cells.judge_cut(result, ws, dimension="side")
    assert judged["kind"] == "findings"
    assert judged["main"]["cell"]["key"] == "hot"
    assert judged["secondary"] is None  # no boilerplate pairing


def test_large_base_share_excess_near_one_not_a_finding():
    result = {
        "operator": "additive",
        "total_base": 100.0, "total_cur": 110.0, "total_delta": 10.0,
        "segments": [
            {"key": "dominant", "base": 80.0, "cur": 88.0, "delta": 8.0, "abs_share": 0.8, "share": 0.8},
            {"key": "small", "base": 20.0, "cur": 22.0, "delta": 2.0, "abs_share": 0.2, "share": 0.2},
        ],
    }
    cell = explanation_cells.cell_numbers(result["segments"][0], result)
    assert cell["excess_multiple"] == pytest.approx(1.0)
    ws = _Ws()
    judged = explanation_cells.judge_cut(result, ws, dimension="grp")
    assert judged["kind"] == "general_change"


def test_three_gates_are_separate_not_one_score():
    cell = {"contribution": 0.9, "excess_multiple": 1.1, "share_change": 0.01, "base_share": 0.8, "n_groups": 5}
    ws = _Ws()
    verdict = explanation_cells.passes_as_finding(cell, ws)
    assert verdict["pass"] is False
    assert verdict["gates"]["contribution"] is True or verdict["reason"] == "expected_from_base_mix"
    # Gates are reported separately when not short-circuited as expected mix.
    assert "gates" in verdict


# ---------- Card 3: question-stated filters define scope ----------


def test_question_filter_not_used_as_decomposition_or_finding(tmp_path):
    df = pair([
        {"region": "alpha", "channel": "x", "amount_base": 100, "amount_cur": 10},
        {"region": "alpha", "channel": "y", "amount_base": 10, "amount_cur": 100},
        {"region": "beta", "channel": "x", "amount_base": 50, "amount_cur": 50},
    ])
    root = write_ws(tmp_path / "scope", df, explored=False)
    s = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "filters": {"region": "alpha"},
        "dimensions": ["region", "channel"],
        "mode": "fixed",
        "gate": "regress",
    }, write=False, gate_caller="regress")
    assert s["question_scope"] == {"region": "alpha"} or "region" in s["question_scope"]
    cut_dims = [c["dimension"] for c in s["cuts"]]
    assert "region" not in cut_dims
    assert any(d == "channel" for d in cut_dims)  # other dims still decompose inside the range
    assert all(n.get("skipped_dimension") != "region" or n.get("reason") == "question_scope_filter"
               for n in s.get("notes") or [] if isinstance(n, dict) and "skipped_dimension" in n)
    narr = s.get("narrative") or {}
    if narr.get("main"):
        assert narr["main"].get("dimension") != "region"


def test_counterexample_unrestricted_dims_still_cut_inside_scope(tmp_path):
    """Rule is 'decompose inside the range', not 'stop looking at other dimensions'."""
    df = pair([
        {"region": "alpha", "channel": "x", "city": "c1", "amount_base": 80, "amount_cur": 10},
        {"region": "alpha", "channel": "y", "city": "c1", "amount_base": 10, "amount_cur": 80},
        {"region": "alpha", "channel": "x", "city": "c2", "amount_base": 10, "amount_cur": 10},
    ])
    root = write_ws(tmp_path / "scope2", df, explored=False)
    s = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "filters": {"region": "alpha"},
        "dimensions": ["channel", "city"],
        "mode": "fixed",
        "gate": "regress",
    }, write=False, gate_caller="regress")
    assert s["cuts"]
    assert s["cuts"][0]["dimension"] == "channel"
    assert s["cuts"][0]["filters"].get("region") == "alpha"


def test_exclude_scope_dimension_also_locked(tmp_path):
    """A dimension used only to exclude rows is still part of question scope, not a cut."""
    df = pair([
        {"region": "alpha", "channel": "x", "amount_base": 100, "amount_cur": 20},
        {"region": "alpha", "channel": "y", "amount_base": 20, "amount_cur": 100},
        {"region": "beta", "channel": "x", "amount_base": 50, "amount_cur": 50},
    ])
    root = write_ws(tmp_path / "excl", df, explored=False)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["scopes"] = {
        "no_beta": {
            "label": {"en": "Not beta", "zh": "不含beta"},
            "include": {},
            "exclude": {"region": ["beta"]},
            "source": {"kind": "user", "date": "2026-10-01", "quote": "drop beta"},
            "status": "confirmed",
        },
    }
    (root / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    s = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "scope": "no_beta",
        "dimensions": ["region", "channel"],
        "mode": "fixed",
        "gate": "regress",
    }, write=False, gate_caller="regress")
    assert "region" in (s.get("question_scope") or {})
    assert "region" not in [c["dimension"] for c in s["cuts"]]
    assert any(c["dimension"] == "channel" for c in s["cuts"])


# ---------- Card 4: waterfall contribution method ----------


def test_waterfall_parts_include_residual_and_sum_to_100pct():
    result = {
        "operator": "additive",
        "total_base": 100.0, "total_cur": 160.0, "total_delta": 60.0,
        "segments": [
            {"key": "a", "base": 40, "cur": 70, "delta": 30},
            {"key": "b", "base": 30, "cur": 45, "delta": 15},
            {"key": "c", "base": 20, "cur": 30, "delta": 10},
            {"key": "d", "base": 5, "cur": 8, "delta": 3},
            {"key": "e", "base": 5, "cur": 7, "delta": 2},
        ],
    }
    wf = waterfall.contribution_steps(result, dimension="grp", keep=2)
    residual_steps = [st for st in wf["steps"] if st.get("residual")]
    assert len(residual_steps) == 1
    assert residual_steps[0]["others"] == 3
    assert residual_steps[0]["value"] == pytest.approx(15.0)
    assert wf["shares_sum_to_one"]
    assert wf["parts_closed"]
    assert not wf["residual_folded_into_top"]
    assert not wf["residual_dropped"]
    # Counterexamples the method refuses:
    bad = waterfall.refuse_bad_claims(
        [{"value": 30, "share_of_movement": 1.0, "residual_folded_into_top": False}],
        claimed_explains_all=True,
    )
    # With no residual named while claiming all — when we pass a residual nonzero:
    steps_claim_all = [
        {"value": 30, "share_of_movement": 0.5},
        {"value": 30, "share_of_movement": 0.5, "residual": True},
    ]
    assert "largest_enums_claimed_to_explain_all_while_residual_nonzero" in waterfall.refuse_bad_claims(
        steps_claim_all, claimed_explains_all=True)


def test_waterfall_multi_dimension_comparison(tmp_path):
    df = pair([
        {"region": "a", "channel": "x", "amount_base": 100, "amount_cur": 40},
        {"region": "a", "channel": "y", "amount_base": 10, "amount_cur": 50},
        {"region": "b", "channel": "x", "amount_base": 50, "amount_cur": 20},
        {"region": "b", "channel": "y", "amount_base": 10, "amount_cur": 60},
    ])
    root = write_ws(tmp_path / "wf", df, explored=False)
    s = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "dimensions": ["region", "channel"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    charts = s.get("charts") or {}
    assert "waterfall" in charts
    assert "waterfalls" in charts
    assert len(charts["waterfalls"]) >= 1
    main = charts["waterfall"]
    assert main.get("kind") == "cross_dimension"
    assert any(st.get("residual") for st in main["steps"])
    details = charts.get("waterfall_details") or charts["waterfalls"]
    for wf in details:
        assert any(st.get("residual") for st in wf["steps"])
        # Detail charts may use absolute-movement shares when net change is 0 (pure offsets).
        mov = math.fsum(st.get("share_of_movement") or 0 for st in wf["steps"])
        if any(abs(st.get("value") or 0) > 0 for st in wf["steps"]):
            assert mov == pytest.approx(1.0)
    if main.get("net_change"):
        assert main.get("shares_sum_to_one")
        assert math.fsum(st.get("share_of_net") or 0 for st in main["steps"]) == pytest.approx(1.0)


def test_waterfall_never_folds_residual_into_top():
    result = {
        "operator": "additive",
        "total_base": 50.0, "total_cur": 100.0, "total_delta": 50.0,
        "segments": [
            {"key": "top", "base": 20, "cur": 55, "delta": 35},
            {"key": "mid", "base": 15, "cur": 25, "delta": 10},
            {"key": "tail", "base": 15, "cur": 20, "delta": 5},
        ],
    }
    wf = waterfall.contribution_steps(result, dimension="g", keep=1)
    top = wf["steps"][0]
    residual = wf["steps"][-1]
    assert top["value"] == 35
    assert residual["residual"] is True
    assert residual["value"] == pytest.approx(15)
    assert top["value"] != result["total_delta"]  # did not absorb residual
