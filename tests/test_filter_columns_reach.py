"""Tests for the filter-column-reachability feature.

The filter column must exist in the table being read; otherwise, the analysis
should fail with a clear error rather than silently returning unfiltered data.

The bug: workspace._apply_slice_filters silently skips filters when the column
doesn't exist in the dataframe, returning unfiltered results as if the filter
was applied.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pandas as pd
import pytest
import yaml

import c4support as c4
from aib import run as run_mod
from aib.workspace import Workspace

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws


def test_A_filter_column_exists_produces_correct_result(tmp_path):
    """When filter column exists: results are correct (防回退, should pass on 2580dc4)."""
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 10},
        {"region": "west", "amount_base": 50, "amount_cur": 90},
    ])
    root = write_ws(tmp_path / "valid", df, explored=True)
    ws = Workspace(root)
    # Filter by region='east' should give only east's amounts
    cur_total = ws.total("amount", tuple(CUR), {"region": "east"})
    base_total = ws.total("amount", tuple(BASE), {"region": "east"})
    assert cur_total == 10.0, f"expected 10, got {cur_total}"
    assert base_total == 100.0, f"expected 100, got {base_total}"


def _write_ws_with_bad_dimension(root: Path, df: pd.DataFrame) -> Path:
    """Write a workspace where a dimension points to a column that doesn't exist in the data.
    
    This triggers the bug in _apply_slice_filters: the dimension 'bad_dim' is valid,
    but it maps to 'missing_column_in_data' which doesn't exist in the actual CSV.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    df.to_csv(root / "data.csv", index=False)
    
    skip = {"order_date", "amount"}
    actual_cols = [c for c in df.columns if c not in skip]
    
    # Dimension bad_dim points to a column that doesn't exist
    dims = {d: {"label": d, "column": d} for d in actual_cols}
    dims["bad_dim"] = {"label": "bad dimension", "column": "missing_column_in_data"}
    
    with open(root / "project.yaml", "w") as f:
        yaml.safe_dump({
            "name": "test",
            "language": "en",
            "sources": {"data": {"type": "csv", "path": "data.csv", "date_columns": ["order_date"]}},
        }, f)
    
    with open(root / "model.yaml", "w") as f:
        yaml.safe_dump({
            "north_star": "amount",
            "measures": {
                "amount_m": {
                    "source": "data",
                    "agg": "sum",
                    "column": "amount",
                    "date": "order_date",
                    "dimensions": actual_cols + ["bad_dim"],
                },
            },
            "metrics": {"amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"}},
            "dimensions": dims,
            "exploration": {"stage": "E1"},
        }, f)
    
    from aib.defaults import rules as default_rules
    with open(root / "rules.yaml", "w") as f:
        yaml.safe_dump(default_rules(), f)
    
    with open(root / "world.yaml", "w") as f:
        yaml.safe_dump({"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []}, f)
    
    from aib import confirm_card
    confirm_card.confirm_card(root, {"card": "approve_direction", "quote": "direction ok"})
    
    return root


def test_B_filter_column_missing_raises_error(tmp_path):
    """When filter column does NOT exist in dataframe: raise FilterColumnMissing with bilingual message.
    
    This tests the main bug: dimension exists (passes ws.column()), but the actual
    column in the dataframe doesn't exist. Currently this is SILENTLY SKIPPED.
    """
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "missing_col", df)
    ws = Workspace(root)
    
    # Try to filter by bad_dim (dimension exists, but column doesn't exist in data)
    # On 2580dc4 this silently returns unfiltered total (100 instead of error)
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.total("amount", tuple(CUR), {"bad_dim": "value"})
    
    # Error message must be bilingual and include the column name
    err_msg = str(exc_info.value)
    assert "missing_column_in_data" in err_msg, f"should name the column, got: {err_msg}"
    assert "过滤列" in err_msg and "filter column" in err_msg.lower(), f"should be bilingual, got: {err_msg}"


def test_C_multiple_filters_one_missing_stops_entirely(tmp_path):
    """Multiple filters with one missing column: stop entirely, don't use remaining filters.
    
    When one filter column doesn't exist, the entire operation should fail.
    It must not silently apply only the valid filters.
    """
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "category": "A", "amount_base": 100, "amount_cur": 10},
        {"region": "east", "category": "B", "amount_base": 50, "amount_cur": 20},
        {"region": "west", "category": "A", "amount_base": 50, "amount_cur": 70},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "partial", df)
    ws = Workspace(root)
    
    # Filter has one valid column (region) and one invalid column (bad_dim)
    # On 2580dc4 this silently applies only the region filter (returns 30 for east)
    # It should fail with an error
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.total("amount", tuple(CUR), {"region": "east", "bad_dim": "value"})
    
    err_msg = str(exc_info.value)
    assert "missing_column_in_data" in err_msg, f"should name the column, got: {err_msg}"
    assert "过滤列" in err_msg and "filter column" in err_msg.lower(), f"should be bilingual, got: {err_msg}"


