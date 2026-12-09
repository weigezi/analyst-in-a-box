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
