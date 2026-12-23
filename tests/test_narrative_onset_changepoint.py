"""Neutral paired tests for the threshold-free onset changepoint calculator.

Fictional daily rows only: day, cur_value, base_value. No workspace, no
named groups, no judgment fields.
"""

from __future__ import annotations

import datetime as dt
import inspect

import pytest

from aib import narrative

OUTPUT_KEYS = {
    "candidate_day",
    "mean_before",
    "mean_after",
    "shift_in_sd",
    "n_days",
    "missing_columns",
}
START = dt.date(2024, 1, 1)


def _day(i: int) -> str:
    return (START + dt.timedelta(days=i)).isoformat()


def _rows_from_gaps(gaps, *, base=10.0, extra=None, start=0):
    rows = []
    for i, gap in enumerate(gaps):
        row = {
            "day": _day(start + i),
            "cur_value": None if gap is None else base + gap,
            "base_value": None if gap is None else base,
        }
        if extra:
            row.update(extra)
        rows.append(row)
    return rows


def _alternating_step(n_before, n_after, before, after, noise=0.5):
    gaps = []
    for i in range(n_before + n_after):
        level = before if i < n_before else after
        gaps.append(level + (noise if i % 2 == 0 else -noise))
    return gaps


def _small_shift_rows():
    # 14 + 14 days, step 0.623 with ±0.5 noise: Hinkley shift_in_sd ≈ 1.20.
    return _rows_from_gaps(_alternating_step(14, 14, 0.0, 0.623, noise=0.5))


def _clear_up_rows():
    return _rows_from_gaps(_alternating_step(14, 14, 0.0, 8.0, noise=0.3))


def _clear_down_rows():
    return _rows_from_gaps(_alternating_step(14, 14, 5.0, -3.0, noise=0.3))


# --- should trigger: calculator still reports the split, even below 2 sd ---


def test_small_shift_below_two_sd_still_returns_candidate_means_and_shift():
    out = narrative.onset(_small_shift_rows())
    assert out["candidate_day"] == _day(14)
    assert out["mean_before"] == pytest.approx(0.0)
    assert out["mean_after"] == pytest.approx(0.623)
    assert out["shift_in_sd"] == pytest.approx(1.2006756431276517)
    assert 1.0 < abs(out["shift_in_sd"]) < 2.0
    assert out["n_days"] == 28
    assert out["missing_columns"] == []


def test_small_shift_output_has_no_found_key():
    out = narrative.onset(_small_shift_rows())
    assert "found" not in out
    assert "start" not in out
    assert "candidate" not in out


def test_clear_upward_step_picks_the_first_day_of_the_new_mean():
    out = narrative.onset(_clear_up_rows())
    assert out["candidate_day"] == _day(14)
    assert out["mean_before"] == pytest.approx(0.0)
    assert out["mean_after"] == pytest.approx(8.0)
    assert out["shift_in_sd"] > 2.0


def test_clear_downward_step_picks_the_first_day_of_the_new_mean():
    out = narrative.onset(_clear_down_rows())
    assert out["candidate_day"] == _day(14)
    assert out["mean_before"] == pytest.approx(5.0)
    assert out["mean_after"] == pytest.approx(-3.0)
    assert out["shift_in_sd"] < -2.0


def test_shift_sign_follows_mean_after_minus_mean_before():
    up = narrative.onset(_clear_up_rows())
    down = narrative.onset(_clear_down_rows())
    assert up["mean_after"] > up["mean_before"]
    assert up["shift_in_sd"] > 0
    assert down["mean_after"] < down["mean_before"]
    assert down["shift_in_sd"] < 0


def test_n_days_counts_valid_paired_days():
    out = narrative.onset(_clear_up_rows())
    assert out["n_days"] == 28


def test_complete_headers_return_empty_missing_columns():
    out = narrative.onset(_clear_up_rows())
    assert out["missing_columns"] == []


def test_output_keys_are_exactly_the_fixed_header():
    out = narrative.onset(_clear_up_rows())
    assert set(out) == OUTPUT_KEYS


def test_alias_calc_onset_changepoint_matches_onset():
    rows = _clear_up_rows()
    assert narrative.calc_onset_changepoint(rows) == narrative.onset(rows)


def test_extra_columns_are_ignored():
    plain = narrative.onset(_clear_up_rows())
    extra = narrative.onset(_rows_from_gaps(
        _alternating_step(14, 14, 0.0, 8.0, noise=0.3),
        extra={"note": "ignore-me", "bucket": "x"},
    ))
    assert extra == plain


def test_null_values_are_skipped_and_not_counted():
    rows = _clear_up_rows()
    rows.append({"day": _day(28), "cur_value": None, "base_value": 10.0})
    rows.append({"day": _day(29), "cur_value": 12.0, "base_value": None})
    out = narrative.onset(rows)
    assert out["n_days"] == 28
    assert out["candidate_day"] == _day(14)


def test_unsorted_days_are_ordered_before_the_split():
    rows = list(reversed(_clear_up_rows()))
    out = narrative.onset(rows)
    assert out["candidate_day"] == _day(14)
    assert out["mean_before"] == pytest.approx(0.0)
    assert out["mean_after"] == pytest.approx(8.0)


def test_fourteen_valid_days_is_enough_to_name_a_candidate():
    rows = _rows_from_gaps(_alternating_step(7, 7, 0.0, 4.0, noise=0.2))
    out = narrative.onset(rows)
    assert out["n_days"] == 14
    assert out["candidate_day"] is not None
    assert out["mean_before"] is not None
    assert out["mean_after"] is not None