def test_E_exclude_column_missing_raises_error(tmp_path):
    """An exclude condition on a missing column must raise, not silently skip.
    
    The exclude path (xcols in _apply_slice_filters) must also raise
    FilterColumnMissing when the column doesn't exist in the dataframe.
    """
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "exclude_missing", df)
    ws = Workspace(root)
    
    # Set run_exclude to use the bad dimension (column doesn't exist in data)
    # This exercises the xcols path in _apply_slice_filters
    ws.run_exclude = {"bad_dim": ["value_to_exclude"]}
    
    # On 2580dc4 this silently returns unfiltered total (100 instead of error)
    # because xcols with missing column was skipped
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.total("amount", tuple(CUR))
    
    err_msg = str(exc_info.value)
    assert "missing_column_in_data" in err_msg, f"should name the column, got: {err_msg}"
    assert "过滤列" in err_msg and "filter column" in err_msg.lower(), f"should be bilingual, got: {err_msg}"


def test_F_valid_filter_plus_missing_exclude_raises_error(tmp_path):
    """A valid include filter combined with an exclude on a missing column must raise.
    
    Mixed case: the include filter works, but the exclude filter is on a column
    that doesn't exist. The whole operation should fail.
    """
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "category": "A", "amount_base": 100, "amount_cur": 10},
        {"region": "east", "category": "B", "amount_base": 50, "amount_cur": 20},
        {"region": "west", "category": "A", "amount_base": 50, "amount_cur": 70},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "mixed_exclude", df)
    ws = Workspace(root)
    
    # Set run_exclude with the bad dimension
    ws.run_exclude = {"bad_dim": ["value_to_exclude"]}
    
    # Try to filter by region (valid) while excluding by bad_dim (invalid)
    # This should fail because of the exclude column, not silently apply only the include
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.total("amount", tuple(CUR), {"region": "east"})
    
    err_msg = str(exc_info.value)
    assert "missing_column_in_data" in err_msg, f"should name the column, got: {err_msg}"
    assert "过滤列" in err_msg and "filter column" in err_msg.lower(), f"should be bilingual, got: {err_msg}"


