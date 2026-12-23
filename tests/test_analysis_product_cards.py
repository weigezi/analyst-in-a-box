"""Abstract acceptance checks for the four analysis-product cards.

Fixtures use invented labels only. No exam-question field names, dimension values,
or narrative expected answers.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import explanation_cells, metric_def, waterfall
from aib.evolve import apply as evolve_apply
from aib.run import run
from aib.workspace import Workspace

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws



def test_counterexample_not_always_quantity_denominator():
    """Rule is 'ask on first use', not 'always switch the denominator to quantity'."""
    qs = metric_def.definition_questions(
        SimpleNamespace(lang="en", metrics={
            "per_id": {"label": "Per unit", "kind": "ratio", "numerator": "amount", "denominator": "id_count",
                       "status": "proposed"},
            "id_count": {"label": "Ids", "unit": "count", "status": "confirmed"},
            "qty": {"label": "Qty", "unit": "count", "role": "quantity", "status": "confirmed"},
        }),
        "per_id",
    )
    dens = [o["value"] for o in qs[0]["options"]]
    assert dens[0] == "id_count"  # pack suggestion stays visible
    assert "qty" in dens


# ---------- Card 2: what counts as a main problem ----------


class _Ws:
    """Minimal workspace stand-in that only supplies params via defaults.param."""

    def __init__(self, overrides=None):
        self.params = {
            k: {"value": v} for k, v in (overrides or {}).items()
        }










def test_counterexample_unrestricted_dims_still_cut_inside_scope(tmp_path):
    """Rule is 'decompose inside the range', not 'stop looking at other dimensions'."""
    from aib.ops import additive
    from aib.workspace import Workspace, window
    df = pair([
        {"region": "alpha", "channel": "x", "city": "c1", "amount_base": 80, "amount_cur": 10},
        {"region": "alpha", "channel": "y", "city": "c1", "amount_base": 10, "amount_cur": 80},
        {"region": "alpha", "channel": "x", "city": "c2", "amount_base": 10, "amount_cur": 10},
    ])
    root = write_ws(tmp_path / "scope2", df, explored=False)
    ws = Workspace(root)
    base, cur = window(*BASE), window(*CUR)
    r_ch = additive.decompose(ws.segments("amount", "channel", base, cur, filters={"region": "alpha"}))
    r_ct = additive.decompose(ws.segments("amount", "city", base, cur, filters={"region": "alpha"}))
    assert r_ch["closed"] is True and {s["key"] for s in r_ch["segments"]} == {"x", "y"}
    assert r_ct["closed"] is True and {s["key"] for s in r_ct["segments"]} == {"c1", "c2"}

def test_waterfall_parts_include_residual_and_sum_to_100pct():
    result = {
        "operator": "additive",
        "total_base": 100.0, "total_cur": 160.0, "total_delta": 60.0,
        "segments": [
            {"key": "a", "base": 40, "cur": 70, "delta": 30},
            {"key": "b", "base": 30, "cur": 45, "delta": 15},
            {"key": "c", "base": 20, "cur": 30, "delta": 10},
            {"key": "d", "base": 5, "cur": 8, "delta": 3},
            {"key": "e", "base": 5, "cur": 7, "delta": 2},
        ],
    }
    wf = waterfall.contribution_steps(result, dimension="grp", keep=2)
    residual_steps = [st for st in wf["steps"] if st.get("residual")]
    assert len(residual_steps) == 1
    assert residual_steps[0]["others"] == 3
    assert residual_steps[0]["value"] == pytest.approx(15.0)
    assert wf["shares_sum_to_one"]
    assert wf["parts_closed"]
    assert not wf["residual_folded_into_top"]
    assert not wf["residual_dropped"]

def test_waterfall_never_folds_residual_into_top():
    result = {
        "operator": "additive",
        "total_base": 50.0, "total_cur": 100.0, "total_delta": 50.0,
        "segments": [
            {"key": "top", "base": 20, "cur": 55, "delta": 35},
            {"key": "mid", "base": 15, "cur": 25, "delta": 10},
            {"key": "tail", "base": 15, "cur": 20, "delta": 5},
        ],
    }
    wf = waterfall.contribution_steps(result, dimension="g", keep=1)
    top = wf["steps"][0]
    residual = wf["steps"][-1]
    assert top["value"] == 35
    assert residual["residual"] is True
    assert residual["value"] == pytest.approx(15)
    assert top["value"] != result["total_delta"]  # did not absorb residual
