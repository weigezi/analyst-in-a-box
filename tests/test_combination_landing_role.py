"""At the default depth the drill already cuts the next dimension inside the block.

The combination landing still has to be its own cut. The layer cut that is already
there keeps its role and does not receive the landing or the shares.

Synthetic neutral amounts.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402


def _frame():
    cells = [
        {"alpha": "a", "late": "m", "amount_base": 20, "amount_cur": 170},
        {"alpha": "a", "late": "n", "amount_base": 60, "amount_cur": 70},
        {"alpha": "c", "late": "p", "amount_base": 15, "amount_cur": 155},
        {"alpha": "c", "late": "q", "amount_base": 25, "amount_cur": 35},
        {"alpha": "rest", "late": "m", "amount_base": 20, "amount_cur": 28},
        {"alpha": "noise", "late": "x", "amount_base": 200, "amount_cur": 212},
    ]
    return c4.pair(cells)


@pytest.mark.parametrize("routed", [True, False])
def test_default_depth_combination_stays_off_the_existing_layer(tmp_path, routed):
    families = order = None
    if routed:
        families = {
            "piece": {"columns": ["alpha"], "use": "drill"},
            "latefam": {"columns": ["late"], "use": "drill"},
        }
        order = {"status": "confirmed", "order": ["piece", "latefam"]}
    root = c4.write_ws(tmp_path / "ws", _frame(), families=families, family_order=order, tables=c4.DRILL)
    rec = c4.run_at(root)
    assert rec["config_used"]["max_depth"] == 3
    if routed:
        assert [(s["id"], s["leaf"]) for s in rec["slots"]] == [("alpha=a", False), ("alpha=a/late=m", True)]
        pair = ("alpha", "a", "late", "m")
    else:
        assert [(s["id"], s["leaf"]) for s in rec["slots"]] == [("late=m", False), ("late=m/alpha=a", True)]
        pair = ("late", "m", "alpha", "a")
    dim_a, key, other, other_key = pair
    layers = [c for c in rec["cuts"] if c.get("role") == "layer"]
    held = next(c for c in layers if c.get("dimension") == other and c.get("filters") == {dim_a: key})
    assert held["role"] == "layer"
    assert "landing" not in held and "shares" not in held
    combos = [c for c in rec["cuts"] if c.get("role") == "combination"]
    assert [(c["landing"]["from"], tuple(c["landing"]["dimensions"]), tuple(c["landing"]["values"]))
            for c in combos] == [("main", (dim_a, other), (key, other_key))]
    assert combos[0].get("shares")
    assert all("landing" not in c and "shares" not in c
               for c in rec["cuts"] if c.get("role") != "combination")
