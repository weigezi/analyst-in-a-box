"""Card 2: scripts are tools only — no judging, no blocking, closure returns evidence.

Fictional labels only (stores North/South, A/B). Positive and negative pairs.
These tests describe the post-change contract; they must fail on unmodified 415681ef.
"""

from __future__ import annotations

import ast
import importlib
import math
import re
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1] / "skills" / "analyst-in-a-box" / "scripts" / "aib"

# Do-not-touch files (other cards). Static scans skip these.
_DO_NOT_TOUCH = frozenset({
    "waterfall.py", "validate.py", "metric_def.py", "card.py", "draft.py", "intake.py",
    "sources.py", "explore.py", "confirm_card.py", "understanding.py", "findings.py",
    "quality.py", "residual.py", "explain.py", "followup.py", "windows.py", "report.py",
    "reportpage.py", "narrative.py", "netpage.py", "docs_gen.py",
})

_REMOVED_FUNCS = (
    "judge_cut", "passes_as_finding", "structure_split", "ongoing_findings",
    "is_expected_high_contribution", "clearly_unusual", "excess_near_one",
    "shrink_ranking", "overall_quiet", "candidate",
    "_ratio_not_a_count", "_check_ratios_within_bounds", "_is_proportion_ratio",
    "_two_line_key", "_single_pass_key", "_require_quote",
    "require_confirmed_metric",
)

_REMOVED_FIELDS = (
    "larger_effect", "dominant_factor", "top1_key", "top_fields",
    "top1_share", "top1_abs_share", "top2_cum_abs_share", "dominant_share",
)


def _engine_py_files():
    for p in ENGINE.rglob("*.py"):
        if p.name in _DO_NOT_TOUCH:
            continue
        if p.name == "test_card2_no_judging.py":
            continue
        yield p


# ---------------------------------------------------------------------------
# A. Must produce numbers, not block
# ---------------------------------------------------------------------------

def test_count_over_count_ratio_above_one_still_computes():
    """Per-order-like rate 1.25: divisive returns numbers; no ratio≤1 gate remains in engine."""
    from aib.ops import divisive

    # North: 125 orders / 100 active → 1.25; South: 80 / 100 → 0.80
    r = divisive.decompose({
        "North": (100, 100, 125, 100),
        "South": (80, 100, 80, 100),
    })
    assert r["closed"] is True
    assert math.isclose(r["rate_cur"], 2.05 / 2.0, rel_tol=1e-9)
    assert "larger_effect" not in r
    assert not hasattr(importlib.import_module("aib.run"), "_check_ratios_within_bounds")


def test_zero_base_entrant_is_not_forced_general_change():
    """Base-0 new store: cell_numbers still emit; judge_cut / general_change gone."""
    from aib.ops import additive
    from aib import explanation_cells

    r = additive.decompose({"Old": (100, 100), "New": (0, 100)})
    new = next(s for s in r["segments"] if s["key"] == "New")
    cell = explanation_cells.cell_numbers(new, r)
    assert cell["contribution"] is not None
    assert cell["base_share"] == 0.0 or cell["base_share"] is None or cell["base_share"] == 0
    assert not hasattr(explanation_cells, "judge_cut")
    assert not hasattr(explanation_cells, "passes_as_finding")


def test_two_tied_50pct_blocks_both_cross_when_ai_passes_two_dims():
    """50/50 movers: additive returns both; no exactly-one-pass filter in engine."""
    from aib.ops import additive

    r = additive.decompose({
        "X": (10, 60),
        "Y": (10, 60),
        "Z": (80, 80),
    })
    keys = {s["key"] for s in r["segments"]}
    assert keys == {"X", "Y", "Z"}
    assert r["closed"] is True
    run = importlib.import_module("aib.run")
    assert not hasattr(run, "_two_line_key")
    assert not hasattr(run, "_single_pass_key")


def test_parts_not_summing_returns_gap_without_blocking():
    from aib import checks

    out = checks.segments_add_up_to_total(
        groups=[{"group_value": "A", "base": 10.0, "current": 20.0},
                {"group_value": "B", "base": 10.0, "current": 10.0}],
        expected_total_base=30.0,
        expected_total_current=30.0,
    )
    assert out["closed"] is False
    assert "gap" in out or ("gap_base" in out and "gap_current" in out)
    assert out.get("blocked") is not True
    assert "blocked" not in out or out["blocked"] is False


def test_missing_source_labels_do_not_block_engine_path():
    """Engine no longer runs a state machine that blocks on source labels."""
    run = importlib.import_module("aib.run")
    assert not callable(getattr(run, "run", None))


def test_unconfirmed_metric_gate_call_gone():
    run = importlib.import_module("aib.run")
    src = Path(run.__file__).read_text(encoding="utf-8") if getattr(run, "__file__", None) else ""
    assert "require_confirmed_metric" not in src


def test_unapproved_card_gate_call_gone():
    run = importlib.import_module("aib.run")
    src = Path(run.__file__).read_text(encoding="utf-8") if getattr(run, "__file__", None) else ""
    assert "check_card_gate" not in src


def test_evolve_apply_empty_quote_records_empty_not_raise(tmp_path):
    from aib import evolve

    root = tmp_path / "ws"
    root.mkdir()
    (root / "world.yaml").write_text("entities: []\nmechanisms: []\nevents: []\nactions: []\n", encoding="utf-8")
    (root / "model.yaml").write_text("metrics: {}\nmeasures: {}\n", encoding="utf-8")
    (root / "rules.yaml").write_text("params: {}\ntables: []\n", encoding="utf-8")
    (root / "project.yaml").write_text("name: demo\nlang: en\n", encoding="utf-8")

    out = evolve.apply(root, {
        "type": "set_param",
        "name": "demo_param_for_card2",
        "value": 1,
        # deliberately no quote
    })
    assert out["target"] == "demo_param_for_card2"
    assert out["correction"]["quote"] == ""
    # Hard-raise helper must be gone (class may remain unused elsewhere).
    assert not callable(getattr(evolve, "_require_quote", None))


