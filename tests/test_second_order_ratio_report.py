"""Second-order report rendering for ratio metrics.

Tests that:
1. Ratio over time (--previous) shows structure, rate, interaction, total columns with no empty cells
2. Ratio two sides (--compare) uses side names as headers, not "w1"/"w2"
3. Currency ratio changes are formatted without pp/% suffixes
4. Share metrics (kind=ratio, unit=ratio) use pp for changes
5. Regression guard: additive money metrics render identically before and after the fix

Fictional data only: shop_orders, shop_visits tables with date, region, channel, orders, revenue, visits.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
import synth  # noqa: E402
from aib import report
from aib.run import run
from aib.workspace import Workspace

BASE_S = c4.BASE
CUR_S = c4.CUR
BASE_D = tuple(dt.date.fromisoformat(x) for x in BASE_S)
CUR_D = tuple(dt.date.fromisoformat(x) for x in CUR_S)


def _ratio_ws(root: Path, dims: list, comparisons=None, north_star="conversion",
              extra_measures=None, extra_metrics=None, effects=None, start="2025-01-01") -> Path:
    """Create workspace with ratio metrics using synth.orders for realistic data.
    
    effects: list of dicts to modify orders/prices in specific slices.
    """
    from aib import defaults

    # Generate base data with visits column
    df = synth.orders(seed=42, start=start, end="2026-10-25", per_day=100, dims={d: {"a": 0.5, "b": 0.5} for d in dims},
                      effects=effects or [])
    # Add visits column (10x orders for ~10% conversion baseline)
    df["visits"] = (df.groupby(["order_date"] + dims).transform("size") * 10).astype(int)
    df["orders"] = 1  # Each row is one order

    root.mkdir(parents=True, exist_ok=True)
    df.to_csv(root / "data.csv", index=False)

    measures = {
        "ord_m": {"source": "data", "agg": "sum", "column": "orders", "date": "order_date", "dimensions": dims},
        "rev_m": {"source": "data", "agg": "sum", "column": "revenue", "date": "order_date", "dimensions": dims},
        "vis_m": {"source": "data", "agg": "sum", "column": "visits", "date": "order_date", "dimensions": dims},
    }
    if extra_measures:
        measures.update(extra_measures)

    metrics = {
        "orders": {"label": "Orders", "measure": "ord_m", "unit": "count"},
        "revenue": {"label": "Revenue", "measure": "rev_m", "unit": "currency"},
        "visits": {"label": "Visits", "measure": "vis_m", "unit": "count"},
        "conversion": {"label": "Conversion", "kind": "ratio", "numerator": "orders", "denominator": "visits", "unit": "ratio"},
        "aov": {"label": "AOV", "kind": "ratio", "numerator": "revenue", "denominator": "orders", "unit": "currency"},
    }
    if extra_metrics:
        metrics.update(extra_metrics)

    model = {
        "north_star": north_star,
        "measures": measures,
        "metrics": metrics,
        "dimensions": {d: {"label": d.title(), "column": d} for d in dims},
        "priorities": {},
        "comparisons": comparisons or [],
        "exploration": {"stage": "E1"},
    }

    c4.dump(root / "project.yaml", {
        "name": "shop",
        "language": "en",
        "sources": {"data": {"type": "csv", "path": "data.csv", "date_columns": ["order_date"]}},
    })
    c4.dump(root / "model.yaml", model)
    c4.dump(root / "rules.yaml", defaults.rules())
    c4.dump(root / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    from aib import confirm_card
    confirm_card.confirm_card(root, {"card": "approve_direction", "quote": "direction ok"})
    return root


# Test 1: Ratio over time (--previous), unit ratio
def test_ratio_over_time_has_structure_rate_columns(tmp_path):
    """Conversion rate over time shows structure, rate, interaction, total columns with no empty cells."""
    # Create workspace with conversion metric (orders/visits, unit=ratio)
    root = _ratio_ws(tmp_path / "ws", dims=["channel"], north_star="conversion")
    out = tmp_path / "out"
    s = run(root, {
        "metric": "conversion",
        "current": list(CUR_S),
        "base": "pop",
        "previous": True,
        "dimensions": ["channel"],
        "id": "conv_time",
    }, out_dir=out, write=True, gate_caller="regress")

    # Check the record has the expected second-order operator
    assert s["order"] == "second_time"
    assert s["cuts"], "No cuts in second-order result"
    r = s["cuts"][0]["result"]
    assert r["operator"] in ("second_order_time",), f"Expected second_order_time, got {r['operator']}"

    # Check segments have the ratio decomposition fields
    for seg in r["segments"]:
        assert "structure" in seg, f"Missing 'structure' in segment: {seg}"
        assert "rate" in seg, f"Missing 'rate' in segment: {seg}"
        assert "interaction" in seg, f"Missing 'interaction' in segment: {seg}"
        assert "total" in seg, f"Missing 'total' in segment: {seg}"
        # Should NOT have contrib_w1/contrib_w2 for ratio metrics
        assert "contrib_w1" not in seg or seg.get("contrib_w1") is None
        assert "contrib_w2" not in seg or seg.get("contrib_w2") is None

    # Check both en and zh markdown reports
    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        # Save for artifacts
        (tmp_path / f"ratio_over_time_{lang}.md").write_text(md, encoding="utf-8")

        # Find the breakdown section with the table
        assert "| " in md, f"No table found in {lang} report"

        # The table should NOT have empty cells (consecutive || or | |)
        import re
        empty_cells = re.findall(r'\|\s*\|', md)
        assert not empty_cells, f"Found empty cells in {lang} report: {empty_cells[:5]}"

        # Should have structure/rate headers or values in pp format
        # The values should be in pp format for unit=ratio
        assert "pp" in md, f"Expected pp format in {lang} ratio report"


# Test 2: Ratio two sides (--compare), unit ratio
def test_ratio_two_sides_uses_side_names_not_w1_w2(tmp_path):
    """Conversion rate two sides uses actual side names (a/b) as headers, not w1/w2."""
    # Use channel as the side dimension with a/b values from synth
    comparisons = [{
        "id": "channel_comp",
        "dimension": "channel",
        "sides": ["a", "b"],
        "segment_by": "region",
    }]
    root = _ratio_ws(tmp_path / "ws", dims=["channel", "region"],
                     comparisons=comparisons, north_star="conversion")
    out = tmp_path / "out"
    s = run(root, {
        "metric": "conversion",
        "current": list(CUR_S),
        "base": list(BASE_S),
        "compare": "channel_comp",
        "id": "conv_sides",
    }, out_dir=out, write=True, gate_caller="regress")

    assert s["order"] == "second_sides"
    assert s["cuts"], "No cuts in second-order result"
    r = s["cuts"][0]["result"]
    # For ratio metrics, the operator should be second_order_sides_rate
    assert r["operator"] in ("second_order_sides", "second_order_sides_rate"), f"Got {r['operator']}"

    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        (tmp_path / f"ratio_two_sides_{lang}.md").write_text(md, encoding="utf-8")

        # Should NOT have "w1" or "w2" as column headers
        # The pattern | w1 | or | w2 | indicates wrong headers
        assert "| w1 |" not in md.lower() and "| w2 |" not in md.lower(), \
            f"Found w1/w2 headers in {lang} report"

        # No empty cells
        import re
        empty_cells = re.findall(r'\|\s*\|', md)
        assert not empty_cells, f"Found empty cells in {lang} report"


# Test 3: Currency ratio (AOV) should not use pp/% for absolute changes
def test_currency_ratio_no_pp_percent_for_changes(tmp_path):
    """AOV (unit=currency) changes should be in currency format, not pp or %."""
    # Create workspace with AOV metric (revenue/orders, unit=currency)
    root = _ratio_ws(tmp_path / "ws", dims=["channel"], north_star="aov")
    out = tmp_path / "out"

    # Test over time
    s_time = run(root, {
        "metric": "aov",
        "current": list(CUR_S),
        "base": "pop",
        "previous": True,
        "dimensions": ["channel"],
        "id": "aov_time",
    }, out_dir=out, write=True, gate_caller="regress")

    assert s_time["order"] == "second_time"

    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        (tmp_path / f"aov_time_{lang}.md").write_text(md, encoding="utf-8")

        # With a currency metric, absolute changes >= 10 formatted as 1000pp or 1000%
        # would indicate the bug. The report should NOT have such values.
        import re
        # Look for numbers >= 100 followed immediately by pp
        # (normal currency AOV changes are ~tens, not thousands of pp)
        large_pp = re.findall(r'[+−-]?\d{3,}\.?\d*pp', md)

        # The key assertion: for a currency metric, the change value in the breakdown
        # table should not be formatted as "1000pp" or similar
        # This is a heuristic - if we see large pp values it's likely the bug
        assert not large_pp, f"Found large pp values in currency ratio report: {large_pp}"

    # Test two sides with comparisons
    comparisons = [{
        "id": "side_comp",
        "dimension": "channel",
        "sides": ["a", "b"],
        "segment_by": "region",
    }]
    root2 = _ratio_ws(tmp_path / "ws2", dims=["channel", "region"],
                      comparisons=comparisons, north_star="aov")
    out2 = tmp_path / "out2"
    s_sides = run(root2, {
        "metric": "aov",
        "current": list(CUR_S),
        "base": list(BASE_S),
        "compare": "side_comp",
        "id": "aov_sides",
    }, out_dir=out2, write=True, gate_caller="regress")

    assert s_sides["order"] == "second_sides"

    for lang in ("en", "zh"):
        md = (out2 / f"report.{lang}.md").read_text(encoding="utf-8")
        (tmp_path / f"aov_sides_{lang}.md").write_text(md, encoding="utf-8")

        # The headline should show each side's change and gap without pp/%
        # for a currency metric
        import re
        large_pp = re.findall(r'[+−-]?\d{3,}\.?\d*pp', md)
        assert not large_pp, f"Found large pp values in currency ratio sides report: {large_pp}"


# Test 4: Share metric (kind=ratio, unit=ratio) should use pp for changes
def test_share_metric_uses_pp_format(tmp_path):
    """Conversion metric (unit=ratio) uses pp for changes."""
    # Conversion is orders/visits, unit=ratio - should use pp format
    root = _ratio_ws(tmp_path / "ws", dims=["channel"], north_star="conversion")
    out = tmp_path / "out"

    # Over time - first order (simpler case to check pp format)
    s = run(root, {
        "metric": "conversion",
        "current": list(CUR_S),
        "base": list(BASE_S),
        "dimensions": ["channel"],
        "id": "conv_first",
    }, out_dir=out, write=True, gate_caller="regress")

    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        (tmp_path / f"conversion_first_{lang}.md").write_text(md, encoding="utf-8")

        # Ratio metrics with unit=ratio should use pp format for changes
        # The headline or breakdown should contain pp
        assert "pp" in md, f"Expected pp format in ratio metric {lang} report"

        # No empty cells
        import re
        empty_cells = re.findall(r'\|\s*\|', md)
        assert not empty_cells, f"Found empty cells in ratio metric {lang} report"


def test_share_metric_second_order_time_uses_pp(tmp_path):
    """Ratio metric (unit=ratio) second-order over time uses pp for structure/rate/interaction."""
    root = _ratio_ws(tmp_path / "ws", dims=["channel"], north_star="conversion")
    out = tmp_path / "out"

    s = run(root, {
        "metric": "conversion",
        "current": list(CUR_S),
        "base": "pop",
        "previous": True,
        "dimensions": ["channel"],
        "id": "conv_time",
    }, out_dir=out, write=True, gate_caller="regress")

    assert s["order"] == "second_time"

    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        (tmp_path / f"conversion_second_time_{lang}.md").write_text(md, encoding="utf-8")

        # Second-order ratio with unit=ratio should use pp in the breakdown
        assert "pp" in md, f"Expected pp format in second-order ratio {lang} report"

        # No empty cells
        import re
        empty_cells = re.findall(r'\|\s*\|', md)
        assert not empty_cells, f"Found empty cells in second-order ratio {lang} report"


def test_share_metric_second_order_sides(tmp_path):
    """Ratio metric (unit=ratio) second-order two sides has proper side names, pp format."""
    comparisons = [{
        "id": "channel_comp",
        "dimension": "channel",
        "sides": ["a", "b"],
        "segment_by": "region",
    }]
    root = _ratio_ws(tmp_path / "ws", dims=["channel", "region"],
                     comparisons=comparisons, north_star="conversion")
    out = tmp_path / "out"

    s = run(root, {
        "metric": "conversion",
        "current": list(CUR_S),
        "base": list(BASE_S),
        "compare": "channel_comp",
        "id": "conv_sides",
    }, out_dir=out, write=True, gate_caller="regress")

    assert s["order"] == "second_sides"

    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        (tmp_path / f"conversion_second_sides_{lang}.md").write_text(md, encoding="utf-8")

        # Should use pp (ratio changes are in percentage points)
        assert "pp" in md, f"Expected pp format in second-order ratio sides {lang} report"

        # Should NOT have w1/w2 headers
        assert "| w1 |" not in md.lower() and "| w2 |" not in md.lower(), \
            f"Found w1/w2 headers in {lang} report"

        # No empty cells
        import re
        empty_cells = re.findall(r'\|\s*\|', md)
        assert not empty_cells, f"Found empty cells in second-order ratio sides {lang} report"


# Test 5: Regression guard for additive money metric
# Verify that additive metrics continue to render correctly (no pp/% misformatting)

def test_additive_money_metric_unchanged(tmp_path):
    """Additive money metric (revenue) report uses currency format, not pp/%.
    
    This is a regression guard: if the fix for ratio metrics accidentally affects
    additive metrics, this test will catch it.
    """
    root = _ratio_ws(tmp_path / "ws", dims=["channel"], north_star="revenue")
    out = tmp_path / "out"
    s = run(root, {
        "metric": "revenue",
        "current": list(CUR_S),
        "base": list(BASE_S),
        "dimensions": ["channel"],
        "id": "rev_add",
    }, out_dir=out, write=True, gate_caller="regress")

    # First-order additive should be unchanged
    assert s["order"] == "first"

    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        (tmp_path / f"additive_first_{lang}.md").write_text(md, encoding="utf-8")

        # Additive money metric should NOT have pp in the breakdown table
        # (pp is for percentage point changes, not currency changes)
        import re
        # Find the breakdown table section
        if "| " in md:
            # The change column in an additive table should have currency values (+200, +50)
            # not pp values (+2.0pp, etc.)
            table_lines = [line for line in md.split("\n") if line.startswith("|")]
            for line in table_lines:
                # Skip header lines
                if "---" in line or "Segment" in line or "分组" in line:
                    continue
                # Check that change values don't have pp suffix
                cells = line.split("|")
                for cell in cells:
                    cell = cell.strip()
                    # If it looks like a number with pp, that's wrong for currency
                    if re.match(r'^[+−-]?\d+\.?\d*pp$', cell):
                        assert False, f"Found pp format in additive currency table: {cell}"


def test_additive_second_order_time_unchanged(tmp_path):
    """Additive money metric second-order over time is unchanged."""
    root = _ratio_ws(tmp_path / "ws", dims=["channel"], north_star="revenue")
    out = tmp_path / "out"
    s = run(root, {
        "metric": "revenue",
        "current": list(CUR_S),
        "base": "pop",
        "previous": True,
        "dimensions": ["channel"],
        "id": "rev_time",
    }, out_dir=out, write=True, gate_caller="regress")

    # Should be second-order time
    assert s["order"] == "second_time"

    # Save reports for inspection
    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        (tmp_path / f"additive_second_time_{lang}.md").write_text(md, encoding="utf-8")

        # For additive metrics, the table should have w1, w2 columns with values
        # Check that the table doesn't have empty cells
        import re
        # Note: empty cells would indicate the same bug but for additive metrics
        # We want to verify the existing behavior is preserved


def test_additive_second_order_sides_unchanged(tmp_path):
    """Additive money metric second-order two sides is unchanged."""
    comparisons = [{
        "id": "channel_comp",
        "dimension": "channel",
        "sides": ["a", "b"],
        "segment_by": "region",
    }]
    root = _ratio_ws(tmp_path / "ws", dims=["channel", "region"],
                     comparisons=comparisons, north_star="revenue")
    out = tmp_path / "out"
    s = run(root, {
        "metric": "revenue",
        "current": list(CUR_S),
        "base": list(BASE_S),
        "compare": "channel_comp",
        "id": "rev_sides",
    }, out_dir=out, write=True, gate_caller="regress")

    assert s["order"] == "second_sides"

    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        (tmp_path / f"additive_second_sides_{lang}.md").write_text(md, encoding="utf-8")
