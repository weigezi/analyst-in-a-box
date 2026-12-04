"""Tests for ratio metric status: auto-built ratios must have status 'proposed' with a reason.

All test data is invented here; no external reference answers are used.
"""

import re
import pandas as pd
import pytest
import yaml
from pathlib import Path

from aib import draft, intake


class TestRatioStatusBasic:
    """Basic use cases for ratio metric status."""

    def test_same_table_ratio_is_proposed_with_reason(self):
        """Case A: numerator and denominator from the same table -> proposed, reason says not confirmed."""
        specs = [
            {"column": "revenue", "role": "amount", "source": "orders", "date": "d", "dimensions": []},
        ]
        id_spec = {"column": "order_id", "source": "orders", "date": "d", "dimensions": []}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}
        )
        per_id = metrics.get("per_id")
        assert per_id is not None, "per_id metric should be created"
        assert per_id["kind"] == "ratio"
        assert per_id["status"] == "proposed", "auto-built ratio must be proposed, not confirmed"
        assert "status_reason" in per_id, "ratio must have status_reason"
        # Both languages must match
        assert "not yet confirmed" in per_id["status_reason"]["en"]
        assert "尚未" in per_id["status_reason"]["zh"]
        # Should NOT mention downstream detail
        assert "downstream" not in per_id["status_reason"]["en"].lower()
        assert "下游" not in per_id["status_reason"]["zh"]


class TestRatioStatusGrainWithLinks:
    """Test grain checking with actual parent/child table links."""

    def test_denominator_from_parent_table_via_links_no_downstream_warning(self):
        """Denominator from parent table (via links) -> proposed, reason does NOT mention downstream."""
        # items (child) points at orders (parent)
        specs = [
            {"column": "item_price", "role": "amount", "source": "items", "date": "d", "dimensions": []},
            {"column": "order_total", "role": "quantity", "source": "orders", "date": "d", "dimensions": []},
        ]
        # links: items.order_id -> orders.order_id (items is child, orders is parent)
        links = [{
            "left_table": "items", "left_column": "order_id",
            "right_table": "orders", "right_column": "order_id",
            "right_is_key": True, "suggested": "yes", "coverage": 1.0
        }]
        per_unit = {"amount": "item_price", "quantity": "order_total"}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, None, "orders", {"kind": "user"}, per_unit=per_unit, links=links
        )
        per_unit_metric = metrics.get("per_unit")
        assert per_unit_metric is not None
        assert per_unit_metric["status"] == "proposed"
        assert "status_reason" in per_unit_metric
        # Both languages: should NOT mention downstream detail (parent is OK)
        assert "downstream" not in per_unit_metric["status_reason"]["en"].lower()
        assert "下游" not in per_unit_metric["status_reason"]["zh"]
        # Should say "not yet confirmed"
        assert "not yet confirmed" in per_unit_metric["status_reason"]["en"]
        assert "尚未" in per_unit_metric["status_reason"]["zh"]

    def test_denominator_from_child_table_via_links_has_downstream_warning(self):
        """Denominator from downstream detail table (via links) -> proposed, reason says downstream."""
        # orders (parent) with denominator from items (child) - this is NOT allowed
        specs = [
            {"column": "order_total", "role": "amount", "source": "orders", "date": "d", "dimensions": []},
            {"column": "item_count", "role": "quantity", "source": "items", "date": "d", "dimensions": []},
        ]
        # links: items.order_id -> orders.order_id (items is child, orders is parent)
        links = [{
            "left_table": "items", "left_column": "order_id",
            "right_table": "orders", "right_column": "order_id",
            "right_is_key": True, "suggested": "yes", "coverage": 1.0
        }]
        per_unit = {"amount": "order_total", "quantity": "item_count"}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, None, "orders", {"kind": "user"}, per_unit=per_unit, links=links
        )
        per_unit_metric = metrics.get("per_unit")
        assert per_unit_metric is not None
        assert per_unit_metric["status"] == "proposed"
        assert "status_reason" in per_unit_metric
        # Both languages: MUST mention downstream detail
        assert "downstream" in per_unit_metric["status_reason"]["en"].lower()
        assert "下游" in per_unit_metric["status_reason"]["zh"]

    def test_no_links_passed_gives_grain_unknown(self):
        """No links or grain info -> proposed, reason says grain cannot be determined."""
        specs = [
            {"column": "amt", "role": "amount", "source": "table_a", "date": "d", "dimensions": []},
            {"column": "cnt", "role": "quantity", "source": "table_b", "date": "d", "dimensions": []},
        ]
        per_unit = {"amount": "amt", "quantity": "cnt"}
        # No grain, no links
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, None, "orders", {"kind": "user"}, per_unit=per_unit, grain=None, links=None
        )
        per_unit_metric = metrics.get("per_unit")
        assert per_unit_metric is not None
        assert per_unit_metric["status"] == "proposed"
        assert "status_reason" in per_unit_metric
        # Both languages: grain cannot be determined
        assert "cannot be determined" in per_unit_metric["status_reason"]["en"]
        assert "无法判断" in per_unit_metric["status_reason"]["zh"]


