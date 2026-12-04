"""Tests for ratio metric status: auto-built ratios must have status 'proposed' with a reason."""

import pandas as pd
import pytest

from aib import draft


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
        assert "not yet confirmed" in per_id["status_reason"]["en"] or "尚未" in per_id["status_reason"]["zh"]
        # Should NOT mention downstream detail
        assert "downstream" not in per_id["status_reason"]["en"].lower()
        assert "下游" not in per_id["status_reason"]["zh"]

    def test_parent_table_denominator_is_proposed_no_downstream_warning(self):
        """Case C: denominator from parent table -> proposed, reason does NOT mention downstream."""
        specs = [
            {"column": "item_price", "role": "amount", "source": "items", "date": "d", "dimensions": []},
        ]
        id_spec = {"column": "item_id", "source": "items", "date": "d", "dimensions": []}
        # items is child, orders is parent
        grain = [{"child": "items", "parent": "orders", "child_link": "order_id", "parent_link": "order_id",
                  "child_rows": 1000, "parent_rows": 500, "sums": []}]
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}, grain=grain
        )
        per_id = metrics.get("per_id")
        assert per_id is not None
        assert per_id["status"] == "proposed"
        assert "status_reason" in per_id
        # Should NOT mention downstream detail since denominator is from same table as numerator in this case
        assert "downstream" not in per_id["status_reason"]["en"].lower()

    def test_downstream_detail_denominator_is_proposed_with_warning(self):
        """Case B: denominator from downstream detail table -> proposed, reason mentions downstream."""
        # Create specs where numerator comes from parent and denominator from child (downstream)
        specs = [
            {"column": "order_amount", "role": "amount", "source": "orders", "date": "d", "dimensions": []},
            {"column": "item_count", "role": "quantity", "source": "items", "date": "d", "dimensions": []},
        ]
        # Simulate a situation where we build metrics with grain showing items is child of orders
        grain = [{"child": "items", "parent": "orders", "child_link": "order_id", "parent_link": "order_id",
                  "child_rows": 1000, "parent_rows": 500, "sums": []}]
        
        # We need to test this through per_unit which creates amount/quantity ratio
        per_unit = {"amount": "order_amount", "quantity": "item_count"}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, None, "orders", {"kind": "user"}, per_unit=per_unit, grain=grain
        )
        per_unit_metric = metrics.get("per_unit")
        assert per_unit_metric is not None
        assert per_unit_metric["status"] == "proposed"
        assert "status_reason" in per_unit_metric
        # Should mention downstream detail
        assert "downstream" in per_unit_metric["status_reason"]["en"].lower() or \
               "下游" in per_unit_metric["status_reason"]["zh"]


class TestRatioStatusVariants:
    """Variant cases: misleading names, Chinese names, no grain info, records as visits."""

    def test_misleading_column_names_still_check_grain(self):
        """Variant 1: misleading column names don't affect grain-based status."""
        # Column named "parent_data" is actually from child table
        specs = [
            {"column": "parent_data", "role": "amount", "source": "child_table", "date": "d", "dimensions": []},
        ]
        id_spec = {"column": "id", "source": "child_table", "date": "d", "dimensions": []}
        grain = [{"child": "child_table", "parent": "parent_table", "child_link": "parent_id", "parent_link": "id",
                  "child_rows": 1000, "parent_rows": 100, "sums": []}]
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}, grain=grain
        )
        per_id = metrics.get("per_id")
        assert per_id is not None
        assert per_id["status"] == "proposed"
        assert "status_reason" in per_id

    def test_chinese_column_names_still_work(self):
        """Variant 2: Chinese column names work correctly."""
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
        assert per_id["status_reason"]["zh"]  # Chinese reason exists
        assert per_id["status_reason"]["en"]  # English reason exists

    def test_no_grain_info_is_proposed_with_unknown_reason(self):
        """Variant 3: no grain information -> proposed, reason says grain cannot be determined."""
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
        assert "cannot be determined" in per_unit_metric["status_reason"]["en"] or \
               "无法判断" in per_unit_metric["status_reason"]["zh"]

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
        assert "row count" in conversion["status_reason"]["en"].lower() or \
               "行数" in conversion["status_reason"]["zh"]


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