def test_gap_is_cur_minus_base_not_the_raw_level():
    rows = []
    for i, gap in enumerate(_alternating_step(14, 14, 0.0, 8.0, noise=0.3)):
        rows.append({"day": _day(i), "cur_value": 100.0 + gap, "base_value": 100.0})
    out = narrative.onset(rows)
    assert out["mean_before"] == pytest.approx(0.0)
    assert out["mean_after"] == pytest.approx(8.0)


def test_onset_signature_takes_rows_only():
    params = list(inspect.signature(narrative.onset).parameters)
    assert params == ["rows"]


# --- old narrative judgments must be gone ---


def test_build_charts_rest_of_total_and_rebound_are_gone():
    for name in ("build", "charts", "rest_of_total", "_rebound"):
        assert not hasattr(narrative, name)


def test_old_narrative_helpers_are_gone():
    for name in (
        "_part", "_change", "leaf", "slot_filters", "parent_filters", "recent_weeks",
        "_judgment_with_ongoing", "_cut_named_by_structure", "_structural_groups",
        "_recorded_combinations", "_dims_for_waterfall", "_analysis_cut_for_main",
        "_series_value", "_ratio", "_weight",
    ):
        assert not hasattr(narrative, name)


def test_onset_does_not_emit_narrative_judgment_fields():
    out = narrative.onset(_small_shift_rows())
    for key in ("general_change", "main", "offsets", "ruled_out", "found", "rest_verdict"):
        assert key not in out


def test_module_source_has_no_old_judgment_imports_or_threshold():
    source = inspect.getsource(narrative)
    for token in (
        "explanation_cells",
        "judge_cut",
        "ongoing_findings",
        "decomposition_sentence",
        "onset_min_shift_sd",
        "rest_verdict",
        '"found"',
    ):
        assert token not in source


# --- should not trigger: missing columns, short sample, zero variance ---


def test_missing_base_value_returns_only_missing_columns():
    rows = [{"day": _day(i), "cur_value": 1.0} for i in range(6)]
    out = narrative.onset(rows)
    assert out == {"missing_columns": ["base_value"]}


def test_missing_day_returns_only_missing_columns():
    rows = [{"cur_value": 1.0, "base_value": 1.0} for _ in range(6)]
    out = narrative.onset(rows)
    assert out == {"missing_columns": ["day"]}


def test_missing_cur_value_returns_only_missing_columns():
    rows = [{"day": _day(i), "base_value": 1.0} for i in range(6)]
    out = narrative.onset(rows)
    assert out == {"missing_columns": ["cur_value"]}


def test_missing_two_required_columns_lists_both_in_header_order():
    rows = [{"cur_value": 1.0} for _ in range(4)]
    out = narrative.onset(rows)
    assert out == {"missing_columns": ["day", "base_value"]}


def test_missing_all_required_columns_lists_all_three():
    out = narrative.onset([{"other": 1}, {"other": 2}])
    assert out == {"missing_columns": ["day", "cur_value", "base_value"]}


def test_missing_columns_response_has_no_calculator_fields():
    out = narrative.onset([{"day": _day(0), "cur_value": 1.0}])
    assert set(out) == {"missing_columns"}
    for key in OUTPUT_KEYS - {"missing_columns"}:
        assert key not in out


def test_five_days_returns_candidate_none_without_raising():
    rows = _rows_from_gaps([0.1, -0.1, 0.2, 0.0, -0.2])
    out = narrative.onset(rows)
    assert out["candidate_day"] is None
    assert out["mean_before"] is None
    assert out["mean_after"] is None
    assert out["shift_in_sd"] is None
    assert out["n_days"] == 5
    assert out["missing_columns"] == []


def test_thirteen_days_returns_candidate_none():
    rows = _rows_from_gaps(_alternating_step(7, 6, 0.0, 3.0, noise=0.2))
    out = narrative.onset(rows)
    assert out["n_days"] == 13
    assert out["candidate_day"] is None
    assert out["shift_in_sd"] is None


def test_short_series_still_reports_n_days():
    rows = _rows_from_gaps([1.0, 1.1, 0.9])
    out = narrative.onset(rows)
    assert out["n_days"] == 3
    assert out["candidate_day"] is None


def test_flat_zero_variance_series_returns_shift_none_without_division_error():
    rows = _rows_from_gaps([0.0] * 28)
    out = narrative.onset(rows)
    assert out["n_days"] == 28
    assert out["candidate_day"] is not None
    assert out["mean_before"] == pytest.approx(0.0)
    assert out["mean_after"] == pytest.approx(0.0)
    assert out["shift_in_sd"] is None


def test_constant_nonzero_gap_is_zero_variance():
    rows = _rows_from_gaps([2.5] * 21)
    out = narrative.onset(rows)
    assert out["mean_before"] == pytest.approx(2.5)
    assert out["mean_after"] == pytest.approx(2.5)
    assert out["shift_in_sd"] is None


def test_all_null_values_returns_candidate_none():
    rows = [{"day": _day(i), "cur_value": None, "base_value": None} for i in range(20)]
    out = narrative.onset(rows)
    assert out["n_days"] == 0
    assert out["candidate_day"] is None
    assert out["shift_in_sd"] is None
    assert out["missing_columns"] == []


def test_empty_rows_with_no_header_returns_missing_required_columns():
    out = narrative.onset([])
    assert out == {"missing_columns": ["day", "cur_value", "base_value"]}


def test_null_base_rows_are_not_valid_days():
    rows = _rows_from_gaps([0.0] * 10)
    rows.extend({"day": _day(10 + i), "cur_value": 4.0, "base_value": None} for i in range(10))
    out = narrative.onset(rows)
    assert out["n_days"] == 10
    assert out["candidate_day"] is None


def test_alias_missing_column_matches_onset():
    rows = [{"day": _day(0), "cur_value": 1.0}]
    assert narrative.calc_onset_changepoint(rows) == narrative.onset(rows)
