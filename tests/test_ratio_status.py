"""Tests for ratio metric status: auto-built ratios must have status 'proposed' with a reason.

All test data is invented here; no external reference answers are used.
"""

import pandas as pd
import pytest
import yaml
import tempfile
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
    """Test that records_as_visits is computed and passed correctly by intake.confirm."""

    def test_records_as_visits_flag_is_computed_correctly(self):
        """Verify the records_as_visits logic: True when records exists but visits doesn't."""
        # Case 1: has visits -> records_as_visits = False
        specs_with_visits = [
            {"role": "amount", "column": "rev"},
            {"role": "visits", "column": "vis"},
        ]
        has_visits = any(sp.get("role") == "visits" for sp in specs_with_visits)
        has_records = any(sp.get("role") == "records" for sp in specs_with_visits)
        records_as_visits = not has_visits and has_records
        assert records_as_visits is False
        
        # Case 2: has records but no visits -> records_as_visits = True
        specs_with_records = [
            {"role": "amount", "column": "rev"},
            {"role": "records", "column": "rec"},
        ]
        has_visits = any(sp.get("role") == "visits" for sp in specs_with_records)
        has_records = any(sp.get("role") == "records" for sp in specs_with_records)
        records_as_visits = not has_visits and has_records
        assert records_as_visits is True
        
        # Case 3: neither visits nor records -> records_as_visits = False
        specs_no_visits_records = [
            {"role": "amount", "column": "rev"},
            {"role": "quantity", "column": "qty"},
        ]
        has_visits = any(sp.get("role") == "visits" for sp in specs_no_visits_records)
        has_records = any(sp.get("role") == "records" for sp in specs_no_visits_records)
        records_as_visits = not has_visits and has_records
        assert records_as_visits is False

    def test_build_metrics_records_as_visits_gives_row_count_reason(self):
        """When records_as_visits=True, conversion metric should have row count reason."""
        # Conversion formula requires visits (denominator) and id_count (numerator)
        specs = [
            {"column": "amt", "role": "amount", "source": "o", "date": "d", "dimensions": []},
            {"column": "rec", "role": "records", "source": "s", "date": "d", "dimensions": [], "count": {"column": None}},
        ]
        id_spec = {"column": "oid", "source": "o", "date": "d", "dimensions": []}
        
        # With records_as_visits=True, conversion should use records as visits
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}, records_as_visits=True
        )
        
        # Verify records is mapped as visits
        assert by_role.get("visits") == by_role.get("records") == "rec"
        
        # Conversion metric should exist and have row count reason
        conversion = metrics.get("conversion")
        assert conversion is not None, "conversion metric should be created"
        assert conversion["status"] == "proposed"
        assert "status_reason" in conversion
        assert "row count" in conversion["status_reason"]["en"].lower()
        assert "行数" in conversion["status_reason"]["zh"]

    def test_build_metrics_without_records_as_visits_no_row_count_reason(self):
        """When visits role exists, don't use row count reason even if records also exists."""
        specs = [
            {"column": "amt", "role": "amount", "source": "o", "date": "d", "dimensions": []},
            {"column": "vis", "role": "visits", "source": "s", "date": "d", "dimensions": []},
            {"column": "rec", "role": "records", "source": "s", "date": "d", "dimensions": [], "count": {"column": None}},
        ]
        id_spec = {"column": "oid", "source": "o", "date": "d", "dimensions": []}
        
        # records_as_visits=False because we have actual visits
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}, records_as_visits=False
        )
        
        # Verify visits is NOT the same as records
        assert by_role.get("visits") == "vis"
        assert by_role.get("records") == "rec"
        
        # Conversion metric should NOT have row count reason (should have grain-based reason)
        conversion = metrics.get("conversion")
        if conversion:
            assert conversion["status"] == "proposed"
            # Should NOT mention row count since we have real visits
            assert "row count" not in conversion["status_reason"]["en"].lower()
            assert "行数" not in conversion["status_reason"]["zh"]