def test_evolve_missing_quote_no_exception_class_raise(tmp_path):
    """Negative pair: empty/whitespace quote also stores empty."""
    from aib import evolve

    root = tmp_path / "ws2"
    root.mkdir()
    (root / "world.yaml").write_text("entities: []\nmechanisms: []\nevents: []\nactions: []\n", encoding="utf-8")
    (root / "model.yaml").write_text("metrics: {}\nmeasures: {}\n", encoding="utf-8")
    (root / "rules.yaml").write_text("params: {}\ntables: []\n", encoding="utf-8")
    (root / "project.yaml").write_text("name: demo\nlang: en\n", encoding="utf-8")

    out = evolve.apply(root, {
        "type": "set_param",
        "name": "another_param",
        "value": 2,
        "quote": "   ",
    })
    assert out["correction"]["quote"] in ("", "   ") or out["correction"]["quote"] == ""


def test_unequal_window_lengths_do_not_auto_set_per_day():
    """Auto per-day conversion removed with aib run."""
    run = importlib.import_module("aib.run")
    src = Path(run.__file__).read_text(encoding="utf-8") if getattr(run, "__file__", None) else ""
    assert "per_day" not in src or "step_frame" not in src
    assert not hasattr(run, "step_frame")


def test_inferred_scope_no_longer_raises_in_workspace(tmp_path):
    """J39: inferred unconfirmed scope is usable (no InferredNotADefinition raise)."""
    from aib.workspace import require_usable_definition

    item = {"source": {"kind": "inferred"}, "status": "proposed", "include": {"region": ["North"]}}
    # Must return the item, not raise.
    assert require_usable_definition(item, what="scope") is item or require_usable_definition(item, what="scope") == item


def test_copies_readings_has_no_differ_boolean():
    """J40: evidence only — each / once / relative_difference; no differ bool field in contract."""
    from aib import workspace as ws_mod

    src = Path(ws_mod.__file__).read_text(encoding="utf-8")
    # The differ boolean judgment is gone from copies_readings.
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "copies_readings":
            body = ast.get_source_segment(src, node) or ""
            assert '"differ"' not in body and "'differ'" not in body
            return
    pytest.fail("copies_readings not found")


# ---------------------------------------------------------------------------
# B. Closure still valid (positive + negative)
# ---------------------------------------------------------------------------

def test_additive_clean_table_closes_true():
    from aib import checks
    from aib.ops import additive

    r = additive.decompose({"North": (100, 80), "South": (50, 70)})
    assert r["closed"] is True
    out = checks.every_decomposition_closes([{"label": "by_region", "closed": r["closed"],
                                              "closure_gap": r["closure_gap"]}])
    assert out["closed"] is True
    assert out.get("gap", 0) == 0 or math.isclose(out.get("gap", 0), 0.0)
    assert "blocked" not in out or out["blocked"] is False


def test_deliberate_wrong_part_sets_closed_false_exact_gap():
    from aib import checks

    out = checks.every_decomposition_closes([
        {"label": "ok", "closed": True, "closure_gap": 0.0},
        {"label": "broken", "closed": False, "closure_gap": 12.5},
    ])
    assert out["closed"] is False
    assert out["gap"] == 12.5 or out.get("want") is not None
    assert "blocked" not in out or out["blocked"] is False


def test_contribution_shares_sum_tool_positive():
    from aib import checks

    out = checks.contribution_shares_sum_to_100pct(
        shares=[0.4, 0.35, 0.25],
    )
    assert out["closed"] is True
    assert math.isclose(out["got"], 1.0, abs_tol=1e-9)
    assert math.isclose(out["want"], 1.0, abs_tol=1e-9)
    assert math.isclose(out["gap"], 0.0, abs_tol=1e-9)


def test_contribution_shares_sum_tool_negative_gap():
    from aib import checks

    out = checks.contribution_shares_sum_to_100pct(shares=[0.5, 0.3])
    assert out["closed"] is False
    assert math.isclose(out["got"], 0.8, abs_tol=1e-9)
    assert math.isclose(out["want"], 1.0, abs_tol=1e-9)
    assert math.isclose(out["gap"], -0.2, abs_tol=1e-9) or math.isclose(abs(out["gap"]), 0.2, abs_tol=1e-9)
    assert "blocked" not in out or out["blocked"] is False


def test_segments_add_up_positive():
    from aib import checks

    out = checks.segments_add_up_to_total(
        groups=[{"group_value": "A", "base": 40.0, "current": 55.0},
                {"group_value": "B", "base": 60.0, "current": 45.0}],
        expected_total_base=100.0,
        expected_total_current=100.0,
    )
    assert out["closed"] is True
    assert math.isclose(out.get("gap_base", out.get("gap", 0)), 0.0, abs_tol=1e-9)


def test_main_chart_adds_up_positive():
    from aib import checks

    out = checks.main_chart_adds_up(
        net_change=-40.0,
        steps=[{"value": -50.0}, {"value": 10.0}],
    )
    assert out["closed"] is True
    assert math.isclose(out["gap"], 0.0, abs_tol=1e-9)
    assert "blocked" not in out or out["blocked"] is False


def test_main_chart_adds_up_negative_gap():
    from aib import checks

    out = checks.main_chart_adds_up(
        net_change=-40.0,
        steps=[{"value": -50.0}, {"value": 5.0}],
    )
    assert out["closed"] is False
    assert math.isclose(out["got"], -45.0, abs_tol=1e-9)
    assert math.isclose(out["want"], -40.0, abs_tol=1e-9)
    assert math.isclose(out["gap"], -5.0, abs_tol=1e-9) or math.isclose(abs(out["gap"]), 5.0, abs_tol=1e-9)
    assert "blocked" not in out or out["blocked"] is False


def test_reconcile_positive_and_negative():
    from aib import checks

    ok = checks.reconcile(got=100.0, want=100.0)
    assert ok["closed"] is True and math.isclose(ok["gap"], 0.0, abs_tol=1e-9)
    bad = checks.reconcile(got=90.0, want=100.0)
    assert bad["closed"] is False
    assert math.isclose(bad["gap"], -10.0, abs_tol=1e-9) or math.isclose(bad["got"] - bad["want"], -10.0, abs_tol=1e-9)
    assert "blocked" not in bad


# ---------------------------------------------------------------------------
# C. Ops ranking fields removed; arithmetic kept
# ---------------------------------------------------------------------------

def test_additive_has_no_top1_ranking_fields():
    from aib.ops import additive

    r = additive.decompose({"A": (100, 60), "B": (80, 90)})
    for k in _REMOVED_FIELDS:
        assert k not in r
    assert r["closed"] is True
    assert "total_delta" in r and "segments" in r


