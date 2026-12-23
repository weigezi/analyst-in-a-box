"""Neutral paired tests for the threshold-free onset changepoint calculator.

Fictional daily rows only: day, cur_value, base_value. No workspace, no
named groups, no judgment fields.
"""

from __future__ import annotations

import datetime as dt
import inspect
from pathlib import Path

import pytest

from aib import defaults, narrative

OUTPUT_KEYS = {
    "candidate_day",
    "mean_before",
    "mean_after",
    "shift_in_sd",
    "n_days",
    "missing_columns",
    "missing_points",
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


def test_two_valid_days_is_enough_to_name_a_candidate():
    out = narrative.onset(_rows_from_gaps([1.0, 4.0]))
    assert out["n_days"] == 2
    assert out["candidate_day"] == _day(1)
    assert out["mean_before"] == pytest.approx(1.0)
    assert out["mean_after"] == pytest.approx(4.0)
    assert out["shift_in_sd"] is None  # no residual spread with one point per side
    assert out["missing_points"] == {"before": 0, "after": 0}


@pytest.mark.parametrize(
    "n, k",
    [(2, 1), (3, 1), (3, 2), (5, 1), (5, 4), (10, 1), (10, 9), (12, 3), (20, 2), (20, 18), (30, 5), (30, 25)],
)
def test_split_is_found_at_any_position_with_one_point_on_each_side(n, k):
    # Noise-free step: only the true split has zero within-segment error, wherever it sits.
    out = narrative.onset(_rows_from_gaps([0.0] * k + [10.0] * (n - k)))
    assert out["candidate_day"] == _day(k)
    assert out["mean_before"] == pytest.approx(0.0)
    assert out["mean_after"] == pytest.approx(10.0)
    assert out["n_days"] == n
    assert out["missing_points"] == {"before": 0, "after": 0}


def test_early_step_before_day_seven_is_not_cut_off():
    out = narrative.onset(_rows_from_gaps(_alternating_step(3, 17, 0.0, 6.0, noise=0.2)))
    assert out["candidate_day"] == _day(3)
    # The 17 days from the step on alternate +0.2 / -0.2 starting with +0.2 on an even index:
    # 8 days at 6.2 and 9 days at 5.8, so the exact mean is 6 - 0.2/17 (not 6.0).
    assert out["mean_after"] == pytest.approx(6.0 - 0.2 / 17)


def test_late_step_inside_the_last_three_days_is_not_cut_off():
    out = narrative.onset(_rows_from_gaps(_alternating_step(18, 2, 0.0, 6.0, noise=0.2)))
    assert out["candidate_day"] == _day(18)
    assert out["mean_before"] == pytest.approx(0.0)


def test_last_single_day_can_be_the_after_segment():
    out = narrative.onset(_rows_from_gaps([0.0] * 9 + [7.0]))
    assert out["candidate_day"] == _day(9)
    assert out["mean_after"] == pytest.approx(7.0)


def test_waterfall_top_enums_param_is_gone_from_defaults_demo_config_and_narrative():
    assert "waterfall_top_enums" not in defaults.PARAMS
    root = Path(__file__).resolve().parents[1]
    rules = root / "demo" / "intake" / "workspace" / "rules.yaml"
    assert "waterfall_top_enums" not in rules.read_text(encoding="utf-8")
    assert "waterfall_top_enums" not in inspect.getsource(narrative)
    assert "top_enums" not in inspect.getsource(narrative)


def test_candidate_day_is_a_real_date_and_absent_calendar_days_are_just_not_counted():
    days = ["2024-02-26", "2024-02-27", "2024-02-28", "2024-03-01", "2024-03-02", "2024-03-04"]
    gaps = [0.0, 0.0, 0.0, 5.0, 5.0, 5.0]  # 02-29 and 03-03 are absent from the rows
    rows = [{"day": d, "cur_value": 10.0 + g, "base_value": 10.0} for d, g in zip(days, gaps)]
    out = narrative.onset(rows)
    assert out["candidate_day"] == "2024-03-01"
    assert out["n_days"] == 6
    assert out["mean_before"] == pytest.approx(0.0)
    assert out["mean_after"] == pytest.approx(5.0)


def test_n_days_is_passed_through_for_any_length():
    for n in (2, 5, 13, 14, 15, 40):
        out = narrative.onset(_rows_from_gaps([float(i % 3) for i in range(n)]))
        assert out["n_days"] == n
        assert out["candidate_day"] is not None


def test_no_fourteen_day_constant_and_no_window_default():
    assert not hasattr(narrative, "MIN_VALID_DAYS")
    params = inspect.signature(narrative.onset).parameters
    assert list(params) == ["rows"]
    assert all(p.default is inspect.Parameter.empty for p in params.values())


def test_onset_threshold_params_are_gone_from_defaults_and_demo_config():
    assert "onset_lookback_weeks" not in defaults.PARAMS
    assert "onset_min_shift_sd" not in defaults.PARAMS
    rules = Path(__file__).resolve().parents[1] / "demo" / "intake" / "workspace" / "rules.yaml"
    assert "onset_" not in rules.read_text(encoding="utf-8")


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
        "MIN_VALID_DAYS",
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


def test_one_valid_day_reports_one_point_missing_after_and_does_not_raise():
    out = narrative.onset(_rows_from_gaps([0.4]))
    assert out["n_days"] == 1
    assert out["candidate_day"] is None
    assert out["mean_before"] is None
    assert out["mean_after"] is None
    assert out["shift_in_sd"] is None
    assert out["missing_columns"] == []
    assert out["missing_points"] == {"before": 0, "after": 1}


def test_no_valid_day_reports_one_point_missing_on_each_side():
    out = narrative.onset(_rows_from_gaps([None, None, None]))
    assert out["n_days"] == 0
    assert out["candidate_day"] is None
    assert out["missing_points"] == {"before": 1, "after": 1}


def test_missing_points_are_counts_only_and_zero_when_the_split_exists():
    out = narrative.onset(_rows_from_gaps([0.1, 0.2, 0.3]))
    assert out["missing_points"] == {"before": 0, "after": 0}
    short = narrative.onset(_rows_from_gaps([0.1]))
    assert set(short["missing_points"]) == {"before", "after"}
    assert all(type(v) is int for v in short["missing_points"].values())


def test_five_days_still_names_a_candidate():
    out = narrative.onset(_rows_from_gaps([0.1, -0.1, 0.2, 5.0, 5.2]))
    assert out["n_days"] == 5
    assert out["candidate_day"] == _day(3)
    assert out["mean_before"] == pytest.approx(0.0666666667)
    assert out["mean_after"] == pytest.approx(5.1)
    assert out["missing_points"] == {"before": 0, "after": 0}


def test_thirteen_days_still_names_a_candidate():
    rows = _rows_from_gaps(_alternating_step(7, 6, 0.0, 3.0, noise=0.2))
    out = narrative.onset(rows)
    assert out["n_days"] == 13
    assert out["candidate_day"] == _day(7)
    assert out["mean_after"] == pytest.approx(3.0)
    assert out["shift_in_sd"] is not None


def test_three_days_reports_n_days_and_a_candidate():
    out = narrative.onset(_rows_from_gaps([1.0, 1.1, 0.9]))
    assert out["n_days"] == 3
    assert out["candidate_day"] is not None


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
    assert out["missing_points"] == {"before": 1, "after": 1}


def test_empty_rows_with_no_header_returns_missing_required_columns():
    out = narrative.onset([])
    assert out == {"missing_columns": ["day", "cur_value", "base_value"]}


def test_null_base_rows_are_not_valid_days():
    rows = _rows_from_gaps([0.0] * 10)
    rows.extend({"day": _day(10 + i), "cur_value": 4.0, "base_value": None} for i in range(10))
    out = narrative.onset(rows)
    assert out["n_days"] == 10
    assert out["candidate_day"] is not None
    assert out["mean_after"] == pytest.approx(0.0)  # the null-base days never entered the series


def test_alias_missing_column_matches_onset():
    rows = [{"day": _day(0), "cur_value": 1.0}]
    assert narrative.calc_onset_changepoint(rows) == narrative.onset(rows)
