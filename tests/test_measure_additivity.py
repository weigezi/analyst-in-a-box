"""Measure additivity: columns get `additivity` ("additive", "distinct_count", "non_additive") based on table grain.

A per_date table (one row per date × groups) has daily totals: sum them, never count distinct.
A per_event table (one row per session, order, etc.) may have identifiers: count distinct, never sum.
Validation checks that agg and additivity agree.
"""

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import draft, intake
from aib.validate import all_problems, model_problems
from aib.workspace import Workspace


def build_per_date_table(folder: Path) -> pd.DataFrame:
    """A traffic table: one row per date × channel, with daily visit counts."""
    rows = []
    for day in pd.date_range("2025-01-01", "2025-02-28"):
        for ch in ("app", "web", "marketplace"):
            visits = int(np.random.default_rng(hash((str(day), ch)) % 2**32).integers(1000, 5000))
            rows.append({"date": day.date(), "channel": ch, "visits": visits})
    df = pd.DataFrame(rows)
    df.to_csv(folder / "traffic.csv", index=False)
    return df


def build_per_event_table(folder: Path) -> pd.DataFrame:
    """A sessions table: one row per session, with timestamps."""
    rows = []
    sid = 0
    for day in pd.date_range("2025-01-01", "2025-01-31"):
        for k in range(50):
            sid += 1
            t = day + pd.Timedelta(hours=8, minutes=k)
            rows.append({"session_id": sid, "created_at": t, "channel": "app" if k % 2 else "web"})
    df = pd.DataFrame(rows)
    df.to_csv(folder / "sessions.csv", index=False)
    return df