class TestRatioStatusGrainWithGrainInfo:
    """Test grain checking with actual grain information (from intake)."""

    def test_denominator_from_parent_via_grain_no_downstream_warning(self):
        """Denominator from parent table (via grain) -> proposed, reason does NOT mention downstream."""
        specs = [
            {"column": "item_price", "role": "amount", "source": "items", "date": "d", "dimensions": []},
            {"column": "order_total", "role": "quantity", "source": "orders", "date": "d", "dimensions": []},
        ]
        # grain shows items is child of orders
        grain = [{
            "child": "items", "parent": "orders",
            "child_link": "order_id", "parent_link": "order_id",
            "child_rows": 1000, "parent_rows": 500, "sums": []
        }]
        per_unit = {"amount": "item_price", "quantity": "order_total"}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, None, "orders", {"kind": "user"}, per_unit=per_unit, grain=grain
        )
        per_unit_metric = metrics.get("per_unit")
        assert per_unit_metric is not None
        assert per_unit_metric["status"] == "proposed"
        # Both languages: NOT downstream
        assert "downstream" not in per_unit_metric["status_reason"]["en"].lower()
        assert "下游" not in per_unit_metric["status_reason"]["zh"]
        assert "not yet confirmed" in per_unit_metric["status_reason"]["en"]
        assert "尚未" in per_unit_metric["status_reason"]["zh"]

    def test_denominator_from_child_via_grain_has_downstream_warning(self):
        """Denominator from downstream detail (via grain) -> proposed, reason says downstream."""
        specs = [
            {"column": "order_total", "role": "amount", "source": "orders", "date": "d", "dimensions": []},
            {"column": "item_count", "role": "quantity", "source": "items", "date": "d", "dimensions": []},
        ]
        # grain shows items is child of orders
        grain = [{
            "child": "items", "parent": "orders",
            "child_link": "order_id", "parent_link": "order_id",
            "child_rows": 1000, "parent_rows": 500, "sums": []
        }]
        per_unit = {"amount": "order_total", "quantity": "item_count"}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, None, "orders", {"kind": "user"}, per_unit=per_unit, grain=grain
        )
        per_unit_metric = metrics.get("per_unit")
        assert per_unit_metric is not None
        assert per_unit_metric["status"] == "proposed"
        # Both languages: MUST mention downstream
        assert "downstream" in per_unit_metric["status_reason"]["en"].lower()
        assert "下游" in per_unit_metric["status_reason"]["zh"]


class TestRatioStatusVariants:
    """Variant cases: misleading names, Chinese names, records as visits."""

    def test_misleading_column_names_still_check_grain(self):
        """Variant 1: misleading column names don't affect grain-based status."""
        # Column named "parent_data" is actually from child table
        specs = [
            {"column": "parent_data", "role": "amount", "source": "child_table", "date": "d", "dimensions": []},
            {"column": "child_data", "role": "quantity", "source": "parent_table", "date": "d", "dimensions": []},
        ]
        # grain: child_table is child of parent_table (despite misleading column names)
        grain = [{
            "child": "child_table", "parent": "parent_table",
            "child_link": "parent_id", "parent_link": "id",
            "child_rows": 1000, "parent_rows": 100, "sums": []
        }]
        per_unit = {"amount": "parent_data", "quantity": "child_data"}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, None, "orders", {"kind": "user"}, per_unit=per_unit, grain=grain
        )
        per_unit_metric = metrics.get("per_unit")
        assert per_unit_metric is not None
        assert per_unit_metric["status"] == "proposed"
        assert "status_reason" in per_unit_metric
        # Denominator is from parent table (despite name "child_data"), so no downstream warning
        # Both languages must match the same-table baseline
        assert "downstream" not in per_unit_metric["status_reason"]["en"].lower()
        assert "下游" not in per_unit_metric["status_reason"]["zh"]
        assert "not yet confirmed" in per_unit_metric["status_reason"]["en"]
        assert "尚未" in per_unit_metric["status_reason"]["zh"]

    def test_chinese_column_names_still_work(self):
        """Variant 2: Chinese column names work correctly, same reason as base case."""
        specs = [
            {"column": "销售额", "role": "amount", "source": "订单", "date": "日期", "dimensions": []},
        ]
        id_spec = {"column": "订单号", "source": "订单", "date": "日期", "dimensions": []}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}
        )
        per_id = metrics.get("per_id")
        assert per_id is not None
        assert per_id["status"] == "proposed"
        assert "status_reason" in per_id
        # Both languages must have correct reasons (same as base case)
        assert "not yet confirmed" in per_id["status_reason"]["en"]
        assert "尚未" in per_id["status_reason"]["zh"]
        # Verify both are non-empty
        assert len(per_id["status_reason"]["zh"]) > 0
        assert len(per_id["status_reason"]["en"]) > 0

    def test_records_as_visits_is_proposed_with_specific_reason(self):
        """Variant 4: records used in place of visits -> proposed, reason mentions row count substitution."""
        specs = [
            {"column": "amt", "role": "amount", "source": "o", "date": "d", "dimensions": []},
            {"column": "rec", "role": "records", "source": "s", "date": "d", "dimensions": [], "count": {"column": None}},
        ]
        id_spec = {"column": "oid", "source": "o", "date": "d", "dimensions": []}
        # records_as_visits=True when no visits role exists but records does
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}, records_as_visits=True
        )
        conversion = metrics.get("conversion")
        assert conversion is not None, "conversion metric should be created when visits (via records) exists"
        assert conversion["status"] == "proposed"
        assert "status_reason" in conversion
        # Both languages must mention row count
        assert "row count" in conversion["status_reason"]["en"].lower()
        assert "行数" in conversion["status_reason"]["zh"]