def _write_ws_with_non_additive_metric(root: Path, df: pd.DataFrame) -> Path:
    """Write a workspace with a non-additive metric (mean) that goes through sources.aggregate.
    
    Non-additive metrics don't use _daily_frame/_apply_slice_filters; they go
    directly to sources.aggregate which has its own filter handling.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    df.to_csv(root / "data.csv", index=False)
    
    skip = {"order_date", "amount"}
    actual_cols = [c for c in df.columns if c not in skip]
    
    dims = {d: {"label": d, "column": d} for d in actual_cols}
    dims["bad_dim"] = {"label": "bad dimension", "column": "missing_column_in_data"}
    
    with open(root / "project.yaml", "w") as f:
        yaml.safe_dump({
            "name": "test",
            "language": "en",
            "sources": {"data": {"type": "csv", "path": "data.csv", "date_columns": ["order_date"]}},
        }, f)
    
    with open(root / "model.yaml", "w") as f:
        yaml.safe_dump({
            "north_star": "avg_amount",
            "measures": {
                "avg_amount_m": {
                    "source": "data",
                    "agg": "mean",  # non-additive: goes through sources.aggregate
                    "column": "amount",
                    "date": "order_date",
                    "dimensions": actual_cols + ["bad_dim"],
                },
            },
            "metrics": {"avg_amount": {"label": "Average Amount", "measure": "avg_amount_m", "unit": "currency"}},
            "dimensions": dims,
            "exploration": {"stage": "E1"},
        }, f)
    
    from aib.defaults import rules as default_rules
    with open(root / "rules.yaml", "w") as f:
        yaml.safe_dump(default_rules(), f)
    
    with open(root / "world.yaml", "w") as f:
        yaml.safe_dump({"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []}, f)
    
    from aib import confirm_card
    confirm_card.confirm_card(root, {"card": "approve_direction", "quote": "direction ok"})
    
    return root


def test_G_non_additive_filter_missing_raises_bilingual_error(tmp_path):
    """Non-additive metrics (mean, min, max) go through sources.aggregate, not _apply_slice_filters.
    
    When a filter column doesn't exist, sources.aggregate must raise FilterColumnMissing
    (not KeyError), with a bilingual message naming the column.
    """
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_non_additive_metric(tmp_path / "non_additive", df)
    ws = Workspace(root)
    
    # Filter by bad_dim on a non-additive metric
    # This goes through sources.aggregate, not _apply_slice_filters
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.total("avg_amount", tuple(CUR), {"bad_dim": "value"})
    
    err_msg = str(exc_info.value)
    # Must be bilingual (Chinese and English) and name the column
    assert "missing_column_in_data" in err_msg, f"should name the column, got: {err_msg}"
    assert "过滤列" in err_msg and "filter column" in err_msg.lower(), f"should be bilingual, got: {err_msg}"


def test_H_group_size_filter_missing_raises_bilingual_error(tmp_path):
    """group_size() with a missing filter column must raise FilterColumnMissing, not KeyError.
    
    The filters loop in group_size does d[col] which raises KeyError on missing column.
    It should raise FilterColumnMissing with bilingual message instead.
    """
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "group_size_filter", df)
    ws = Workspace(root)
    
    # group_size with a filter on bad_dim
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.group_size("amount_m", tuple(CUR), filters={"bad_dim": "value"})
    
    err_msg = str(exc_info.value)
    assert "missing_column_in_data" in err_msg, f"should name the column, got: {err_msg}"
    assert "过滤列" in err_msg and "filter column" in err_msg.lower(), f"should be bilingual, got: {err_msg}"


def test_I_group_size_exclude_missing_raises_bilingual_error(tmp_path):
    """group_size() with a missing exclude column must raise FilterColumnMissing, not silently skip.
    
    The run_exclude loop in group_size has `if col in d.columns:` which silently skips
    missing columns. It should raise FilterColumnMissing with bilingual message instead.
    """
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "group_size_exclude", df)
    ws = Workspace(root)
    
    # Set run_exclude with the bad dimension
    ws.run_exclude = {"bad_dim": ["value_to_exclude"]}
    
    # group_size should raise, not silently skip the exclude
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.group_size("amount_m", tuple(CUR))
    
    err_msg = str(exc_info.value)
    assert "missing_column_in_data" in err_msg, f"should name the column, got: {err_msg}"
    assert "过滤列" in err_msg and "filter column" in err_msg.lower(), f"should be bilingual, got: {err_msg}"


# ============================================================================
# CLI-level tests: exit code 2, bilingual stderr, no "Something went wrong"
# ============================================================================

def test_J_cli_filter_missing_exits_2_with_bilingual_error(tmp_path, capsys):
    """CLI must exit 2 with bilingual error when filter column is missing, no 'Something went wrong'.
    
    We test _plain_error directly with a FilterColumnMissing exception.
    This verifies:
    1. _plain_error recognizes FilterColumnMissing and returns bilingual message
    2. The message contains Chinese and English
    3. The message includes how-to-fix guidance
    
    The CLI exit code 2 behavior is verified by the fact that _plain_error returns
    a non-None value (see cli.main: 'return 2 if msg else 1').
    """
    from aib import cli
    from aib.workspace import FilterColumnMissing
    
    # Directly test _plain_error with a FilterColumnMissing exception
    exc = FilterColumnMissing("missing_column_in_data", "data")
    msg = cli._plain_error(exc, ["run", "--workspace", "/fake/path"])
    
    # _plain_error must return non-None for exit code 2
    assert msg is not None, "_plain_error should recognize FilterColumnMissing"
    
    # Must be bilingual
    assert "过滤列" in msg, f"should contain Chinese '过滤列', got: {msg}"
    assert "filter column" in msg.lower(), f"should contain 'filter column', got: {msg}"
    
    # Must mention the column and source
    assert "missing_column_in_data" in msg, f"should name the column, got: {msg}"
    assert "data" in msg, f"should name the source, got: {msg}"
    
    # Must have how-to-fix guidance
    assert "模型" in msg or "model" in msg.lower(), f"should mention model for how-to-fix, got: {msg}"
    
    # Verify exit code behavior: _plain_error returning non-None means exit 2
    # We verify this by checking that "Something went wrong" is NOT in the message
    # (which is what gets printed when _plain_error returns None)
    assert "Something went wrong" not in msg, f"should not use fallback wrapper, got: {msg}"


# ============================================================================
# Source name assertions (G must, others can)
# ============================================================================

def test_G2_non_additive_error_names_source_not_unknown(tmp_path):
    """Non-additive metric filter error must name the actual source, not 'unknown'."""
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_non_additive_metric(tmp_path / "source_name", df)
    ws = Workspace(root)
    
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.total("avg_amount", tuple(CUR), {"bad_dim": "value"})
    
    err = exc_info.value
    assert err.source == "data", f"source should be 'data', got: {err.source}"
    assert err.source != "unknown", f"source should not be 'unknown'"


def test_B2_additive_error_names_source(tmp_path):
    """Additive metric filter error should name the source."""
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "b2_source", df)
    ws = Workspace(root)
    
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.total("amount", tuple(CUR), {"bad_dim": "value"})
    
    err = exc_info.value
    assert err.source == "data", f"source should be 'data', got: {err.source}"


def test_H2_group_size_error_names_source(tmp_path):
    """group_size filter error should name the source."""
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "h2_source", df)
    ws = Workspace(root)
    
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.group_size("amount_m", tuple(CUR), filters={"bad_dim": "value"})
    
    err = exc_info.value
    assert err.source == "data", f"source should be 'data', got: {err.source}"


# ============================================================================
# Error message completeness (dimension id, how-to-fix)
# ============================================================================

def test_K_error_message_has_dimension_and_howto(tmp_path):
    """FilterColumnMissing message must have column name, source, and how-to-fix guidance."""
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "howto", df)
    ws = Workspace(root)
    
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.total("amount", tuple(CUR), {"bad_dim": "value"})
    
    err_msg = str(exc_info.value)
    # Must have the column name
    assert "missing_column_in_data" in err_msg, f"should name the column, got: {err_msg}"
    # Must have the source name
    assert "data" in err_msg, f"should name the source, got: {err_msg}"
    # Must be bilingual
    assert "过滤列" in err_msg, f"should have Chinese, got: {err_msg}"
    assert "filter column" in err_msg.lower(), f"should have English, got: {err_msg}"


# ============================================================================
# Re-raise tests: _cut, second_sides, second_time must not swallow FilterColumnMissing
# ============================================================================

def test_L_cut_does_not_swallow_filter_column_missing(tmp_path):
    """run._cut must re-raise FilterColumnMissing, not swallow it as a ValueError.
    
    _cut has `except ValueError` that records cut errors. FilterColumnMissing inherits
    ValueError, so without fix it would be swallowed and recorded in s['errors'].
    With the fix, it should propagate, not be recorded.
    
    We test _cut directly with a scope (filters) that triggers FilterColumnMissing.
    """
    from aib.workspace import Workspace, FilterColumnMissing
    from aib import run as run_mod
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "cut_swallow", df)
    ws = Workspace(root)
    
    # Create a minimal state that _cut expects
    s = {
        "metric": "amount",
        "base": tuple(BASE),
        "current": tuple(CUR),
        "filters": {},
        "errors": [],
        "cuts": [],
        "config": {},
    }
    
    # Call _cut directly with bad_dim filter in scope
    # FilterColumnMissing should propagate, NOT be recorded in s['errors']
    raised = False
    try:
        run_mod._cut(ws, s, "region", {"bad_dim": "value"}, [], "layer")
    except FilterColumnMissing:
        raised = True
    
    # The error should propagate (raised=True), not be swallowed and recorded
    assert raised, (
        "FilterColumnMissing should propagate, not be caught by except ValueError. "
        f"errors recorded: {s['errors']}"
    )

# ============================================================================
# Dimension id in error message tests
# ============================================================================

def test_O_error_has_dimension_id_in_exception_and_stderr(tmp_path, capsys):
    """FilterColumnMissing from quality._frame must include dimension id.
    
    Required by task: 报错要点名是哪个过滤条件或哪个维度（维度 id）
    - Exception object has dimension attribute set to the dimension id
    - Exception message has dimension id (中英文)
    
    Test fails on assertion when quality._frame does not raise FilterColumnMissing
    with dimension set. Before the fix, quality._frame raises KeyError, so 
    this test will fail because the exception type is wrong or dimension is not set.
    """
    from aib import quality
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "test_o", df)
    ws = Workspace(root)
    
    # Directly call quality._frame to trigger the error
    # Before fix: raises KeyError
    # After fix: raises FilterColumnMissing with dimension
    exc_caught = None
    try:
        quality._frame(ws, "amount_m", ("2026-10-01", "2026-10-07"), {"bad_dim": "value"})
    except FilterColumnMissing as e:
        exc_caught = e
    except KeyError:
        pass  # Before fix, this is what happens
    
    # Assert we caught FilterColumnMissing (not KeyError)
    assert exc_caught is not None, "quality._frame should raise FilterColumnMissing, not KeyError"
    
    # Assert dimension attribute exists and equals expected dimension id
    dim = getattr(exc_caught, "dimension", None)
    assert dim == "bad_dim", f"exception should have dimension='bad_dim', got: {dim!r}"
    
    # Exception message should include dimension id (中英文)
    err_msg = str(exc_caught)
    assert "bad_dim" in err_msg, f"exception message should include dimension id, got: {err_msg}"


def test_P_cli_via_main_exits_2_with_bilingual_error(tmp_path, capsys):
    """CLI via main() must exit 2 with bilingual error when filter column is missing.
    
    Required by task: 真正走命令行（subprocess 跑 cli，或调 cli.main(argv) 并捕获 stderr）
    - No mocking of cmd_run or any error chain
    - Exit code == 2
    - stderr has 「过滤列」and「filter column」and dimension id (bad_dim)
    - stderr does NOT have「Something went wrong」
    """
    from aib import cli
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "cli_main", df)
    
    # Call via CLI main() with filter that triggers FilterColumnMissing
    # No mocking - real aib run path through quality._frame etc.
    rc = cli.main(["run", "--workspace", str(root), "--metric", "amount",
                   "--current", "2026-10-01", "2026-10-07", "--base", "yoy",
                   "--filter", "bad_dim=value"])
    cap = capsys.readouterr()
    
    assert rc == 2, f"expected exit code 2, got {rc}"
    assert "过滤列" in cap.err, f"stderr should contain Chinese '过滤列', got: {cap.err}"
    assert "filter column" in cap.err.lower(), f"stderr should contain 'filter column', got: {cap.err}"
    assert "bad_dim" in cap.err, f"stderr should contain dimension id 'bad_dim', got: {cap.err}"
    assert "Something went wrong" not in cap.err, f"stderr should NOT contain 'Something went wrong', got: {cap.err}"


def test_Q_quality_frame_error_includes_source_name(tmp_path):
    """quality._frame FilterColumnMissing must include source name.
    
    Before the fix, quality._frame raised KeyError when filter column was missing.
    After the fix, it raises FilterColumnMissing with the source name.
    
    Test fails on assertion (not exception type) when fix is not applied.
    """
    from aib import quality
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "test_q", df)
    ws = Workspace(root)
    
    # Catch any exception, then assert it's the right type with right attributes
    exc = None
    try:
        quality._frame(ws, "amount_m", ("2026-10-01", "2026-10-07"), {"bad_dim": "value"})
    except Exception as e:
        exc = e
    
    assert exc is not None, "quality._frame should raise an exception for missing filter column"
    assert isinstance(exc, FilterColumnMissing), \
        f"quality._frame should raise FilterColumnMissing, got {type(exc).__name__}: {exc}"
    assert exc.source == "data", f"source should be 'data', got: {exc.source}"
    assert exc.dimension == "bad_dim", f"dimension should be 'bad_dim', got: {exc.dimension}"


def test_R_cli_stderr_includes_dimension_label(tmp_path, capsys):
    """CLI stderr should include dimension id (bad_dim).
    
    Required by task: 报错要点名是哪个过滤条件或哪个维度（维度 id）
    """
    from aib import cli
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "cli_dimension_label", df)
    
    rc = cli.main(["run", "--workspace", str(root), "--metric", "amount",
                   "--current", "2026-10-01", "2026-10-07", "--base", "yoy",
                   "--filter", "bad_dim=value"])
    cap = capsys.readouterr()
    
    # Should have dimension id in stderr
    assert "bad_dim" in cap.err, \
        f"stderr should contain dimension id 'bad_dim', got: {cap.err}"


def _write_ws_with_mean_metric_bad_dimension(root: Path, df: pd.DataFrame) -> Path:
    """Write a workspace with a mean metric where a dimension points to a missing column.
    
    Mean metrics go through sources.aggregate, which currently raises FilterColumnMissing
    without dimension id. This tests that the dimension id is included.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    df.to_csv(root / "data.csv", index=False)
    
    skip = {"order_date", "amount"}
    actual_cols = [c for c in df.columns if c not in skip]
    
    dims = {d: {"label": d, "column": d} for d in actual_cols}
    dims["bad_dim"] = {"label": "bad dimension", "column": "missing_column_in_data"}
    
    with open(root / "project.yaml", "w") as f:
        yaml.safe_dump({
            "name": "test",
            "language": "en",
            "sources": {"data": {"type": "csv", "path": "data.csv", "date_columns": ["order_date"]}},
        }, f)
    
    with open(root / "model.yaml", "w") as f:
        yaml.safe_dump({
            "north_star": "avg_amount",
            "measures": {
                "avg_amount_m": {
                    "source": "data",
                    "agg": "mean",  # mean goes through sources.aggregate
                    "column": "amount",
                    "date": "order_date",
                    "dimensions": actual_cols + ["bad_dim"],
                },
            },
            "metrics": {"avg_amount": {"label": "Average Amount", "measure": "avg_amount_m", "unit": "currency"}},
            "dimensions": dims,
            "exploration": {"stage": "E1"},
        }, f)
    
    from aib.defaults import rules as default_rules
    with open(root / "rules.yaml", "w") as f:
        yaml.safe_dump(default_rules(), f)
    
    with open(root / "world.yaml", "w") as f:
        yaml.safe_dump({"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []}, f)
    
    from aib import confirm_card
    confirm_card.confirm_card(root, {"card": "approve_direction", "quote": "direction ok"})
    
    return root


def test_S_mean_metric_filter_missing_has_dimension_id(tmp_path):
    """Mean metric with missing filter column should raise FilterColumnMissing with dimension id.
    
    Mean/min/max metrics go through sources.aggregate. The error should include dimension id.
    """
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_mean_metric_bad_dimension(tmp_path / "mean_metric", df)
    ws = Workspace(root)
    
    exc = None
    try:
        ws.total("avg_amount", tuple(CUR), {"bad_dim": "value"})
    except Exception as e:
        exc = e
    
    assert exc is not None, "ws.total should raise an exception for missing filter column"
    assert isinstance(exc, FilterColumnMissing), \
        f"ws.total should raise FilterColumnMissing, got {type(exc).__name__}: {exc}"
    assert exc.dimension == "bad_dim", f"dimension should be 'bad_dim', got: {exc.dimension}"


def test_T_mean_metric_cli_has_dimension_id(tmp_path, capsys):
    """CLI with mean metric and missing filter should show dimension id in stderr.
    
    Real aib run path, no monkeypatch.
    """
    from aib import cli
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_mean_metric_bad_dimension(tmp_path / "mean_cli", df)
    
    rc = cli.main(["run", "--workspace", str(root), "--metric", "avg_amount",
                   "--current", "2026-10-01", "2026-10-07", "--base", "yoy",
                   "--filter", "bad_dim=value"])
    cap = capsys.readouterr()
    
    assert rc == 2, f"expected exit code 2, got {rc}"
    assert "bad_dim" in cap.err, f"stderr should contain dimension id 'bad_dim', got: {cap.err}"
    assert "Something went wrong" not in cap.err, \
        f"stderr should NOT contain 'Something went wrong', got: {cap.err}"


# ============================================================================
# Source name assertions for remaining tests
# ============================================================================

def test_C2_multiple_filters_error_names_source(tmp_path):
    """Multiple filters with one missing should name the source in error."""
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "category": "A", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "category": "B", "amount_base": 100, "amount_cur": 50},
    ])
    # Need a workspace with region as valid dimension and bad_dim as bad dimension
    root = _write_ws_with_bad_dimension(tmp_path / "c2_source", df)
    ws = Workspace(root)
    
    with pytest.raises(FilterColumnMissing) as exc_info:
        # Try to filter by both region (valid) and bad_dim (invalid)
        ws.total("amount", tuple(CUR), {"region": "east", "bad_dim": "value"})
    
    err = exc_info.value
    assert err.source == "data", f"source should be 'data', got: {err.source}"