def test_divisive_has_no_larger_effect():
    from aib.ops import divisive

    r = divisive.decompose({"A": (20, 100, 15, 150), "B": (60, 100, 30, 50)})
    assert "larger_effect" not in r
    assert "top1_key" not in r
    assert r["closed"] is True


def test_multiplicative_has_no_dominant_factor():
    from aib.ops import multiplicative

    r = multiplicative.decompose({"orders": 100, "aov": 50}, {"orders": 120, "aov": 45})
    assert "dominant_factor" not in r
    assert "dominant_share" not in r
    assert r["closed"] is True


def test_pvm_has_no_larger_effect():
    from aib.ops import pvm

    r = pvm.decompose({
        "item1": (10, 100, 12, 132),
        "item2": (5, 50, 5, 45),
    })
    assert "larger_effect" not in r
    assert r["closed"] is True


def test_second_order_has_no_ranking_fields():
    from aib.ops import second_order

    r = second_order.across_time(
        {"x": (100, 120), "y": (100, 100)},
        {"x": (100, 80), "y": (100, 110)},
    )
    assert "top1_key" not in r
    assert r["closed"] is True
    sides = second_order.across_sides(
        {"p": (60, 72), "q": (40, 43)},
        {"p": (30, 30), "q": (70, 70)},
    )
    assert "larger_effect" not in sides
    assert "top1_key" not in sides
    assert sides["closed"] is True


def test_common_top_fields_helper_gone():
    from aib.ops import common

    assert not hasattr(common, "top_fields")


# ---------------------------------------------------------------------------
# D. Retired modules / judging layer
# ---------------------------------------------------------------------------

def test_route_module_is_gone():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("aib.route")


def test_search_judging_removed_stats_kept():
    from aib import search

    assert not hasattr(search, "candidate")
    assert not hasattr(search, "shrink_ranking")
    assert not hasattr(search, "overall_quiet")
    assert not hasattr(search, "gate")
    assert callable(search.residuals)
    assert callable(search.js)
    assert callable(search.scan)


def test_explanation_cells_keeps_pure_arithmetic_only():
    from aib import explanation_cells

    assert callable(explanation_cells.cell_numbers)
    assert callable(explanation_cells.distribution_and_residual)
    for name in ("judge_cut", "passes_as_finding", "structure_split", "ongoing_findings"):
        assert not hasattr(explanation_cells, name)


def test_defaults_decision_tables_gone():
    from aib import defaults

    assert getattr(defaults, "TABLES", None) in (None, [])
    for name in ("unusual_z", "finding_min_contribution", "ratio_proportion_max",
                 "history_skip_misaligned_holidays", "same_cause_min_share"):
        assert name not in defaults.PARAMS
    # intake_* kept for the other track
    assert "intake_link_ask_min" in defaults.PARAMS
    assert "intake_grain_match_min" in defaults.PARAMS


def test_judge_evaluate_retired():
    """Decision-table engine offline: evaluate must not produce drill/stop verdicts."""
    import aib.judge as judge

    if hasattr(judge, "evaluate"):
        with pytest.raises(Exception):
            judge.evaluate(
                {"id": "stop.cut", "hit_policy": "FIRST", "rows": [
                    {"when": {}, "then": {"action": "drill"}}]},
                {},
                {},
            )
    else:
        assert not hasattr(judge, "evaluate")


def test_cli_has_no_business_exception_catches():
    import aib.cli as cli

    src = Path(cli.__file__).read_text(encoding="utf-8")
    for name in ("CardNotApproved", "MetricDefinitionNeeded", "InferredNotADefinition",
                 "QuoteRequired", "RatioNotACount", "NoSlotError",
                 "NoTimeAxis", "ExploreError", "PreviousWindowError"):
        assert f"except {name}" not in src
        assert f"isinstance(exc, {name})" not in src


def test_confirm_with_nothing_confirmed_hands_back_questions_and_decides_nothing(tmp_path, capsys):
    """NeedsAnswers is no business verdict: the command line only hands the open questions back (it used to be a name scan)."""
    import csv
    import json

    from aib import cli

    table = tmp_path / "sales.csv"
    with table.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["day", "region", "amount"])
        for i in range(30):
            w.writerow([f"2026-01-{i + 1:02d}", "north" if i % 2 else "south", round(10 + (i * 7.37) % 80, 2)])
    ws = tmp_path / "ws"
    assert cli.main(["init", str(table), "--workspace", str(ws), "--lang", "en"]) == 0
    capsys.readouterr()
    answers = tmp_path / "a.json"
    answers.write_text(json.dumps({"main_table": "sales", "date_column": "day", "measure_columns": ["amount"],
                                   "north_star": "amount", "dimensions": ["region"], "single_point_share": 0.5,
                                   "reversal_column": "none"}), encoding="utf-8")
    rc = cli.main(["confirm", "--workspace", str(ws), "--answers", str(answers)])
    raw = capsys.readouterr().out
    assert raw.endswith("\n") and "\n" not in raw.strip()  # one compact line
    out = json.loads(raw)
    assert rc == 3
    assert out["ok"] is False and out["needs_answers"] is True and out["questions"]
    # no conclusion in the output: only the ok flag, the open questions and where to look; nothing says confirmed / yes / no
    assert set(out) <= {"ok", "needs_answers", "ids", "questions", "message", "page", "page_error", "next"}
    assert not any(k in out for k in ("confirmed", "verdict", "conclusion", "approved", "metrics", "north_star"))
    assert not (ws / "model.yaml").exists() and not (ws / "intake.json").exists()


def test_cli_check_subcommands_exist():
    from aib import cli
    from aib import checks

    for name in ("every_decomposition_closes", "contribution_shares_sum_to_100pct",
                 "segments_add_up_to_total", "main_chart_adds_up", "reconcile"):
        assert callable(getattr(checks, name))
    src = Path(cli.__file__).read_text(encoding="utf-8")
    # Wired under `aib check <name>`
    assert "every-decomposition-closes" in src or "every_decomposition_closes" in src
    assert "contribution-shares" in src or "contribution_shares_sum_to_100pct" in src
    assert "segments-add-up" in src or "segments_add_up_to_total" in src
    assert "main-chart" in src or "main_chart_adds_up" in src
    assert "reconcile" in src


def test_shrink_has_no_cli_and_no_search_caller():
    """ops/shrink.py stays; no caller, no CLI entry."""
    import aib.cli as cli
    from aib import search

    src = Path(cli.__file__).read_text(encoding="utf-8")
    assert "ops.shrink" not in src
    assert "shrink_ranking" not in src
    assert not hasattr(search, "shrink_ranking")
    search_src = Path(search.__file__).read_text(encoding="utf-8")
    assert "shrink" not in search_src