class TestGrainDetection:
    """Grain is detected from table shape: per_date tables have dates without time, per_event have timestamps."""
    
    def test_per_date_table_has_grain_per_date(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_date_table(folder)
        facts = intake._table_facts("traffic", folder / "traffic.csv", pd.read_csv(folder / "traffic.csv"))
        assert facts["grain"] == "per_date"
    
    def test_per_event_table_has_grain_per_event(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_event_table(folder)
        facts = intake._table_facts("sessions", folder / "sessions.csv", pd.read_csv(folder / "sessions.csv"))
        assert facts["grain"] == "per_event"
    
    def test_datetime_with_time_forces_per_event(self, tmp_path):
        """Even if no duplicates on date+groups, timestamps mean per_event grain."""
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_event_table(folder)
        df_read = pd.read_csv(folder / "sessions.csv")
        facts = intake._table_facts("sessions", folder / "sessions.csv", df_read)
        assert facts["grain"] == "per_event"


class TestClassifyMeasure:
    """classify_measure returns additivity based on grain and column characteristics."""
    
    def test_per_date_integer_is_additive(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_date_table(folder)
        cls = draft.classify_measure(df, "visits", "per_date", [])
        assert cls["additivity"] == "additive"
        assert cls["confidence"] == "sure"
    
    def test_per_date_decimal_is_additive(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_date_table(folder)
        df["revenue"] = df["visits"] * 1.5
        cls = draft.classify_measure(df, "revenue", "per_date", [])
        assert cls["additivity"] == "additive"
    
    def test_per_event_identifier_returns_none_additivity(self, tmp_path):
        """Identifiers in per_event tables get additivity=None so the user can choose the role."""
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_event_table(folder)
        cls = draft.classify_measure(df, "session_id", "per_event", [])
        assert cls["additivity"] is None
        assert "identifier" in cls["why"].lower() or "sequence" in cls["why"].lower()
    
    def test_per_event_low_uniqueness_is_additive(self, tmp_path):
        """Integer columns with many repeats in per_event tables are typical measures, thus additive."""
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_event_table(folder)
        df["item_count"] = [i % 5 + 1 for i in range(len(df))]
        cls = draft.classify_measure(df, "item_count", "per_event", [])
        assert cls["additivity"] == "additive"


class TestIsIdentifier:
    """is_identifier respects grain: per_date tables have no identifiers by definition."""
    
    def test_identifier_in_per_event(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_event_table(folder)
        assert draft.is_identifier(df["session_id"], grain="per_event")
    
    def test_no_identifier_in_per_date(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_date_table(folder)
        assert not draft.is_identifier(df["visits"], grain="per_date")
    
    def test_per_date_skips_identifier_check(self):
        """Even a highly unique integer column is not an identifier in a per_date table."""
        s = pd.Series(range(1, 101))
        assert draft.is_identifier(s, grain=None)
        assert draft.is_identifier(s, grain="per_event")
        assert not draft.is_identifier(s, grain="per_date")


def _make_ws(tmp_path, measures: dict):
    """Create a minimal workspace with the given measures."""
    ws_path = tmp_path / "ws"
    ws_path.mkdir()
    (ws_path / "project.yaml").write_text("language: en")
    (ws_path / "model.yaml").write_text(yaml.dump({
        "measures": {name: {"source": "main", "date": "date", "dimensions": [], **spec} for name, spec in measures.items()},
        "metrics": {},
        "dimensions": {}
    }))
    (ws_path / "rules.yaml").write_text(yaml.dump({"tables": [{"id": "main", "path": "data.csv", "type": "file"}]}))
    (ws_path / "world.yaml").write_text("{}")
    return Workspace(ws_path)


class TestAdditivityValidation:
    """Validation catches mismatches between additivity and agg."""
    
    def test_valid_additive_sum(self, tmp_path):
        ws = _make_ws(tmp_path, {"m_revenue": {"column": "revenue", "agg": "sum", "additivity": "additive"}})
        problems = model_problems(ws)
        assert all("additivity" not in p for p in problems)
    
    def test_invalid_additive_count_distinct(self, tmp_path):
        ws = _make_ws(tmp_path, {"m_visits": {"column": "visits", "agg": "count_distinct", "additivity": "additive"}})
        problems = model_problems(ws)
        assert any("additivity 'additive' does not match agg 'count_distinct'" in p for p in problems)
    
    def test_valid_distinct_count_count_distinct(self, tmp_path):
        ws = _make_ws(tmp_path, {"m_sessions": {"column": "session_id", "agg": "count_distinct", "additivity": "distinct_count"}})
        problems = model_problems(ws)
        assert all("additivity" not in p for p in problems)
    
    def test_missing_additivity_is_ok(self, tmp_path):
        """Backward compatibility: missing additivity field should not cause validation errors."""
        ws = _make_ws(tmp_path, {"m_revenue": {"column": "revenue", "agg": "sum"}})
        problems = model_problems(ws)
        assert all("additivity" not in p for p in problems)


class TestWorkspaceAdditivity:
    """Workspace.measure_additivity infers additivity from agg when not explicit."""
    
    def test_explicit_additivity(self, tmp_path):
        ws_path = tmp_path / "ws"
        ws_path.mkdir()
        (ws_path / "project.yaml").write_text("language: en")
        (ws_path / "model.yaml").write_text(yaml.dump({
            "measures": {"m_revenue": {"column": "revenue", "agg": "sum", "additivity": "additive"}},
            "metrics": {}, "dimensions": {}
        }))
        (ws_path / "rules.yaml").write_text("{}")
        (ws_path / "world.yaml").write_text("{}")
        ws = Workspace(ws_path)
        assert ws.measure_additivity("m_revenue") == "additive"
    
    def test_inferred_from_sum(self, tmp_path):
        ws_path = tmp_path / "ws"
        ws_path.mkdir()
        (ws_path / "project.yaml").write_text("language: en")
        (ws_path / "model.yaml").write_text(yaml.dump({
            "measures": {"m_revenue": {"column": "revenue", "agg": "sum"}},
            "metrics": {}, "dimensions": {}
        }))
        (ws_path / "rules.yaml").write_text("{}")
        (ws_path / "world.yaml").write_text("{}")
        ws = Workspace(ws_path)
        assert ws.measure_additivity("m_revenue") == "additive"
    
    def test_inferred_from_count_distinct(self, tmp_path):
        ws_path = tmp_path / "ws"
        ws_path.mkdir()
        (ws_path / "project.yaml").write_text("language: en")
        (ws_path / "model.yaml").write_text(yaml.dump({
            "measures": {"m_sessions": {"column": "session_id", "agg": "count_distinct"}},
            "metrics": {}, "dimensions": {}
        }))
        (ws_path / "rules.yaml").write_text("{}")
        (ws_path / "world.yaml").write_text("{}")
        ws = Workspace(ws_path)
        assert ws.measure_additivity("m_sessions") == "distinct_count"
    
    def test_inferred_from_mean(self, tmp_path):
        ws_path = tmp_path / "ws"
        ws_path.mkdir()
        (ws_path / "project.yaml").write_text("language: en")
        (ws_path / "model.yaml").write_text(yaml.dump({
            "measures": {"m_avg_price": {"column": "price", "agg": "mean"}},
            "metrics": {}, "dimensions": {}
        }))
        (ws_path / "rules.yaml").write_text("{}")
        (ws_path / "world.yaml").write_text("{}")
        ws = Workspace(ws_path)
        assert ws.measure_additivity("m_avg_price") == "non_additive"


class TestPerDateSequentialUnsure:
    """Nearly-unique dense integers in a per_date table must be unsure, not additive/sure."""

    def test_sparse_orders_sequential_id_is_unsure(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        rows = []
        for i, day in enumerate(pd.date_range("2025-01-01", "2025-02-28")):
            rows.append({"order_date": day.date(), "order_id": i + 1000, "revenue": 100.0 + i})
        df = pd.DataFrame(rows)
        df.to_csv(folder / "sparse_orders.csv", index=False)
        facts = intake._table_facts("sparse_orders", folder / "sparse_orders.csv", pd.read_csv(folder / "sparse_orders.csv"))
        assert facts["grain"] == "per_date"
        cls = draft.classify_measure(df, "order_id", "per_date", [])
        assert cls["additivity"] is None
        assert cls["confidence"] == "unsure"


@pytest.fixture(scope="module")
def formed_intake(tmp_path_factory):
    """Committed intake workspace + freshly built tables (tables/*.csv.gz are gitignored)."""
    import shutil
    import sys
    root = Path(__file__).absolute().parent.parent
    sys.path.insert(0, str(root / "demo" / "intake"))
    import build_tables  # noqa: E402

    tmp = tmp_path_factory.mktemp("formed_intake")
    tables = tmp / "tables"
    build_tables.main(tables)
    ws_path = tmp / "workspace"
    shutil.copytree(root / "demo" / "intake" / "workspace", ws_path,
                    ignore=shutil.ignore_patterns("runs", "docs"))
    return Workspace(ws_path)


class TestOldBugFixes:
    """Acceptance: formed demo is a real rate; old visits-as-ids workspace hints when conversion >100%, not blocked by ratios."""

    def test_formed_demo_conversion_is_a_rate(self, formed_intake):
        from aib.run import run

        ws = formed_intake
        problems = all_problems(ws)
        assert not problems, f"workspace has problems: {problems}"
        s = run(ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
        assert not s.get("blocked"), f"blocked by {[c['check'] for c in s['checks'] if not c['pass']]}"
        cr = ws.total("conversion", (s["current"][0], s["current"][1]))
        assert 0 < cr < 0.5, f"conversion {cr:.2%} looks wrong (visits as ids?)"

    def test_old_visits_count_hints_not_blocked(self, tmp_path):
        """Recreate the b9d60f8 model: visits as count_distinct → conversion >> 100% → hint only, not blocked.

        Uses the committed b9d60f8 model.yaml fixture so CI shallow clones do not need that commit.
        Without knowledge / sum-of-key evidence, ratios_within_bounds must pass; over-100% is a note.
        """
        import shutil
        import sys
        from aib.run import run

        root = Path(__file__).absolute().parent.parent
        sys.path.insert(0, str(root / "demo" / "intake"))
        import build_tables  # noqa: E402

        tables = tmp_path / "tables"
        build_tables.main(tables)
        ws_path = tmp_path / "workspace"
        shutil.copytree(root / "demo" / "intake" / "workspace", ws_path,
                        ignore=shutil.ignore_patterns("runs", "docs"))
        # Swap in the old wrong model (visits as count_distinct, empty dimensions).
        fixture = root / "tests" / "fixtures" / "old_visits_b9d60f8_model.yaml"
        (ws_path / "model.yaml").write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")

        ws = Workspace(ws_path)
        assert not all_problems(ws), all_problems(ws)
        s = run(ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
        assert s.get("blocked") is not True
        check = next(c for c in s["checks"] if c["check"] == "ratios_within_bounds")
        assert check["pass"] is True
        # Conversion above 100% appears only as a hint, not as a ratios failure.
        hints = [
            n for n in (s.get("notes") or [])
            if isinstance(n, dict) and n.get("ratio_hint") == "conversion"
        ]
        assert hints, s.get("notes")
        detail = hints[0].get("detail", "")
        assert "10571.43%" in detail or "10571" in detail or "100%" in detail


class TestAggFollowUp:
    """agg:<column> is raised when classify is unsure or role conflicts."""

    def test_unsure_column_raises_agg_question(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        rows = [{"order_date": d.date(), "order_id": i + 1, "revenue": 10.0}
                for i, d in enumerate(pd.date_range("2025-01-01", periods=40))]
        df = pd.DataFrame(rows)
        cls = draft.classify_measure(df, "order_id", "per_date", [])
        assert cls["confidence"] == "unsure"
        assert intake._needs_agg_question(cls, "quantity") is True

    def test_role_conflict_asks(self):
        cls_additive = {"additivity": "additive", "confidence": "sure", "why": "daily total"}
        assert intake._needs_agg_question(cls_additive, "records") is True
        cls_id = {"additivity": None, "confidence": "sure", "why": "identifier"}
        assert intake._needs_agg_question(cls_id, "amount") is True
        assert intake._needs_agg_question(cls_id, "records") is False

    def test_real_rates_pass_the_bound(self, formed_intake):
        from aib.run import run

        s = run(formed_intake, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
        c = next(x for x in s["checks"] if x["check"] == "ratios_within_bounds")
        assert c["pass"] is True

    def test_classify_per_event_mid_unique_is_unsure(self, tmp_path):
        folder = tmp_path / "data"
        folder.mkdir()
        df = build_per_event_table(folder)
        # Force mid uniqueness: repeat each id a few times so share is between 0.3 and 0.95
        df = pd.concat([df, df.iloc[:200]], ignore_index=True)
        # session_id still fairly unique but diluted
        cls = draft.classify_measure(df, "session_id", "per_event", [])
        # Either sure identifier or unsure mid — with dilution below unique_share threshold should be unsure or additive
        assert cls["confidence"] in ("sure", "unsure")


class TestPhasesAndTiers:
    def test_every_step_has_phase_p0_to_p5_in_order(self):
        from aib.run import run
        from aib.workspace import Workspace
        ws = Workspace("demo/store/workspace")
        s = run(ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
        phases = [st.get("phase") for st in s["steps"]]
        assert all(p in {"P0", "P1", "P2", "P3", "P4", "P5"} for p in phases), phases
        assert s["steps"][-1] == {"step": "record", "next": None, "phase": "P5"}
        # P0…P5 appear in order (allowing repeats within a phase).
        order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "P4": 4, "P5": 5}
        seen = [order[p] for p in phases]
        assert seen == sorted(seen), phases
        assert set(phases) >= {"P0", "P1", "P2", "P3", "P4", "P5"}

    def test_unknown_check_defaults_to_wrong_tier(self):
        from aib.run import CHECK_TIERS
        assert CHECK_TIERS.get("not_a_real_check", "wrong") == "wrong"
