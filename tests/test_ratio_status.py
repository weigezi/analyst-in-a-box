"""Tests for ratio metric status: auto-built ratios must have status 'proposed' with a reason.

All test data is invented here; no external reference answers are used.
"""

import re
import pandas as pd
import pytest
import yaml
from pathlib import Path

from aib import draft, intake


ROW_COUNT_REASON = {
    "en": "denominator uses row count in place of visits",
    "zh": "分母用行数顶替访问数",
}
GRAIN_UNKNOWN_REASON = {
    "en": "grain cannot be determined",
    "zh": "粒度无法判断",
}
NOT_CONFIRMED_REASON = {
    "en": "not yet confirmed by user",
    "zh": "尚未经人确认",
}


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
        assert per_id["status_reason"] == NOT_CONFIRMED_REASON


class TestRatioStatusGrainWithLinks:
    """Test grain checking with actual parent/child table links."""

    def test_denominator_from_parent_table_via_links_no_downstream_warning(self):
        """Denominator from parent table (via links) -> proposed, reason does NOT mention downstream."""
        specs = [
            {"column": "item_price", "role": "amount", "source": "items", "date": "d", "dimensions": []},
            {"column": "order_total", "role": "quantity", "source": "orders", "date": "d", "dimensions": []},
        ]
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
        assert per_unit_metric["status_reason"] == NOT_CONFIRMED_REASON

    def test_denominator_from_child_table_via_links_has_downstream_warning(self):
        """Denominator from downstream detail table (via links) -> proposed, reason says downstream."""
        specs = [
            {"column": "order_total", "role": "amount", "source": "orders", "date": "d", "dimensions": []},
            {"column": "item_count", "role": "quantity", "source": "items", "date": "d", "dimensions": []},
        ]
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
        assert per_unit_metric["status_reason"]["en"] == "denominator is from a downstream detail table"
        assert per_unit_metric["status_reason"]["zh"] == "分母来自下游明细表"

    def test_no_links_passed_gives_grain_unknown(self):
        """No links or grain info -> proposed, reason says grain cannot be determined."""
        specs = [
            {"column": "amt", "role": "amount", "source": "table_a", "date": "d", "dimensions": []},
            {"column": "cnt", "role": "quantity", "source": "table_b", "date": "d", "dimensions": []},
        ]
        per_unit = {"amount": "amt", "quantity": "cnt"}
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, None, "orders", {"kind": "user"}, per_unit=per_unit, grain=None, links=None
        )
        per_unit_metric = metrics.get("per_unit")
        assert per_unit_metric is not None
        assert per_unit_metric["status"] == "proposed"
        assert per_unit_metric["status_reason"] == GRAIN_UNKNOWN_REASON


class TestRatioStatusGrainWithGrainInfo:
    """Test grain checking with actual grain information (from intake)."""

    def test_denominator_from_parent_via_grain_no_downstream_warning(self):
        """Denominator from parent table (via grain) -> proposed, reason does NOT mention downstream."""
        specs = [
            {"column": "item_price", "role": "amount", "source": "items", "date": "d", "dimensions": []},
            {"column": "order_total", "role": "quantity", "source": "orders", "date": "d", "dimensions": []},
        ]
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
        assert per_unit_metric["status_reason"] == NOT_CONFIRMED_REASON

    def test_denominator_from_child_via_grain_has_downstream_warning(self):
        """Denominator from downstream detail (via grain) -> proposed, reason says downstream."""
        specs = [
            {"column": "order_total", "role": "amount", "source": "orders", "date": "d", "dimensions": []},
            {"column": "item_count", "role": "quantity", "source": "items", "date": "d", "dimensions": []},
        ]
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
        assert per_unit_metric["status_reason"]["en"] == "denominator is from a downstream detail table"
        assert per_unit_metric["status_reason"]["zh"] == "分母来自下游明细表"


class TestRatioStatusVariants:
    """Variant cases: misleading names, Chinese names, records as visits."""

    def test_misleading_column_names_still_check_grain(self):
        """Variant 1: misleading column names don't affect grain-based status."""
        specs = [
            {"column": "parent_data", "role": "amount", "source": "child_table", "date": "d", "dimensions": []},
            {"column": "child_data", "role": "quantity", "source": "parent_table", "date": "d", "dimensions": []},
        ]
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
        assert per_unit_metric["status_reason"] == NOT_CONFIRMED_REASON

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
        assert per_id["status_reason"] == NOT_CONFIRMED_REASON

    def test_records_as_visits_true_and_false_differ(self):
        """Direct build_metrics: True and False must produce different, specific reasons."""
        specs = [
            {"column": "amt", "role": "amount", "source": "o", "date": "d", "dimensions": []},
            {"column": "rec", "role": "records", "source": "s", "date": "d", "dimensions": [], "count": {"column": None}},
        ]
        id_spec = {"column": "oid", "source": "o", "date": "d", "dimensions": []}

        _, metrics_true, _, _ = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}, records_as_visits=True
        )
        _, metrics_false, _, _ = draft.build_metrics(
            specs, id_spec, "orders", {"kind": "user"}, records_as_visits=False
        )

        conv_true = metrics_true.get("conversion")
        conv_false = metrics_false.get("conversion")
        assert conv_true is not None, "conversion must exist when records stand in for visits"
        assert conv_false is not None, "conversion must exist when records stand in for visits"

        assert conv_true["status"] == "proposed"
        assert conv_true["status_reason"] == ROW_COUNT_REASON

        assert conv_false["status"] == "proposed"
        assert conv_false["status_reason"] == GRAIN_UNKNOWN_REASON

        assert conv_true["status_reason"] != conv_false["status_reason"]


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
        ratio_identities = [i for i in identities if any(
            metrics.get(f, {}).get("kind") == "ratio" for f in i.get("factors", [])
        )]
        assert len(ratio_identities) > 0
        for ident in ratio_identities:
            assert ident["status"] == "proposed", f"identity {ident['id']} should be proposed"
            assert "status_reason" in ident, f"identity {ident['id']} must have status_reason"