def test_E2_exclude_error_names_source(tmp_path):
    """Exclude filter error should name the source."""
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "e2_source", df)
    ws = Workspace(root)
    
    # Set run_exclude with the bad dimension
    ws.run_exclude = {"bad_dim": ["value_to_exclude"]}
    
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.total("amount", tuple(CUR))
    
    err = exc_info.value
    assert err.source == "data", f"source should be 'data', got: {err.source}"


def test_F2_valid_filter_plus_missing_exclude_names_source(tmp_path):
    """Valid filter + missing exclude error should name the source."""
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "f2_source", df)
    ws = Workspace(root)
    
    # Set run_exclude with the bad dimension
    ws.run_exclude = {"bad_dim": ["value_to_exclude"]}
    
    with pytest.raises(FilterColumnMissing) as exc_info:
        # Valid filter on region, bad exclude on bad_dim
        ws.total("amount", tuple(CUR), {"region": "east"})
    
    err = exc_info.value
    assert err.source == "data", f"source should be 'data', got: {err.source}"


def test_I2_group_size_exclude_error_names_source(tmp_path):
    """group_size exclude error should name the source."""
    from aib.workspace import FilterColumnMissing
    
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 50},
        {"region": "west", "amount_base": 100, "amount_cur": 50},
    ])
    root = _write_ws_with_bad_dimension(tmp_path / "i2_source", df)
    ws = Workspace(root)
    
    # Set run_exclude with the bad dimension
    ws.run_exclude = {"bad_dim": ["value_to_exclude"]}
    
    with pytest.raises(FilterColumnMissing) as exc_info:
        ws.group_size("amount_m", tuple(CUR))
    
    err = exc_info.value
    assert err.source == "data", f"source should be 'data', got: {err.source}"