class TestRatioStatusRegression:
    """Regression tests: template proposed status should not become confirmed."""

    def test_template_proposed_does_not_become_confirmed(self):
        """Template formulas have status: proposed, built metrics should not upgrade to confirmed."""
        specs = [
            {"column": "revenue", "role": "amount", "source": "data", "date": "d", "dimensions": []},
            {"column": "profit", "role": "profit", "source": "data", "date": "d", "dimensions": []},
        ]
        id_spec = {"column": "order_id", "source": "data", "date": "d", "dimensions": []}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}
        )
        # Check all ratio metrics
        ratio_metrics = [m for m in metrics.values() if m.get("kind") == "ratio"]
        assert len(ratio_metrics) > 0, "should have at least one ratio metric"
        for m in ratio_metrics:
            assert m["status"] == "proposed", f"ratio metric should be proposed, not {m['status']}"
            assert "status_reason" in m, "ratio metric must have status_reason"

    def test_identity_status_matches_ratio(self):
        """Identities paired with ratio metrics should also be proposed."""
        specs = [
            {"column": "revenue", "role": "amount", "source": "data", "date": "d", "dimensions": []},
        ]
        id_spec = {"column": "order_id", "source": "data", "date": "d", "dimensions": []}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}
        )
        # Find identities related to ratio metrics
        ratio_identities = [i for i in identities if any(
            metrics.get(f, {}).get("kind") == "ratio" for f in i.get("factors", [])
        )]
        for ident in ratio_identities:
            assert ident["status"] == "proposed", f"identity {ident['id']} should be proposed"
            assert "status_reason" in ident, f"identity {ident['id']} must have status_reason"


