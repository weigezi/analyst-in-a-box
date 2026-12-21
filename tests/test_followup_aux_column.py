"""A follow-up run must not die when an auxiliary table lacks the filter column.

The main table has the column. A related table may lack it. If a join view of
that table has the column, the run reads the join. If nothing related has it,
that table is left out. The existing error stays when the main table and the
join views all lack the column.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib.defaults import rules as default_rules
from aib.followup import config as followup_config
from aib.run import run
from aib.workspace import AuxiliarySourceSkipped, FilterColumnMissing, Workspace, window

BASE = ["2026-09-01", "2026-09-07"]
CUR = ["2026-10-01", "2026-10-07"]


def _write(root: Path, *, join: bool, main_has_region: bool = True) -> Path:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    events = []
    for region, base, cur in (("focus", 100, 180), ("peer", 80, 90)):
        row = {"order_date": "2026-09-03", "amount": base, "channel": "ca"}
        cur_row = {"order_date": "2026-10-03", "amount": cur, "channel": "ca"}
        if main_has_region:
            row["region"] = region
            cur_row["region"] = region
        events.extend((row, cur_row))
    pd.DataFrame(events).to_csv(root / "events.csv", index=False)
    pd.DataFrame([
        {"order_date": "2026-09-03", "note_amt": 1, "note_id": "n1"},
        {"order_date": "2026-10-03", "note_amt": 1, "note_id": "n1"},
    ]).to_csv(root / "notes.csv", index=False)
    sources = {
        "events": {"type": "csv", "path": "events.csv", "date_columns": ["order_date"]},
        "notes_rows": {"type": "csv", "path": "notes.csv", "date_columns": ["order_date"]},
    }
    if join:
        pd.DataFrame([{"note_id": "n1", "region": "focus"}]).to_csv(root / "tags.csv", index=False)
        sources["tags"] = {"type": "csv", "path": "tags.csv", "key": "note_id"}
        sources["notes_joined"] = {
            "type": "join",
            "base": "notes_rows",
            "joins": [{"source": "tags", "on": {"note_id": "note_id"}, "columns": ["region"]}],
        }
    yaml.safe_dump({"name": "t", "language": "en", "sources": sources}, (root / "project.yaml").open("w"))
    dims = ["region", "channel"] if main_has_region else ["channel"]
    yaml.safe_dump({
        "north_star": "amount",
        "measures": {
            "amount_m": {
                "source": "events", "agg": "sum", "column": "amount", "date": "order_date",
                "dimensions": dims,
            },
            "note_m": {
                "source": "notes_rows", "agg": "sum", "column": "note_amt", "date": "order_date",
                "dimensions": ["region"],
            },
        },
        "metrics": {
            "amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"},
            "note_metric": {"label": "Note", "measure": "note_m", "unit": "currency"},
        },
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


def test_followup_uses_the_join_when_the_aux_table_lacks_the_filter_column(tmp_path):
    """Auxiliary rows have no region column; the join view does. The follow-up runs."""
    root = _write(tmp_path / "ws", join=True)
    child = _follow(root)
    assert child["qualify"]["total_cur"] == pytest.approx(180)
    ws = Workspace(root)
    assert ws.total("note_metric", window(*CUR), {"region": "focus"}) == pytest.approx(1.0)


def test_followup_skips_an_aux_table_when_no_view_has_the_filter_column(tmp_path):
    """No join carries region onto the auxiliary table. The follow-up still finishes.

    The auxiliary table is skipped under that filter. It is not read as zero.
    The main total still uses the table that has the column.
    """
    root = _write(tmp_path / "ws", join=False)
    child = _follow(root)
    assert child["qualify"]["total_cur"] == pytest.approx(180)
    skipped = child.get("skipped_sources") or []
    assert any(row.get("source") == "notes_rows" and row.get("reason") == "missing_filter_column" for row in skipped)
    ws = Workspace(root)
    with pytest.raises(AuxiliarySourceSkipped):
        ws.total("note_metric", window(*CUR), {"region": "focus"})


def test_missing_column_on_the_main_table_and_joins_still_raises(tmp_path):
    """The old error remains when neither the main table nor a join view has the column."""
    root = _write(tmp_path / "ws", join=False, main_has_region=False)
    ws = Workspace(root)
    with pytest.raises(FilterColumnMissing):
        ws.total("amount", window(*CUR), {"region": "focus"})
