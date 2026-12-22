"""Engine contracts for a skipped auxiliary table, a missing joint share, and combination writes.

Synthetic neutral amounts. No column is tied to a scored question.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import quality, run as run_mod, search
from aib.defaults import rules as default_rules
from aib.followup import config as followup_config
from aib.run import run
from aib.workspace import FilterColumnMissing, Workspace, window

BASE = ["2026-09-01", "2026-09-07"]
CUR = ["2026-10-01", "2026-10-07"]


def _aux_ws(root: Path, *, notes_have_region: bool = False, ratio_north_star: bool = False) -> Path:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    events = []
    for region, base, cur in (("focus", 100, 180), ("peer", 80, 90)):
        events.append({"order_date": "2026-09-03", "amount": base, "orders": 2, "region": region, "channel": "ca"})
        events.append({"order_date": "2026-10-03", "amount": cur, "orders": 2, "region": region, "channel": "ca"})
    pd.DataFrame(events).to_csv(root / "events.csv", index=False)
    notes = [
        {"order_date": "2026-09-03", "note_amt": 1, "note_id": "n1"},
        {"order_date": "2026-10-03", "note_amt": 1, "note_id": "n1"},
    ]
    if notes_have_region:
        for row in notes:
            row["region"] = "focus"
    pd.DataFrame(notes).to_csv(root / "notes.csv", index=False)
    yaml.safe_dump({
        "name": "t",
        "language": "en",
        "sources": {
            "events": {"type": "csv", "path": "events.csv", "date_columns": ["order_date"]},
            "notes_rows": {"type": "csv", "path": "notes.csv", "date_columns": ["order_date"]},
        },
    }, (root / "project.yaml").open("w"))
    metrics = {
        "amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"},
        "orders": {"label": "Orders", "measure": "orders_m", "unit": "count"},
        "note_metric": {"label": "Note", "measure": "note_m", "unit": "currency"},
    }
    north = "amount"
    if ratio_north_star:
        metrics["rate"] = {
            "label": "Rate", "kind": "ratio", "numerator": "amount", "denominator": "orders", "unit": "currency",
        }
        north = "rate"
    note_dims = ["region"] if notes_have_region else ["region"]
    yaml.safe_dump({
        "north_star": north,
        "measures": {
            "amount_m": {
                "source": "events", "agg": "sum", "column": "amount", "date": "order_date",
                "dimensions": ["region", "channel"],
            },
            "orders_m": {
                "source": "events", "agg": "sum", "column": "orders", "date": "order_date",
                "dimensions": ["region", "channel"],
            },
            "note_m": {
                "source": "notes_rows", "agg": "sum", "column": "note_amt", "date": "order_date",
                "dimensions": note_dims,
            },
        },
        "metrics": metrics,
        "dimensions": {
            "region": {"label": "region", "column": "region"},
            "channel": {"label": "channel", "column": "channel"},
        },
        "identities": [{
            "id": "parts", "left": "amount", "operator": "multiply",
            "factors": ["amount", "note_metric"],
            "source": {"kind": "formula"}, "status": "confirmed",
        }],
    }, (root / "model.yaml").open("w"))
    rules = default_rules()
    rules["tables"] = [t for t in rules["tables"] if t.get("id") != "stop.cut"] + [{
        "id": "stop.cut", "hit_policy": "FIRST", "inputs": {},
        "rows": [{"when": {}, "then": {"action": "drill", "target": "top1"}}],
    }]
    yaml.safe_dump(rules, (root / "rules.yaml").open("w"))
    yaml.safe_dump(
        {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []},
        (root / "world.yaml").open("w"),
    )
    return root


def _follow(root: Path) -> dict:
    parent = run(
        root,
        {"metric": "amount", "current": list(CUR), "base": list(BASE), "dimensions": ["region"], "id": "parent"},
        out_dir=root / "parent",
    )
    assert parent["blocked"] is False
    assert parent["slots"]
    cfg = followup_config(root / "parent", parent["slots"][0]["id"], ["channel"])
    assert cfg["filters"]["region"] == "focus"
    return run(root, cfg, write=False)


def _combination_records(rec) -> list[dict]:
    found = []
    for cut in rec["cuts"]:
        if cut.get("role") == "combination" and isinstance(cut.get("landing"), dict):
            found.append({
                "landing": cut["landing"],
                "shares": cut.get("shares") or {},
                "filters": cut.get("filters"),
                "host": "cut",
            })
        nested = cut.get("combination")
        if isinstance(nested, dict) and isinstance(nested.get("landing"), dict):
            found.append({
                "landing": nested["landing"],
                "shares": nested.get("shares") or {},
                "filters": nested.get("filters"),
                "host": "nested",
            })
        for extra in cut.get("combinations") or []:
            if isinstance(extra, dict) and isinstance(extra.get("landing"), dict):
                found.append({
                    "landing": extra["landing"],
                    "shares": extra.get("shares") or {},
                    "filters": extra.get("filters"),
                    "host": "parked",
                })
    return found


def _landing_keys(rec) -> set[tuple]:
    keys = set()
    for row in _combination_records(rec):
        landing = row["landing"]
        keys.add((tuple(landing.get("dimensions") or []), tuple(landing.get("values") or [])))
    return keys


def _block_state(ws):
    return {
        "metric": "amount",
        "base": window(*c4.BASE),
        "current": window(*c4.CUR),
        "filters": {},
    }


def _concentrated_ws(tmp_path) -> Path:
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 15, "amount_cur": 200},
        {"group": "g1", "channel": "cb", "amount_base": 50, "amount_cur": 55},
        {"group": "g2", "channel": "ca", "amount_base": 40, "amount_cur": 120},
        {"group": "g2", "channel": "cb", "amount_base": 80, "amount_cur": 45},
        {"group": "g3", "channel": "ca", "amount_base": 30, "amount_cur": 100},
        {"group": "g3", "channel": "cb", "amount_base": 70, "amount_cur": 45},
        {"group": "g4", "channel": "ca", "amount_base": 25, "amount_cur": 65},
        {"group": "g4", "channel": "cb", "amount_base": 40, "amount_cur": 20},
        {"group": "g5", "channel": "ca", "amount_base": 20, "amount_cur": 70},
        {"group": "g5", "channel": "cb", "amount_base": 90, "amount_cur": 40},
    ]
    return c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)


def _candidate(ws):
    state = _block_state(ws)
    _seg, block = search.decompose(ws, "amount", "group", state["base"], state["current"], {})
    question_total = sum(abs(float(x.get("delta") or 0.0)) for x in block.get("segments") or [])
    return run_mod._block_candidate(ws, state, "group", "g1", "channel", "main", {}, block, question_total)


def test_skipped_aux_total_is_not_a_silent_zero(tmp_path):
    """An auxiliary table with no filter column and no join must not read as 0."""
    root = _aux_ws(tmp_path / "ws")
    ws = Workspace(root)
    with pytest.raises(Exception) as caught:
        ws.total("note_metric", window(*CUR), {"region": "focus"})
    assert type(caught.value).__name__ == "AuxiliarySourceSkipped"
    assert caught.value.source == "notes_rows"
    assert "region" in list(caught.value.missing_columns)
    assert "region" in list(caught.value.missing_dimensions)
    with pytest.raises(Exception) as sized:
        ws.group_size("note_m", window(*CUR), filters={"region": "focus"})
    assert type(sized.value).__name__ == "AuxiliarySourceSkipped"


def test_quality_frame_does_not_treat_a_skipped_aux_table_as_empty(tmp_path):
    """Quality must not turn a skipped auxiliary table into an empty frame of zeros."""
    root = _aux_ws(tmp_path / "ws")
    ws = Workspace(root)
    with pytest.raises(Exception) as caught:
        quality._frame(ws, "note_m", window(*CUR), {"region": "focus"})
    assert type(caught.value).__name__ == "AuxiliarySourceSkipped"


def test_followup_records_the_skipped_auxiliary_source(tmp_path):
    """A follow-up that cannot read the auxiliary table records the skip and does not close on 0."""
    root = _aux_ws(tmp_path / "ws")
    child = _follow(root)
    assert child["qualify"]["total_cur"] == pytest.approx(180)
    skipped = child.get("skipped_sources")
    assert isinstance(skipped, list) and skipped
    entry = skipped[0]
    assert set(entry) >= {
        "source", "metric", "identity", "missing_columns", "missing_dimensions", "reason",
    }
    assert entry["source"] == "notes_rows"
    assert entry["reason"] == "missing_filter_column"
    assert "region" in entry["missing_columns"]
    assert "region" in entry["missing_dimensions"]
    assert entry["metric"] in ("note_metric", None)
    assert entry["identity"] in ("parts", None)
    assert any(
        note.get("reason") == "auxiliary_source_missing_filter_column"
        and note.get("skipped_identity") == "parts"
        and note.get("source") == "notes_rows"
        and "region" in (note.get("missing_columns") or [])
        for note in child["notes"]
    )
    for item in child.get("horizontal") or []:
        factors = item.get("factors") or {}
        note = factors.get("note_metric") or {}
        if note:
            assert note.get("base") != 0.0 or note.get("current") != 0.0
    notes = quality.data_notes(
        Workspace(root), ["amount", "note_metric"], window(*BASE), window(*CUR), {"region": "focus"},
    )
    assert isinstance(notes, list)


def test_ratio_north_star_still_skips_the_auxiliary_table(tmp_path):
    """A ratio north star still treats the auxiliary table as skippable, not as a crash."""
    root = _aux_ws(tmp_path / "ws", ratio_north_star=True)
    child = _follow(root)
    assert child["qualify"]["total_cur"] == pytest.approx(180)
    skipped = child.get("skipped_sources") or []
    assert any(row.get("source") == "notes_rows" and row.get("reason") == "missing_filter_column" for row in skipped)


def test_target_metric_own_source_is_not_skipped_to_zero(tmp_path):
    """Analyzing a metric whose own table lacks the filter column must not return 0."""
    root = _aux_ws(tmp_path / "ws")
    ws = Workspace(root)
    ws.run_metric = "note_metric"
    with pytest.raises(FilterColumnMissing):
        ws.total("note_metric", window(*CUR), {"region": "focus"})
    with pytest.raises(FilterColumnMissing):
        run(
            root,
            {
                "metric": "note_metric",
                "current": list(CUR),
                "base": list(BASE),
                "filters": {"region": "focus"},
                "dimensions": ["region"],
            },
            write=False,
        )


def test_aux_table_with_the_filter_column_closes_and_skips_nothing(tmp_path):
    """An auxiliary table that has the filter column still closes, and nothing is skipped."""
    root = _aux_ws(tmp_path / "ws", notes_have_region=True)
    child = _follow(root)
    assert child.get("skipped_sources") == []
    ws = Workspace(root)
    assert ws.total("note_metric", window(*CUR), {"region": "focus"}) == pytest.approx(1.0)
    assert any(item.get("identity") == "parts" and item.get("closed") is True for item in child.get("horizontal") or [])


def test_joint_failure_leaves_cross_unset(tmp_path, monkeypatch):
    """When the joint cut cannot be computed, the cross share stays unset."""
    root = _concentrated_ws(tmp_path)
    ws = Workspace(root)
    real = ws.segments

    def boom(metric, dim, base, cur, filters=None):
        if isinstance(dim, (list, tuple)):
            raise ValueError("joint unavailable")
        return real(metric, dim, base, cur, filters)

    monkeypatch.setattr(ws, "segments", boom)
    cand = _candidate(ws)
    assert cand is not None
    assert cand["record"]["shares"]["cross"] is None


def test_missing_joint_cell_leaves_cross_unset(tmp_path, monkeypatch):
    """When the joint cell is absent, the cross share stays unset."""
    root = _concentrated_ws(tmp_path)
    ws = Workspace(root)
    real = search.op_for

    def op_for(workspace, metric):
        op = real(workspace, metric)
        decompose = op.decompose

        def wrapped(seg, *args, **kwargs):
            result = decompose(seg, *args, **kwargs)
            segments = result.get("segments") or []
            if any(" / " in str(row.get("key")) for row in segments):
                result = dict(result)
                result["segments"] = []
            return result

        class _Op:
            pass

        wrapped_op = _Op()
        wrapped_op.decompose = wrapped
        return wrapped_op

    monkeypatch.setattr(run_mod.search, "op_for", op_for)
    cand = _candidate(ws)
    assert cand is not None
    assert cand["record"]["shares"]["cross"] is None


def test_normal_joint_records_a_numeric_cross(tmp_path):
    """A joint cell that can be computed still records a numeric cross share."""
    root = _concentrated_ws(tmp_path)
    cand = _candidate(Workspace(root))
    assert cand is not None
    assert isinstance(cand["record"]["shares"]["cross"], (int, float))


def test_combination_records_keep_the_block_filters(tmp_path):
    """Every stored combination keeps the filters of the block it was cut inside."""
    cells = [
        {"group": "g1", "channel": "ca", "amount_base": 15, "amount_cur": 200},
        {"group": "g1", "channel": "cb", "amount_base": 50, "amount_cur": 55},
        {"group": "g2", "channel": "ca", "amount_base": 40, "amount_cur": 42},
        {"group": "g2", "channel": "cb", "amount_base": 80, "amount_cur": 78},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=2, dimensions=["group", "channel"])
    nested = [row for row in _combination_records(rec) if row["host"] == "nested"]
    assert nested
    for row in nested:
        assert isinstance(row["filters"], dict) and row["filters"]
        dims = row["landing"]["dimensions"]
        vals = row["landing"]["values"]
        assert row["filters"].get(dims[0]) == vals[0]
        assert row["filters"] == {"group": "g1"}


def test_synonym_columns_are_not_both_written(tmp_path):
    """Two columns that hit the same rows are written once."""
    cells = []
    for noise in ("n1", "n2", "n3"):
        cells.extend([
            {"noise": noise, "region": "r1", "alias": "a1", "channel": "ca", "amount_base": 5, "amount_cur": 60},
            {"noise": noise, "region": "r1", "alias": "a1", "channel": "cb", "amount_base": 20, "amount_cur": 22},
            {"noise": noise, "region": "r2", "alias": "a2", "channel": "ca", "amount_base": 20, "amount_cur": 22},
            {"noise": noise, "region": "r2", "alias": "a2", "channel": "cb", "amount_base": 20, "amount_cur": 21},
        ])
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["noise", "region", "alias", "channel"])
    keys = _landing_keys(rec)
    region = (("region", "channel"), ("r1", "ca"))
    alias = (("alias", "channel"), ("a1", "ca"))
    assert region in keys or alias in keys
    assert not (region in keys and alias in keys)


def test_proper_subset_keeps_the_finer_combination(tmp_path):
    """A coarser combination whose rows contain a finer one is not written beside it."""
    cells = []
    for noise in ("n1", "n2", "n3"):
        cells.extend([
            {"noise": noise, "region": "r1", "city": "c1", "channel": "ca", "amount_base": 8, "amount_cur": 80},
            {"noise": noise, "region": "r1", "city": "c1", "channel": "cb", "amount_base": 6, "amount_cur": 8},
            {"noise": noise, "region": "r1", "city": "c2", "channel": "ca", "amount_base": 4, "amount_cur": 6},
            {"noise": noise, "region": "r1", "city": "c2", "channel": "cb", "amount_base": 10, "amount_cur": 12},
            {"noise": noise, "region": "r2", "city": "c3", "channel": "ca", "amount_base": 20, "amount_cur": 22},
            {"noise": noise, "region": "r2", "city": "c3", "channel": "cb", "amount_base": 20, "amount_cur": 21},
        ])
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["noise", "region", "city", "channel"])
    keys = _landing_keys(rec)
    fine = (("city", "channel"), ("c1", "ca"))
    coarse = (("region", "channel"), ("r1", "ca"))
    assert fine in keys
    assert coarse not in keys


def test_combinations_under_different_filters_are_both_kept(tmp_path):
    """The same dimension pair under two block filters stays two combinations."""
    cells = [
        {"group": "gm", "channel": "ca", "amount_base": 10, "amount_cur": 200},
        {"group": "gm", "channel": "cb", "amount_base": 30, "amount_cur": 40},
        {"group": "gs", "channel": "ca", "amount_base": 8, "amount_cur": 90},
        {"group": "gs", "channel": "cb", "amount_base": 20, "amount_cur": 24},
        {"group": "go", "channel": "ca", "amount_base": 80, "amount_cur": 10},
        {"group": "go", "channel": "cb", "amount_base": 20, "amount_cur": 18},
    ]
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["group", "channel"])
    records = [row for row in _combination_records(rec) if row["landing"].get("dimensions") == ["group", "channel"]]
    filters = {tuple(sorted((row["filters"] or {}).items())) for row in records}
    assert len(records) >= 2
    assert len(filters) >= 2


def test_low_overlap_dimension_combinations_are_not_deduped(tmp_path):
    """Two dimension pairs whose rows barely overlap are both kept."""
    base_cells = [
        {"group": "g1", "region": "r1", "channel": "ca", "amount_base": 10, "amount_cur": 140},
        {"group": "g1", "region": "r3", "channel": "ca", "amount_base": 10, "amount_cur": 130},
        {"group": "g1", "region": "r1", "channel": "cb", "amount_base": 40, "amount_cur": 42},
        {"group": "g1", "region": "r3", "channel": "cb", "amount_base": 40, "amount_cur": 41},
        {"group": "g2", "region": "r2", "channel": "cb", "amount_base": 8, "amount_cur": 150},
        {"group": "g3", "region": "r2", "channel": "cb", "amount_base": 8, "amount_cur": 140},
        {"group": "g2", "region": "r2", "channel": "ca", "amount_base": 30, "amount_cur": 31},
        {"group": "g3", "region": "r2", "channel": "ca", "amount_base": 30, "amount_cur": 31},
        {"group": "g2", "region": "r1", "channel": "ca", "amount_base": 25, "amount_cur": 26},
        {"group": "g2", "region": "r1", "channel": "cb", "amount_base": 25, "amount_cur": 26},
        {"group": "g3", "region": "r3", "channel": "ca", "amount_base": 25, "amount_cur": 26},
        {"group": "g3", "region": "r3", "channel": "cb", "amount_base": 25, "amount_cur": 26},
        {"group": "g4", "region": "r1", "channel": "ca", "amount_base": 25, "amount_cur": 26},
        {"group": "g4", "region": "r3", "channel": "cb", "amount_base": 25, "amount_cur": 26},
    ]
    cells = []
    for noise in ("n1", "n2"):
        for cell in base_cells:
            cells.append({
                **cell,
                "noise": noise,
                "amount_base": cell["amount_base"] / 2,
                "amount_cur": cell["amount_cur"] / 2,
            })
    root = c4.write_ws(tmp_path / "ws", c4.pair(cells), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1, dimensions=["noise", "group", "region", "channel"])
    keys = _landing_keys(rec)
    assert (("group", "channel"), ("g1", "ca")) in keys
    assert (("region", "channel"), ("r2", "cb")) in keys