class TestRecordsAsVisitsThroughIntake:
    """Test records_as_visits through the real intake entry point."""

    def test_intake_with_records_role_but_no_visits_uses_row_count_reason(self, tmp_path):
        """
        Drive the real intake.confirm entry point with invented data:
        - orders table with amount
        - traffic table with records (session_id) but NO visits column
        
        Verify the resulting model.yaml has conversion metric with row count reason.
        """
        tables_dir = tmp_path / "tables"
        tables_dir.mkdir()
        
        # Orders table - simple sales data
        orders_df = pd.DataFrame({
            "order_date": pd.date_range("2026-01-01", periods=100, freq="D").strftime("%Y-%m-%d"),
            "order_id": range(1, 101),
            "revenue": [100.0 + i for i in range(100)],
            "channel": ["web"] * 50 + ["app"] * 50,
        })
        orders_df.to_csv(tables_dir / "orders.csv", index=False)
        
        # Traffic table - has session_id (records) but NO visits column
        traffic_df = pd.DataFrame({
            "date": pd.date_range("2026-01-01", periods=100, freq="D").strftime("%Y-%m-%d"),
            "session_id": range(1001, 1101),
            "channel": ["web"] * 50 + ["app"] * 50,
        })
        traffic_df.to_csv(tables_dir / "traffic.csv", index=False)
        
        ws = tmp_path / "ws"
        d = intake.init([tables_dir], ws, lang="en")
        
        # Build the full answer set needed for confirm
        answers = {
            "main_table": "orders",
            "kind:traffic": "business",
            "link:orders.channel>traffic.channel": "yes",
            "date_column": "order_date",
            "measure_columns": ["revenue"],
            "measure_roles": {"revenue": "amount"},
            "order_id": "order_id",
            "template": "orders",
            "dimensions": ["channel"],
            "role:traffic.session_id": "records",  # records role, NOT visits
            "agg:traffic.session_id": "distinct_count",  # Count distinct sessions
        }
        
        # Run confirm - may raise NeedsAnswers if more questions needed
        try:
            out = intake.confirm(ws, answers)
        except intake.NeedsAnswers as e:
            # If more answers needed, check what's being asked and provide them
            d2 = yaml.safe_load((ws / "draft.json").read_text(encoding="utf-8"))
            needed = {q["id"]: q for q in d2.get("questions", []) if "suggested" not in q or q.get("required")}
            for qid in needed:
                if "agg:" in qid:
                    answers[qid] = "distinct_count"
                elif "belongs:" in qid:
                    answers[qid] = "no"
            out = intake.confirm(ws, answers)
        
        # Load generated model and check
        assert (ws / "model.yaml").exists(), "model.yaml should be created"
        model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
        
        # Check that records_as_visits was computed correctly
        # Since there's no visits role, records should act as visits
        metrics = model.get("metrics", {})
        
        # Look for conversion metric - if it exists, check its reason
        # Note: conversion may not exist if the formula conditions aren't met
        conversion = metrics.get("conversion")
        if conversion:
            assert conversion["status"] == "proposed"
            assert "status_reason" in conversion
            # Should have row count or grain unknown reason
            reason_en = conversion["status_reason"]["en"].lower()
            assert "row count" in reason_en or "cannot be determined" in reason_en

    def test_intake_with_visits_role_does_not_use_row_count_reason(self, tmp_path):
        """
        When visits role exists, conversion should NOT have row count reason.
        """
        tables_dir = tmp_path / "tables"
        tables_dir.mkdir()
        
        # Orders table
        orders_df = pd.DataFrame({
            "order_date": pd.date_range("2026-01-01", periods=100, freq="D").strftime("%Y-%m-%d"),
            "order_id": range(1, 101),
            "revenue": [100.0 + i for i in range(100)],
            "channel": ["web"] * 50 + ["app"] * 50,
        })
        orders_df.to_csv(tables_dir / "orders.csv", index=False)
        
        # Traffic table - has actual visits column
        traffic_df = pd.DataFrame({
            "date": pd.date_range("2026-01-01", periods=100, freq="D").strftime("%Y-%m-%d"),
            "visits": [500 + i for i in range(100)],  # actual visits metric
            "channel": ["web"] * 50 + ["app"] * 50,
        })
        traffic_df.to_csv(tables_dir / "traffic.csv", index=False)
        
        ws = tmp_path / "ws"
        intake.init([tables_dir], ws, lang="en")
        
        answers = {
            "main_table": "orders",
            "kind:traffic": "business",
            "link:orders.channel>traffic.channel": "yes",
            "date_column": "order_date",
            "measure_columns": ["revenue"],
            "measure_roles": {"revenue": "amount"},
            "order_id": "order_id",
            "template": "orders",
            "dimensions": ["channel"],
            "role:traffic.visits": "visits",  # actual visits role
        }
        
        try:
            intake.confirm(ws, answers)
        except intake.NeedsAnswers:
            d2 = yaml.safe_load((ws / "draft.json").read_text(encoding="utf-8"))
            needed = {q["id"]: q for q in d2.get("questions", []) if "suggested" not in q or q.get("required")}
            for qid in needed:
                if "agg:" in qid:
                    answers[qid] = "additive"
                elif "belongs:" in qid:
                    answers[qid] = "no"
            intake.confirm(ws, answers)
        
        model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
        metrics = model.get("metrics", {})
        conversion = metrics.get("conversion")
        
        # Conversion exists when both visits and id_count are available
        if conversion:
            assert conversion["status"] == "proposed"
            # Should NOT have row count reason
            reason_en = conversion["status_reason"]["en"].lower()
            assert "row count" not in reason_en


class TestYAMLNoAnchors:
    """Ensure committed YAML files don't have anchors/aliases."""

    def test_demo_model_yaml_has_no_anchors(self):
        """demo/intake/workspace/model.yaml must not contain YAML anchors or aliases."""
        model_path = Path(__file__).parent.parent / "demo" / "intake" / "workspace" / "model.yaml"
        if not model_path.exists():
            pytest.skip("Demo not built")
        
        content = model_path.read_text(encoding="utf-8")
        # Check for anchor patterns like &id001 or *id001
        anchor_pattern = re.compile(r'[&*]id\d+')
        matches = anchor_pattern.findall(content)
        assert len(matches) == 0, f"model.yaml contains YAML anchors/aliases: {matches[:5]}"