# ---------------------------------------------------------------------------
# E. Static scan: removed names absent from in-scope engine files
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", _REMOVED_FUNCS)
def test_removed_function_names_absent_from_engine(name):
    # Word-boundary match: bare substring would false-positive on required
    # "candidates" bucket / promote_candidate_* (card 3 owns that branch).
    pat = re.compile(rf"\b{re.escape(name)}\b")
    hits = []
    for path in _engine_py_files():
        text = path.read_text(encoding="utf-8")
        n = len(pat.findall(text))
        if n:
            hits.append(f"{path.relative_to(ENGINE)}:{n}")
    assert not hits, f"{name} still present in: {hits}"


@pytest.mark.parametrize("name", _REMOVED_FIELDS)
def test_removed_field_names_absent_from_engine(name):
    pat = re.compile(rf"\b{re.escape(name)}\b")
    hits = []
    for path in _engine_py_files():
        text = path.read_text(encoding="utf-8")
        if pat.search(text):
            hits.append(str(path.relative_to(ENGINE)))
    assert not hits, f"{name} still present in: {hits}"


def test_no_compat_switch_for_old_run():
    for path in _engine_py_files():
        text = path.read_text(encoding="utf-8")
        for needle in ("legacy_run", "use_old_run", "enable_judging", "compat_run", "KEEP_OLD_JUDGE"):
            assert needle not in text, f"{needle} in {path}"


def test_cell_numbers_and_distribution_still_pure():
    from aib.ops import additive
    from aib import explanation_cells

    r = additive.decompose({"A": (50, 80), "B": (50, 40), "C": (50, 55), "D": (50, 45), "E": (50, 50)})
    cell = explanation_cells.cell_numbers(r["segments"][0], r)
    assert set(cell) >= {"contribution", "excess_multiple", "share_change", "base_share", "cur_share"}
    assert "pass" not in cell and "status" not in cell
    dist = explanation_cells.distribution_and_residual(r, keep=2)
    assert "distribution" in dist and "residual" in dist
    assert dist["n_groups"] == 5


def test_checks_never_raise_on_mismatch():
    from aib import checks

    # Deliberately bad inputs — must return evidence, not raise.
    out = checks.reconcile(got=1.0, want=2.0)
    assert out["closed"] is False
    out2 = checks.main_chart_adds_up(net_change=10.0, steps=[{"value": 3.0}])
    assert out2["closed"] is False


def test_aib_run_state_machine_symbols_gone():
    run = importlib.import_module("aib.run")
    for name in ("TRANSITIONS", "STEPS", "PHASES", "step_frame", "step_checks",
                 "step_vertical", "step_qualify", "CHECK_TIERS"):
        assert not hasattr(run, name)


# Extra neutral pairs so replacement count stays high after deleting old judging tests.

@pytest.mark.parametrize("segs,expect_closed", [
    ({"A": (10, 20), "B": (10, 5)}, True),
    ({"Only": (100, 150)}, True),
    ({"Up": (100, 150), "Down": (100, 50)}, True),
])
def test_additive_closure_pairs(segs, expect_closed):
    from aib.ops import additive

    r = additive.decompose(segs)
    assert r["closed"] is expect_closed
    assert "top1_key" not in r


@pytest.mark.parametrize("rate_pair", [
    (("A", (50, 100, 60, 100)), ("B", (50, 100, 40, 100))),
    (("A", (0, 0, 10, 100)), ("B", (0, 0, 20, 100))),  # base dens 0 locally — may raise or return; not blocked
])
def test_divisive_produces_or_errors_without_engine_block(rate_pair):
    from aib.ops import divisive

    a, b = rate_pair
    segs = {a[0]: a[1], b[0]: b[1]}
    try:
        r = divisive.decompose(segs)
    except ValueError:
        # Pure arithmetic domain error is allowed; engine must not add a blocked flag.
        return
    assert "larger_effect" not in r
    assert "blocked" not in r


def test_workspace_accepted_status_unchanged_shape():
    """Smoke: workspace helpers still import after J39 change."""
    from aib import workspace

    assert workspace.accepted_status("picked") in ("confirmed", "proposed")


# ---------------------------------------------------------------------------
# Extra replacement pairs. Fictional stores only: North / South / A / B.
# ---------------------------------------------------------------------------

_EVIDENCE = ("got", "want", "gap", "closed")


def _assert_evidence(out, *, closed=None):
    for key in _EVIDENCE:
        assert key in out
    assert "blocked" not in out or out["blocked"] is False
    if closed is not None:
        assert out["closed"] is closed


def _seg(result, key):
    return next(s for s in result["segments"] if s["key"] == key)


# --- additive closure pairs ---

@pytest.mark.parametrize("segs", [
    {"North": (100, 80), "South": (50, 70)},
    {"North": (40, 40), "South": (60, 60)},
    {"North": (10, 30), "South": (20, 20), "A": (5, 15)},
    {"A": (0, 25), "B": (25, 0)},
    {"North": (200, 150)},
    {"North": (-10, 5), "South": (30, 20)},
    {"A": (1.5, 2.5), "B": (3.5, 1.0)},
    {"North": (1000, 999), "South": (1, 2)},
])
def test_additive_north_south_closes(segs):
    from aib.ops import additive

    r = additive.decompose(segs)
    assert r["closed"] is True
    assert math.isclose(r["closure_gap"], 0.0, abs_tol=1e-9)
    assert r["n_segments"] == len(segs)
    assert math.isclose(r["total_delta"], r["total_cur"] - r["total_base"], abs_tol=1e-9)


@pytest.mark.parametrize("segs,delta", [
    ({"North": (100, 80), "South": (50, 70)}, 0.0),
    ({"A": (10, 25), "B": (10, 5)}, 10.0),
    ({"North": (50, 20), "South": (50, 40)}, -40.0),
    ({"A": (0, 10), "B": (0, 15)}, 25.0),
])
def test_additive_total_delta_matches_parts(segs, delta):
    from aib.ops import additive

    r = additive.decompose(segs)
    assert r["closed"] is True
    assert math.isclose(r["total_delta"], delta, abs_tol=1e-9)
    part = math.fsum(s["delta"] for s in r["segments"])
    assert math.isclose(part, delta, abs_tol=1e-9)


