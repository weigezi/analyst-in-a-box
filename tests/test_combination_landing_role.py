"""Cross-dimension additive decomposition preserves exact cell totals regardless of dimension order.

Replaces the retired aib.run landing/role placement tests with neutral checks on
Workspace.segments and ops.additive.decompose. Synthetic neutral amounts only.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib.explanation_cells import cell_numbers
from aib.ops.additive import decompose
from aib.workspace import Workspace, window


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


@pytest.mark.parametrize("dims,target_key", [
    (["alpha", "late"], "a / m"),
    (["late", "alpha"], "m / a"),
])
def test_cross_dimension_decomposition_is_order_invariant(tmp_path, dims, target_key):
    root = c4.write_ws(tmp_path / "ws", _frame(), tables=c4.DRILL)
    ws = Workspace(root)
    base, cur = window(*c4.BASE), window(*c4.CUR)

    joint = decompose(ws.segments("amount", dims, base, cur))
    assert joint["closed"] is True
    assert joint["total_delta"] == pytest.approx(330.0)
    seg = next(s for s in joint["segments"] if s["key"] == target_key)
    assert seg["delta"] == pytest.approx(150.0)
    assert cell_numbers(seg, joint)["contribution"] == pytest.approx(150.0 / 330.0)