def _confirm_with_followups(ws, answers):
    """Call intake.confirm, answering follow-up questions if raised."""
    try:
        return intake.confirm(ws, answers)
    except intake.NeedsAnswers:
        d2 = yaml.safe_load((ws / "draft.json").read_text(encoding="utf-8"))
        for q in d2.get("questions", []):
            qid = q["id"]
            if qid in answers:
                continue
            if qid.startswith("agg:"):
                answers[qid] = "distinct_count" if "session" in qid else "additive"
            elif qid.startswith("belongs:"):
                answers[qid] = "no"
        return intake.confirm(ws, answers)


class TestRecordsAsVisitsThroughIntake:
    """Test records_as_visits through the real intake entry point."""

    def test_intake_with_records_role_but_no_visits_uses_row_count_reason(self, tmp_path):
        """Drive intake.confirm: records role, no visits -> conversion has exact row-count reason."""
        tables_dir = tmp_path / "tables"
        tables_dir.mkdir()

        pd.DataFrame({
            "order_date": pd.date_range("2026-01-01", periods=100, freq="D").strftime("%Y-%m-%d"),
            "order_id": range(1, 101),
            "revenue": [100.0 + i for i in range(100)],
            "channel": ["web"] * 50 + ["app"] * 50,
        }).to_csv(tables_dir / "orders.csv", index=False)

        pd.DataFrame({
            "date": pd.date_range("2026-01-01", periods=100, freq="D").strftime("%Y-%m-%d"),
            "session_id": range(1001, 1101),
            "channel": ["web"] * 50 + ["app"] * 50,
        }).to_csv(tables_dir / "traffic.csv", index=False)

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
            "role:traffic.session_id": "records",
            "agg:traffic.session_id": "distinct_count",
        }
        _confirm_with_followups(ws, answers)

        model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
        conversion = model["metrics"].get("conversion")
        assert conversion is not None, "conversion must exist when records stand in for visits"
        assert conversion["status"] == "proposed"
        assert conversion["status_reason"]["en"] == ROW_COUNT_REASON["en"]
        assert conversion["status_reason"]["zh"] == ROW_COUNT_REASON["zh"]

    def test_intake_with_visits_role_does_not_use_row_count_reason(self, tmp_path):
        """Drive intake.confirm: visits role present -> conversion has grain-unknown, not row-count."""
        tables_dir = tmp_path / "tables"
        tables_dir.mkdir()

        pd.DataFrame({
            "order_date": pd.date_range("2026-01-01", periods=100, freq="D").strftime("%Y-%m-%d"),
            "order_id": range(1, 101),
            "revenue": [100.0 + i for i in range(100)],
            "channel": ["web"] * 50 + ["app"] * 50,
        }).to_csv(tables_dir / "orders.csv", index=False)

        pd.DataFrame({
            "date": pd.date_range("2026-01-01", periods=100, freq="D").strftime("%Y-%m-%d"),
            "visits": [500 + i for i in range(100)],
            "channel": ["web"] * 50 + ["app"] * 50,
        }).to_csv(tables_dir / "traffic.csv", index=False)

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
            "role:traffic.visits": "visits",
        }
        _confirm_with_followups(ws, answers)

        model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
        conversion = model["metrics"].get("conversion")
        assert conversion is not None, "conversion must exist when visits role is set"
        assert conversion["status"] == "proposed"
        assert conversion["status_reason"]["en"] == GRAIN_UNKNOWN_REASON["en"]
        assert conversion["status_reason"]["zh"] == GRAIN_UNKNOWN_REASON["zh"]


class TestYAMLNoAnchors:
    """Ensure committed YAML files don't have anchors/aliases."""

    def test_demo_model_yaml_has_no_anchors(self):
        """demo/intake/workspace/model.yaml must not contain YAML anchors or aliases."""
        model_path = Path(__file__).parent.parent / "demo" / "intake" / "workspace" / "model.yaml"
        if not model_path.exists():
            pytest.skip("Demo not built")

        content = model_path.read_text(encoding="utf-8")
        matches = re.compile(r"[&*]id\d+").findall(content)
        assert len(matches) == 0, f"model.yaml contains YAML anchors/aliases: {matches[:5]}"