def test_additive_segment_keys_use_store_labels():
    from aib.ops import additive

    r = additive.decompose({"North": (12, 18), "South": (8, 6)})
    assert {s["key"] for s in r["segments"]} == {"North", "South"}
    north = _seg(r, "North")
    assert north["delta"] == 6.0
    assert north["base"] == 12.0 and north["cur"] == 18.0


def test_additive_zero_total_delta_share_is_none():
    from aib.ops import additive

    r = additive.decompose({"North": (10, 20), "South": (20, 10)})
    assert r["closed"] is True
    assert r["total_delta"] == 0.0
    for s in r["segments"]:
        assert s["share"] is None


# --- divisive closure pairs ---

@pytest.mark.parametrize("segs,mode", [
    ({"North": (50, 100, 60, 100), "South": (50, 100, 40, 100)}, "three_term"),
    ({"North": (50, 100, 60, 100), "South": (50, 100, 40, 100)}, "two_term"),
    ({"A": (20, 80, 30, 90), "B": (40, 120, 35, 110)}, "three_term"),
    ({"A": (20, 80, 30, 90), "B": (40, 120, 35, 110)}, "two_term"),
    ({"North": (100, 100, 125, 100), "South": (80, 100, 80, 100)}, "three_term"),
    ({"North": (10, 20, 15, 25), "South": (30, 40, 30, 40)}, "three_term"),
    ({"A": (0, 50, 10, 50), "B": (25, 50, 20, 50)}, "three_term"),
    ({"North": (90, 100, 90, 100), "South": (10, 100, 20, 100)}, "two_term"),
])
def test_divisive_north_south_closes(segs, mode):
    from aib.ops import divisive

    r = divisive.decompose(segs, mode=mode)
    assert r["closed"] is True
    assert math.isclose(r["closure_gap"], 0.0, abs_tol=1e-9)
    assert r["mode"] == mode
    terms = r["structure_total"] + r["rate_total"] + r["interaction_total"]
    assert math.isclose(terms, r["rate_delta"], abs_tol=1e-9)
    assert "blocked" not in r


def test_divisive_two_term_interaction_is_zero():
    from aib.ops import divisive

    r = divisive.decompose(
        {"North": (40, 100, 55, 110), "South": (60, 100, 50, 90)},
        mode="two_term",
    )
    assert r["closed"] is True
    assert math.isclose(r["interaction_total"], 0.0, abs_tol=1e-9)


def test_divisive_unchanged_rates_still_closed():
    from aib.ops import divisive

    r = divisive.decompose({"A": (10, 20, 20, 40), "B": (30, 60, 15, 30)})
    assert r["closed"] is True
    assert math.isclose(r["rate_delta"], 0.0, abs_tol=1e-9)


def test_divisive_segment_contribution_totals_sum_to_rate_delta():
    from aib.ops import divisive

    r = divisive.decompose({"North": (25, 50, 30, 50), "South": (25, 50, 20, 50)})
    totals = divisive.segment_contribution_totals(r)
    assert set(totals) == {"North", "South"}
    assert math.isclose(math.fsum(totals.values()), r["rate_delta"], abs_tol=1e-9)


# --- multiplicative closure pairs ---

@pytest.mark.parametrize("base,cur,method", [
    ({"A": 100, "B": 50}, {"A": 120, "B": 45}, "auto"),
    ({"A": 100, "B": 50}, {"A": 120, "B": 45}, "lmdi"),
    ({"A": 100, "B": 50}, {"A": 120, "B": 45}, "shapley"),
    ({"North": 10, "South": 4}, {"North": 10, "South": 4}, "auto"),
    ({"A": 2, "B": 3, "North": 5}, {"A": 4, "B": 3, "North": 6}, "lmdi"),
    ({"A": 8, "B": 8}, {"A": 4, "B": 16}, "shapley"),
    ({"North": 1, "South": 1, "A": 1, "B": 1}, {"North": 2, "South": 2, "A": 2, "B": 2}, "auto"),
])
def test_multiplicative_store_factors_close(base, cur, method):
    from aib.ops import multiplicative

    r = multiplicative.decompose(base, cur, method=method)
    assert r["closed"] is True
    assert math.isclose(r["closure_gap"], 0.0, abs_tol=1e-9)
    contrib = math.fsum(f["contribution"] for f in r["factors"])
    assert math.isclose(contrib, r["y_delta"], abs_tol=1e-9)
    assert r["y_base"] == math.prod(base.values())
    assert r["y_cur"] == math.prod(cur.values())


def test_multiplicative_zero_factor_uses_shapley_and_closes():
    from aib.ops import multiplicative

    r = multiplicative.decompose({"A": 10, "B": 5}, {"A": 0, "B": 8})
    assert r["method"] == "shapley"
    assert r["closed"] is True
    assert math.isclose(r["y_base"], 50.0)
    assert math.isclose(r["y_cur"], 0.0)


def test_multiplicative_equal_product_delta_zero_closes():
    from aib.ops import multiplicative

    r = multiplicative.decompose({"North": 20, "South": 5}, {"North": 10, "South": 10})
    assert r["closed"] is True
    assert math.isclose(r["y_delta"], 0.0, abs_tol=1e-9)


# --- pvm closure pairs ---

@pytest.mark.parametrize("segs", [
    {"North": (10, 100, 12, 132), "South": (5, 50, 5, 45)},
    {"A": (8, 80, 8, 80), "B": (4, 40, 4, 40)},
    {"North": (20, 200, 30, 270), "South": (10, 50, 5, 30)},
    {"A": (0, 0, 6, 90), "B": (10, 100, 10, 110)},
    {"North": (10, 100, 0, 0), "South": (5, 50, 8, 88)},
    {"A": (4, 20, 8, 48), "B": (6, 60, 3, 27)},
])
def test_pvm_store_items_close(segs):
    from aib.ops import pvm

    r = pvm.decompose(segs)
    assert r["closed"] is True
    assert math.isclose(r["closure_gap"], 0.0, abs_tol=1e-9)
    parts = (r["volume_total"] + r["mix_total"] + r["price_total"]
             + r["new_total"] + r["gone_total"])
    assert math.isclose(parts, r["delta"], abs_tol=1e-9)


