"""L3: missing additive_over must not fail workspace_valid or block; non-additive
group mismatch without empty dims must not block the whole run.

Sibling of hardening / chef ratio controls. Do not edit locked hardening fixtures.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib.defaults import rules as default_rules
from aib.run import run
from aib.workspace import Workspace

CUR = ["2026-10-01", "2026-10-14"]
BASE = ["2026-09-01", "2026-09-14"]


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _frame_unique_orders():
    """Each order_id appears in exactly one region — count_distinct adds across region."""
    rows = []
    n = 0
    for day in range(1, 15):
        for region in ("east", "west"):
            n += 1
            rows.append({
                "day": f"2026-09-{day:02d}", "region": region,
                "order_id": f"b{n}", "revenue": 10.0 + (n % 5),
            })
            n += 1
            rows.append({
                "day": f"2026-10-{day:02d}", "region": region,
                "order_id": f"c{n}", "revenue": 12.0 + (n % 5),
            })
    return pd.DataFrame(rows)


def _ws(tmp_path, name, *, agg, column, key="order_id", extra_rows=None):
    root = tmp_path / name
    root.mkdir(parents=True)
    (root / "data").mkdir()
    df = _frame_unique_orders() if extra_rows is None else extra_rows
    df.to_csv(root / "data" / "orders.csv", index=False)
    # No additive_over on purpose.
    measure = {
        "source": "orders", "agg": agg, "column": column, "date": "day",
        "dimensions": ["region"],
    }
    model = {
        "north_star": "probe",
        "measures": {"probe_m": measure},
        "metrics": {
            "probe": {
                "label": "Probe", "measure": "probe_m", "unit": "count",
                "source": {"kind": "formula"}, "status": "confirmed",
            },
        },
        "dimensions": {"region": {"label": "Region", "column": "region"}},
        "priorities": {}, "comparisons": [], "identities": [],
    }
    _dump(root / "project.yaml", {
        "name": name, "language": "en",
        "sources": {"orders": {
            "type": "csv", "path": "data/orders.csv", "date_columns": ["day"], "key": key,
        }},
    })
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    return root


def _check(s, name):
    return next(c for c in s["checks"] if c["check"] == name)


def test_missing_additive_over_groups_add_up_does_not_block(tmp_path):
    """count_distinct on a unique key, no additive_over: groups still add; must not block."""
    root = _ws(tmp_path, "cd_unique", agg="count_distinct", column="order_id")
    s = run(Workspace(root), {
        "metric": "probe", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    wv = _check(s, "workspace_valid")
    assert wv["pass"] is True, wv.get("detail")
    assert "additive_over" not in (wv.get("detail") or "")
    assert s.get("blocked") is not True
    assert _check(s, "segments_add_up_to_total")["pass"] is True


@pytest.mark.parametrize("agg", ["mean", "min", "max"])
def test_missing_additive_over_non_summable_agg_does_not_block(tmp_path, agg):
    """mean/min/max without additive_over: workspace_valid must not fail for that; run not blocked."""
    root = _ws(tmp_path, f"agg_{agg}", agg=agg, column="revenue")
    s = run(Workspace(root), {
        "metric": "probe", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    wv = _check(s, "workspace_valid")
    assert wv["pass"] is True, wv.get("detail")
    assert "additive_over" not in (wv.get("detail") or "")
    assert s.get("blocked") is not True


def test_distinct_repeated_across_groups_mismatch_recorded_not_blocked(tmp_path):
    """Same id in two groups: mismatch may be recorded; whole run must not be blocked."""
    rows = []
    for day in range(1, 15):
        # order oX has a line in east and a line in west (same order_id, two regions).
        rows.append({
            "day": f"2026-09-{day:02d}", "region": "east",
            "order_id": f"o{day}", "line_no": 1, "revenue": 10.0,
        })
        rows.append({
            "day": f"2026-09-{day:02d}", "region": "west",
            "order_id": f"o{day}", "line_no": 2, "revenue": 0.0,
        })
        rows.append({
            "day": f"2026-10-{day:02d}", "region": "east",
            "order_id": f"p{day}", "line_no": 1, "revenue": 12.0,
        })
        rows.append({
            "day": f"2026-10-{day:02d}", "region": "west",
            "order_id": f"p{day}", "line_no": 2, "revenue": 0.0,
        })
    root = _ws(
        tmp_path, "cd_split", agg="count_distinct", column="order_id",
        key=["order_id", "line_no"], extra_rows=pd.DataFrame(rows),
    )
    s = run(Workspace(root), {
        "metric": "probe", "current": CUR, "base": BASE, "dimensions": ["region"],
    }, write=False)
    assert s.get("blocked") is not True
    # Mismatch may still be recorded (failed check and/or note); do not require blocked.
    seg = _check(s, "segments_add_up_to_total")
    notes = s.get("notes") or []
    recorded = (not seg["pass"]) or any(
        isinstance(n, dict) and (
            n.get("segment_hint") or n.get("reconcile_hint")
            or "add" in str(n).lower() or "group" in str(n).lower()
        )
        for n in notes
    )
    assert recorded, {"seg": seg, "notes": notes}
