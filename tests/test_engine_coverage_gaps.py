"""Engine coverage gaps (Round 3): pr35-5 (skipped_sources evidence in quality.py),
combo-4 (two-side vs one-side cross concentration arithmetic), pr35-10 (filter-isolated
cross decomposition), and pr35-11 (resolve_run_slice / sources.aggregate merged filters).

Synthetic neutral data only.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import draft, quality
from aib.explanation_cells import cell_numbers
from aib.ops.additive import decompose
from aib.sources import aggregate
from aib.workspace import Workspace, window


def _aux_skipped_ws(tmp_path: Path) -> Workspace:
    """Main table 'orders' has 'region'; auxiliary table 'visits' lacks 'region'."""
    ws = tmp_path / "ws"
    ws.mkdir()
    orders_rows = []
    visits_rows = []
    for day_offset in range(14):
        d = (dt.date(2026, 3, 1) + dt.timedelta(days=day_offset)).isoformat()
        for reg, amt in (("North", 100.0 + day_offset), ("South", 80.0)):
            orders_rows.append({"order_id": f"o-{d}-{reg}", "date": d, "region": reg, "channel": "web", "amount": amt})
        visits_rows.append({"date": d, "channel": "web", "sessions": 50.0 + day_offset})
    pd.DataFrame(orders_rows).to_csv(ws / "orders.csv", index=False)
    pd.DataFrame(visits_rows).to_csv(ws / "visits.csv", index=False)

    draft._dump(ws / "project.yaml", {
        "name": "aux_gap",
        "language": "zh",
        "sources": {
            "orders": {"type": "csv", "path": "orders.csv", "date_columns": ["date"], "key": "order_id"},
            "visits": {"type": "csv", "path": "visits.csv", "date_columns": ["date"]},
        },
    })
    draft._dump(ws / "model.yaml", {
        "north_star": "revenue",
        "measures": {
            "revenue": {"source": "orders", "column": "amount", "agg": "sum", "date": "date",
                        "dimensions": ["region", "channel"]},
            "sessions": {"source": "visits", "column": "sessions", "agg": "sum", "date": "date",
                         "dimensions": ["channel"]},
        },
        "metrics": {
            "revenue": {"measure": "revenue", "unit": "currency"},
            "sessions": {"measure": "sessions", "unit": "count"},
        },
        "dimensions": {
            "region": {"column": "region"},
            "channel": {"column": "channel"},
        },
    })
    draft._dump(ws / "rules.yaml", {"params": {}})
    draft._dump(ws / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    return Workspace(ws)


# ---------- pr35 5: AuxiliarySourceSkipped -> explicit skipped_sources (not 0) ----------

def test_pr35_5_blank_share_records_skipped_source_not_zero(tmp_path):
    ws = _aux_skipped_ws(tmp_path)
    cur = (dt.date(2026, 3, 8), dt.date(2026, 3, 14))
    res = quality.blank_share(ws, "sessions", ["channel"], cur, filters={"region": "North"})
    assert res != (0, 0), "blank_share must not return (0, 0) pretending skipped auxiliary table is 0"
    assert isinstance(res, dict)
    assert res.get("blank") is None and res.get("rows") is None
    skipped = res.get("skipped_sources") or []
    assert len(skipped) == 1
    assert skipped[0]["source"] == "visits"
    assert skipped[0]["not_zero"] is True
    assert "不是 0" in skipped[0]["note"] or "not 0" in skipped[0]["note"].lower()


def test_pr35_5_data_notes_records_skipped_source_instead_of_silently_continuing(tmp_path):
    ws = _aux_skipped_ws(tmp_path)
    base = (dt.date(2026, 3, 1), dt.date(2026, 3, 7))
    cur = (dt.date(2026, 3, 8), dt.date(2026, 3, 14))
    notes = quality.data_notes(ws, ["revenue", "sessions"], base, cur, filters={"region": "North"})
    skipped_notes = [n for n in notes if n.get("note") == "auxiliary_source_skipped"]
    assert len(skipped_notes) == 1
    item = skipped_notes[0]
    assert item["source"] == "visits"
    assert item["not_zero"] is True
    assert item["reason"] == "missing_filter_column"
    assert any(n.get("source") == "orders" and n.get("column") == "amount" for n in notes)


def test_pr35_5_assess_surfaces_skipped_sources_with_table_reason_and_not_zero(tmp_path):
    ws = _aux_skipped_ws(tmp_path)
    base = (dt.date(2026, 3, 1), dt.date(2026, 3, 7))
    cur = (dt.date(2026, 3, 8), dt.date(2026, 3, 14))
    out = quality.assess(
        ws, "sessions", base, cur, filters={"region": "North"},
        jump_lookback_weeks=2, top_rows=5,
    )
    skipped = out.get("skipped_sources") or []
    assert any(s["source"] == "visits" and s["not_zero"] is True and s["reason"] == "missing_filter_column" for s in skipped)
    single_chk = next(c for c in out["checks"] if c["check"] == "no_single_row_dominates")
    assert any(s["source"] == "visits" and s["not_zero"] is True for s in single_chk.get("skipped_sources") or [])


# ---------- combo 4: two-side concentration vs one-side-only concentration (arithmetic) ----------

def test_combo4_both_sides_concentrated_yields_high_cross_and_marginal_shares(tmp_path):
    df = c4.pair([
        {"alpha": "a", "beta": "m", "amount_base": 10, "amount_cur": 110},
        {"alpha": "a", "beta": "n", "amount_base": 10, "amount_cur": 12},
        {"alpha": "b", "beta": "m", "amount_base": 10, "amount_cur": 13},
        {"alpha": "b", "beta": "n", "amount_base": 10, "amount_cur": 11},
    ])
    ws = Workspace(c4.write_ws(tmp_path / "ws", df, tables=c4.DRILL))
    base, cur = window(*c4.BASE), window(*c4.CUR)
    marg_a = decompose(ws.segments("amount", ["alpha"], base, cur))
    marg_b = decompose(ws.segments("amount", ["beta"], base, cur))
    joint = decompose(ws.segments("amount", ["alpha", "beta"], base, cur))
    assert marg_a["closed"] and marg_b["closed"] and joint["closed"]
    sa = cell_numbers(next(s for s in marg_a["segments"] if s["key"] == "a"), marg_a)["contribution"]
    sb = cell_numbers(next(s for s in marg_b["segments"] if s["key"] == "m"), marg_b)["contribution"]
    scross = cell_numbers(next(s for s in joint["segments"] if s["key"] == "a / m"), joint)["contribution"]
    assert sa > 0.9 and sb > 0.9 and scross > 0.9


def test_combo4_one_side_only_keeps_other_marginal_dispersed(tmp_path):
    df = c4.pair([
        {"alpha": "a", "beta": "m1", "amount_base": 10, "amount_cur": 35},
        {"alpha": "a", "beta": "m2", "amount_base": 10, "amount_cur": 35},
        {"alpha": "a", "beta": "m3", "amount_base": 10, "amount_cur": 35},
        {"alpha": "b", "beta": "m1", "amount_base": 10, "amount_cur": 11},
    ])
    ws = Workspace(c4.write_ws(tmp_path / "ws", df, tables=c4.DRILL))
    base, cur = window(*c4.BASE), window(*c4.CUR)
    marg_a = decompose(ws.segments("amount", ["alpha"], base, cur))
    marg_b = decompose(ws.segments("amount", ["beta"], base, cur))
    sa = cell_numbers(next(s for s in marg_a["segments"] if s["key"] == "a"), marg_a)["contribution"]
    max_sb = max(cell_numbers(s, marg_b)["contribution"] for s in marg_b["segments"])
    assert sa > 0.95
    assert max_sb < 0.4


# ---------- pr35 10: cross decomposition keeps distinct filters isolated ----------

def test_pr35_10_cross_decomposition_keeps_question_filters_isolated(tmp_path):
    df = c4.pair([
        {"scope_k": "s1", "alpha": "a", "beta": "m", "amount_base": 10, "amount_cur": 40},
        {"scope_k": "s2", "alpha": "a", "beta": "m", "amount_base": 10, "amount_cur": 210},
    ])
    ws = Workspace(c4.write_ws(tmp_path / "ws", df, tables=c4.DRILL))
    base, cur = window(*c4.BASE), window(*c4.CUR)
    j1 = decompose(ws.segments("amount", ["alpha", "beta"], base, cur, {"scope_k": "s1"}))
    j2 = decompose(ws.segments("amount", ["alpha", "beta"], base, cur, {"scope_k": "s2"}))
    assert j1["total_delta"] == pytest.approx(30.0)
    assert j2["total_delta"] == pytest.approx(200.0)


def test_pr35_10_same_cross_cell_under_different_filters_produces_distinct_totals(tmp_path):
    df = c4.pair([
        {"scope_k": "east", "alpha": "a", "beta": "m", "amount_base": 20, "amount_cur": 50},
        {"scope_k": "west", "alpha": "a", "beta": "m", "amount_base": 20, "amount_cur": 10},
    ])
    ws = Workspace(c4.write_ws(tmp_path / "ws", df, tables=c4.DRILL))
    base, cur = window(*c4.BASE), window(*c4.CUR)
    je = decompose(ws.segments("amount", ["alpha", "beta"], base, cur, {"scope_k": "east"}))
    jw = decompose(ws.segments("amount", ["alpha", "beta"], base, cur, {"scope_k": "west"}))
    assert je["total_delta"] == pytest.approx(30.0)
    assert jw["total_delta"] == pytest.approx(-10.0)


# ---------- pr35 11: resolve_run_slice / sources.aggregate merge question + combo filters ----------

def test_pr35_11_resolve_run_slice_merges_question_and_combination_filters(tmp_path):
    df = c4.pair([
        {"scope_k": "s1", "alpha": "a", "beta": "m", "amount_base": 10, "amount_cur": 50},
        {"scope_k": "s1", "alpha": "a", "beta": "n", "amount_base": 10, "amount_cur": 15},
        {"scope_k": "s2", "alpha": "a", "beta": "m", "amount_base": 10, "amount_cur": 999},
    ])
    ws = Workspace(c4.write_ws(tmp_path / "ws", df, tables=c4.DRILL))
    base, cur = window(*c4.BASE), window(*c4.CUR)
    merged_filters = {"scope_k": "s1", "alpha": "a", "beta": "m"}
    assert ws.total("amount", cur, merged_filters) == pytest.approx(50.0)
    assert ws.total("amount", base, merged_filters) == pytest.approx(10.0)


def test_pr35_11_sources_aggregate_intersects_combined_filters_without_extra_rows():
    df = pd.DataFrame([
        {"date": pd.Timestamp("2026-03-10"), "scope_k": "s1", "alpha": "a", "beta": "m", "amount": 50.0},
        {"date": pd.Timestamp("2026-03-10"), "scope_k": "s1", "alpha": "a", "beta": "n", "amount": 15.0},
        {"date": pd.Timestamp("2026-03-10"), "scope_k": "s2", "alpha": "a", "beta": "m", "amount": 999.0},
    ])
    w = (dt.date(2026, 3, 10), dt.date(2026, 3, 10))
    got = aggregate(df, "sum", "amount", "date", w, [], {"scope_k": "s1", "alpha": "a", "beta": "m"})
    assert float(got) == pytest.approx(50.0)