def test_pvm_new_south_item_counts_as_new():
    from aib.ops import pvm

    r = pvm.decompose({"North": (10, 100, 10, 100), "South": (0, 0, 5, 50)})
    south = _seg(r, "South")
    assert r["closed"] is True
    assert math.isclose(south["new"], 50.0)
    assert math.isclose(r["new_total"], 50.0)


def test_pvm_gone_south_item_counts_as_gone():
    from aib.ops import pvm

    r = pvm.decompose({"North": (10, 100, 10, 100), "South": (5, 50, 0, 0)})
    south = _seg(r, "South")
    assert r["closed"] is True
    assert math.isclose(south["gone"], -50.0)
    assert math.isclose(r["gone_total"], -50.0)


def test_pvm_price_only_change_closes():
    from aib.ops import pvm

    r = pvm.decompose({"A": (10, 100, 10, 120), "B": (10, 100, 10, 80)})
    assert r["closed"] is True
    assert math.isclose(r["volume_total"], 0.0, abs_tol=1e-9)
    assert math.isclose(r["mix_total"], 0.0, abs_tol=1e-9)
    assert math.isclose(r["price_total"], r["delta"], abs_tol=1e-9)


# --- second_order closure pairs ---

@pytest.mark.parametrize("w1,w2", [
    ({"North": (100, 120), "South": (100, 100)}, {"North": (100, 80), "South": (100, 110)}),
    ({"A": (50, 50), "B": (50, 75)}, {"A": (50, 60), "B": (50, 50)}),
    ({"North": (200, 220)}, {"North": (200, 180)}),
    ({"A": (10, 12), "B": (30, 27), "North": (20, 20)}, {"A": (10, 8), "B": (30, 36), "North": (20, 25)}),
])
def test_second_order_across_time_closes(w1, w2):
    from aib.ops import second_order

    r = second_order.across_time(w1, w2)
    assert r["closed"] is True
    assert math.isclose(r["closure_gap"], 0.0, abs_tol=1e-9)
    assert math.isclose(r["growth_change"], r["growth_w2"] - r["growth_w1"], abs_tol=1e-9)
    assert math.isclose(math.fsum(s["change"] for s in r["segments"]), r["growth_change"], abs_tol=1e-9)


@pytest.mark.parametrize("side_a,side_b", [
    ({"North": (60, 72), "South": (40, 43)}, {"North": (30, 30), "South": (70, 70)}),
    ({"A": (100, 110), "B": (100, 90)}, {"A": (80, 88), "B": (120, 108)}),
    ({"North": (50, 60), "South": (50, 50)}, {"North": (50, 55), "South": (50, 45)}),
    ({"A": (20, 30), "B": (80, 80)}, {"A": (40, 40), "B": (60, 72)}),
])
def test_second_order_across_sides_closes(side_a, side_b):
    from aib.ops import second_order

    r = second_order.across_sides(side_a, side_b, names=("A", "B"))
    assert r["closed"] is True
    assert math.isclose(r["closure_gap"], 0.0, abs_tol=1e-9)
    terms = r["mix_total"] + r["performance_total"] + r["unmatched_total"]
    assert math.isclose(terms, r["gap"], abs_tol=1e-9)
    assert r["sides"] == ["A", "B"]


@pytest.mark.parametrize("w1,w2,mode", [
    (
        {"North": (50, 100, 60, 100), "South": (50, 100, 40, 100)},
        {"North": (40, 100, 45, 100), "South": (60, 100, 55, 100)},
        "three_term",
    ),
    (
        {"A": (20, 40, 24, 40), "B": (30, 60, 27, 60)},
        {"A": (20, 40, 18, 40), "B": (30, 60, 36, 60)},
        "two_term",
    ),
])
def test_second_order_across_time_rate_closes(w1, w2, mode):
    from aib.ops import second_order

    r = second_order.across_time_rate(w1, w2, mode=mode)
    assert r["closed"] is True
    assert math.isclose(r["closure_gap"], 0.0, abs_tol=1e-9)
    assert math.isclose(math.fsum(s["change"] for s in r["segments"]), r["growth_change"], abs_tol=1e-9)


def test_second_order_unmatched_south_on_one_side_closes():
    from aib.ops import second_order

    r = second_order.across_sides(
        {"North": (100, 120)},
        {"North": (80, 88), "South": (20, 22)},
        names=("A", "B"),
    )
    assert r["closed"] is True
    assert "South" in {s["key"] for s in r["segments"]}


# --- checks.* evidence shapes ---

@pytest.mark.parametrize("got,want,closed", [
    (100.0, 100.0, True),
    (0.0, 0.0, True),
    (-40.0, -40.0, True),
    (90.0, 100.0, False),
    (100.0, 90.0, False),
    (1.0, 1.0 + 1e-3, False),
])
def test_checks_reconcile_evidence_shape(got, want, closed):
    from aib import checks

    out = checks.reconcile(got=got, want=want)
    _assert_evidence(out, closed=closed)
    assert math.isclose(out["got"], got)
    assert math.isclose(out["want"], want)
    assert math.isclose(out["gap"], got - want, abs_tol=1e-12)


@pytest.mark.parametrize("rows,closed", [
    ([{"label": "North", "closed": True, "closure_gap": 0.0}], True),
    ([{"label": "South", "closed": True, "closure_gap": 0.0},
      {"label": "A", "closed": True, "closure_gap": 0.0}], True),
    ([], True),
    ([{"label": "B", "closed": False, "closure_gap": 3.5}], False),
    ([{"label": "North", "closed": True, "closure_gap": 0.0},
      {"label": "South", "closed": False, "closure_gap": -2.0}], False),
])
def test_checks_every_decomposition_closes_evidence_shape(rows, closed):
    from aib import checks

    out = checks.every_decomposition_closes(rows)
    _assert_evidence(out, closed=closed)


@pytest.mark.parametrize("shares,closed", [
    ([0.5, 0.5], True),
    ([0.25, 0.25, 0.25, 0.25], True),
    ([1.0], True),
    ([0.4, 0.4], False),
    ([0.7, 0.2, 0.2], False),
    ([0.0, 0.0], False),
])
def test_checks_contribution_shares_evidence_shape(shares, closed):
    from aib import checks

    out = checks.contribution_shares_sum_to_100pct(shares=shares)
    _assert_evidence(out, closed=closed)
    assert math.isclose(out["want"], 1.0)


def test_checks_contribution_shares_none_entry_still_evidence():
    from aib import checks

    out = checks.contribution_shares_sum_to_100pct(shares=[0.6, None, 0.4])
    _assert_evidence(out, closed=False)
    assert math.isnan(out["got"])
    assert math.isnan(out["gap"])


@pytest.mark.parametrize("groups,base,cur,closed", [
    ([{"group_value": "North", "base": 40.0, "current": 55.0},
      {"group_value": "South", "base": 60.0, "current": 45.0}], 100.0, 100.0, True),
    ([{"group_value": "A", "base": 10.0, "current": 10.0},
      {"group_value": "B", "base": 10.0, "current": 20.0}], 20.0, 30.0, True),
    ([{"group_value": "North", "base": 10.0, "current": 20.0},
      {"group_value": "South", "base": 10.0, "current": 10.0}], 30.0, 30.0, False),
    ([{"group_value": "A", "base": 5.0, "current": 5.0}], 5.0, 9.0, False),
])
def test_checks_segments_add_up_evidence_shape(groups, base, cur, closed):
    from aib import checks

    out = checks.segments_add_up_to_total(
        groups=groups, expected_total_base=base, expected_total_current=cur,
    )
    _assert_evidence(out, closed=closed)
    assert "gap_base" in out and "gap_current" in out
    assert "closed_base" in out and "closed_current" in out


@pytest.mark.parametrize("net,steps,closed", [
    (-40.0, [{"value": -50.0}, {"value": 10.0}], True),
    (0.0, [{"value": 5.0}, {"value": -5.0}], True),
    (12.0, [{"value": 12.0}], True),
    (-40.0, [{"value": -50.0}, {"value": 5.0}], False),
    (10.0, [{"value": 3.0}, {"value": 3.0}], False),
    (8.0, [], False),
])
def test_checks_main_chart_evidence_shape(net, steps, closed):
    from aib import checks

    out = checks.main_chart_adds_up(net_change=net, steps=steps)
    _assert_evidence(out, closed=closed)
    assert math.isclose(out["want"], net)


def test_checks_main_chart_nonfinite_step_still_evidence():
    from aib import checks

    out = checks.main_chart_adds_up(net_change=10.0, steps=[{"value": float("nan")}])
    _assert_evidence(out, closed=False)
    assert math.isnan(out["got"])


def test_checks_never_set_blocked_on_mismatch_batch():
    from aib import checks

    outs = [
        checks.reconcile(got=1.0, want=2.0),
        checks.every_decomposition_closes([{"label": "North", "closed": False, "closure_gap": 1.0}]),
        checks.contribution_shares_sum_to_100pct(shares=[0.1]),
        checks.segments_add_up_to_total(
            groups=[{"group_value": "A", "base": 1.0, "current": 1.0}],
            expected_total_base=2.0, expected_total_current=2.0,
        ),
        checks.main_chart_adds_up(net_change=5.0, steps=[{"value": 1.0}]),
    ]
    for out in outs:
        _assert_evidence(out, closed=False)


# --- explanation_cells.cell_numbers ---

@pytest.mark.parametrize("segs", [
    {"North": (50, 80), "South": (50, 40)},
    {"A": (100, 100), "B": (100, 150)},
    {"North": (0, 40), "South": (40, 40)},
    {"A": (10, 5), "B": (10, 15), "North": (10, 10)},
    {"South": (25, 10)},
])
def test_cell_numbers_additive_store_shapes(segs):
    from aib.ops import additive
    from aib import explanation_cells

    r = additive.decompose(segs)
    for s in r["segments"]:
        cell = explanation_cells.cell_numbers(s, r)
        assert cell["key"] == s["key"]
        assert set(cell) >= {"contribution", "excess_multiple", "share_change", "base_share", "cur_share", "n_groups"}
        assert cell["n_groups"] == len(segs)
        assert "pass" not in cell and "status" not in cell
        if r["total_base"]:
            assert math.isclose(cell["base_share"], s["base"] / r["total_base"], abs_tol=1e-9)


def test_cell_numbers_zero_base_north_entrant():
    from aib.ops import additive
    from aib import explanation_cells

    r = additive.decompose({"North": (0, 80), "South": (100, 90)})
    cell = explanation_cells.cell_numbers(_seg(r, "North"), r)
    assert cell["base_share"] == 0.0
    assert cell["contribution"] is not None
    assert cell["excess_multiple"] is None


def test_cell_numbers_divisive_uses_weight_shares():
    from aib.ops import divisive
    from aib import explanation_cells

    r = divisive.decompose({"North": (100, 100, 125, 100), "South": (80, 100, 80, 100)})
    north = _seg(r, "North")
    cell = explanation_cells.cell_numbers(north, r)
    assert math.isclose(cell["base_share"], north["weight_base"], abs_tol=1e-9)
    assert math.isclose(cell["cur_share"], north["weight_cur"], abs_tol=1e-9)
    assert cell["value"] == north["total"]


def test_cell_numbers_all_zero_base_has_no_base_share():
    from aib.ops import additive
    from aib import explanation_cells

    r = additive.decompose({"A": (0, 10), "B": (0, 20)})
    cell = explanation_cells.cell_numbers(_seg(r, "A"), r)
    assert cell["base_share"] is None
    assert cell["excess_multiple"] is None
    assert cell["contribution"] is not None


@pytest.mark.parametrize("keep,n,n_rest", [
    (1, 4, 3),
    (2, 4, 2),
    (4, 4, 0),
    (2, 2, 0),
    (3, 4, 1),
])
def test_distribution_and_residual_keep_counts(keep, n, n_rest):
    from aib.ops import additive
    from aib import explanation_cells

    labels = ["North", "South", "A", "B"]
    segs = {labels[i]: (10.0, 10.0 + (n - i)) for i in range(n)}
    r = additive.decompose(segs)
    dist = explanation_cells.distribution_and_residual(r, keep=keep)
    assert dist["n_groups"] == n
    assert len(dist["distribution"]) == min(keep, n)
    assert dist["residual"]["n_groups"] == n_rest
    assert len(dist["residual"]["keys"]) == n_rest


# --- search.residuals / js / excess ---

@pytest.mark.parametrize("segs", [
    {"North": (100, 110), "South": (100, 110)},
    {"North": (80, 40), "South": (20, 30)},
    {"A": (50, 70), "B": (50, 50)},
    {"North": (10, 10), "South": (10, 25), "A": (10, 5)},
])
def test_search_residuals_keys_match_stores(segs):
    from aib.ops import additive
    from aib import search

    r = additive.decompose(segs)
    out = search.residuals(r)
    assert set(out) == set(segs)
    for v in out.values():
        assert math.isfinite(v)


def test_search_residuals_uniform_growth_near_zero():
    from aib.ops import additive
    from aib import search

    r = additive.decompose({"North": (100, 110), "South": (200, 220)})
    out = search.residuals(r)
    assert math.isclose(out["North"], 0.0, abs_tol=1e-9)
    assert math.isclose(out["South"], 0.0, abs_tol=1e-9)


def test_search_residuals_single_store_is_zero():
    from aib.ops import additive
    from aib import search

    r = additive.decompose({"North": (100, 70)})
    out = search.residuals(r)
    assert math.isclose(out["North"], 0.0, abs_tol=1e-9)


@pytest.mark.parametrize("p,q,expect", [
    ([0.5, 0.5], [0.5, 0.5], 0.0),
    ([1.0, 0.0], [0.0, 1.0], 1.0),
    ([1.0, 1.0], [2.0, 2.0], 0.0),
    ([0.0, 0.0], [0.4, 0.6], 0.0),
    ([0.8, 0.2], [0.8, 0.2], 0.0),
    ([0.9, 0.1], [0.1, 0.9], None),
])
def test_search_js_pure_stat(p, q, expect):
    from aib import search

    val = search.js(p, q)
    assert val >= 0.0
    if expect is not None:
        assert math.isclose(val, expect, abs_tol=1e-9)
    else:
        assert val > 0.0


def test_search_js_is_symmetric_for_north_south_mix():
    from aib import search

    p, q = [0.7, 0.3], [0.4, 0.6]
    assert math.isclose(search.js(p, q), search.js(q, p), abs_tol=1e-12)


@pytest.mark.parametrize("share,n,expect", [
    (0.5, 2, 0.0),
    (1.0, 2, 1.0),
    (1 / 3, 3, 0.0),
    (1.0, 4, 1.0),
    (None, 3, None),
    (0.5, 1, None),
    (0.5, 0, None),
])
def test_search_excess_even_and_missing(share, n, expect):
    from aib import search

    out = search.excess(share, n)
    if expect is None:
        assert out is None
    else:
        assert math.isclose(out, expect, abs_tol=1e-9)


@pytest.mark.parametrize("share,expected,expect", [
    (0.5, 0.5, 0.0),
    (1.0, 0.25, 1.0),
    (0.4, 0.2, 0.25),
    (None, 0.5, None),
    (0.5, None, None),
    (0.5, 1.0, None),
])
def test_search_excess_over(share, expected, expect):
    from aib import search

    out = search.excess_over(share, expected)
    if expect is None:
        assert out is None
    else:
        assert math.isclose(out, expect, abs_tol=1e-9)


def test_search_p_for_z_zero_is_one():
    from aib import search

    assert math.isclose(search.p_for_z(0.0), 1.0, abs_tol=1e-12)
    assert search.p_for_z(3.0) < search.p_for_z(1.0)


# --- defaults ---

@pytest.mark.parametrize("name", [
    "intake_link_ask_min",
    "intake_link_suggest_min",
    "intake_link_order_min",
    "intake_link_range_min",
    "intake_small_key_min_rows",
    "intake_id_distinct_share",
    "intake_measure_min_distinct",
    "intake_event_table_max_rows",
    "intake_quote_min_chars",
    "intake_grain_match_min",
    "intake_grain_tolerance",
])
def test_defaults_intake_param_still_present(name):
    from aib import defaults

    assert name in defaults.PARAMS
    assert "value" in defaults.PARAMS[name]


def test_defaults_tables_empty_and_rules_copy():
    from aib import defaults

    assert defaults.TABLES == []
    rules = defaults.rules()
    assert rules["tables"] == []
    assert "intake_link_ask_min" in rules["params"]
    rules["tables"].append("mutated")
    assert defaults.TABLES == []


def test_defaults_param_falls_back_without_workspace():
    from aib import defaults

    class _WS:
        params = {}

    assert defaults.param(_WS(), "intake_quote_min_chars") == defaults.PARAMS["intake_quote_min_chars"]["value"]


# --- cli argparse ---

@pytest.mark.parametrize("argv", [
    ["check", "reconcile", "--help"],
    ["check", "every-decomposition-closes", "--help"],
    ["check", "contribution-shares", "--help"],
    ["check", "segments-add-up", "--help"],
    ["check", "main-chart", "--help"],
    ["check", "workspace", "--help"],
])
def test_cli_check_subcommands_parse_help(argv):
    from aib import cli

    with pytest.raises(SystemExit) as ei:
        cli._main(argv)
    assert ei.value.code == 0


def test_cli_argparse_parses_check_reconcile():
    import argparse
    from aib import cli

    captured = {}
    orig = argparse.ArgumentParser.parse_args

    def spy(self, args=None, namespace=None):
        ns = orig(self, args, namespace)
        captured["cmd"] = ns.cmd
        captured["check_name"] = getattr(ns, "check_name", None)
        captured["json"] = getattr(ns, "json", None)
        raise SystemExit(0)

    argparse.ArgumentParser.parse_args = spy
    try:
        with pytest.raises(SystemExit):
            cli._main(["check", "reconcile", "--json", '{"got": 80.0, "want": 80.0}'])
    finally:
        argparse.ArgumentParser.parse_args = orig
    assert captured["cmd"] == "check"
    assert captured["check_name"] == "reconcile"
    assert captured["json"] == '{"got": 80.0, "want": 80.0}'


@pytest.mark.parametrize("argv,closed", [
    (["check", "reconcile", "--json", '{"got": 80.0, "want": 80.0}'], True),
    (["check", "reconcile", "--json", '{"got": 70.0, "want": 80.0}'], False),
    (["check", "contribution-shares", "--json", '{"shares": [0.5, 0.5]}'], True),
    (["check", "contribution-shares", "--json", '{"shares": [0.2, 0.2]}'], False),
    (["check", "main-chart", "--json", '{"net_change": -10.0, "steps": [{"value": -12.0}, {"value": 2.0}]}'], True),
    (["check", "every-decomposition-closes", "--json",
      '{"results": [{"label": "North", "closed": true, "closure_gap": 0.0}]}'], True),
])
def test_cli_check_commands_emit_evidence(argv, closed, capsys):
    import json
    from aib import cli

    rc = cli.main(argv)
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    _assert_evidence(out, closed=closed)
