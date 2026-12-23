"""General properties for the cross-dimension contribution waterfall (P2 outward result).

Assert structure and accounting rules only. Do not encode a particular member, share,
or narrative as the "right story" for any demo or exam case.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import explanation_cells, waterfall
from aib.run import run
from aib.workspace import Workspace

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws


class _Ws:
    def __init__(self, overrides=None):
        self.params = {k: {"value": v} for k, v in (overrides or {}).items()}


def _net_and_shares(wf: dict) -> tuple[float, float]:
    net = float(wf.get("net_change") or 0.0)
    share_sum = math.fsum(float(st.get("share_of_net") or 0.0) for st in wf["steps"])
    return net, share_sum


def test_cross_dimension_steps_include_residual_and_shares_sum_to_one():
    """Exclusive allocation of already-selected members + residual; shares of net sum to 1.0."""
    # Two selected members on different dims; intersection overlaps so exclusive must not double-count.
    members = [
        {"dimension": "region", "key": "alpha", "standalone": 90.0},
        {"dimension": "channel", "key": "x", "standalone": 90.0},
    ]
    # Synthetic exclusive values as a pure function would compute after overlap removal.
    steps = waterfall.allocate_exclusive_steps(
        members,
        exclusive_values={"region:alpha": 90.0, "channel:x": 0.0},
        net_change=90.0,
    )
    assert any(st.get("residual") for st in steps)
    residual = next(st for st in steps if st.get("residual"))
    assert residual.get("residual") is True
    share_sum = math.fsum(st["share_of_net"] for st in steps)
    assert share_sum == pytest.approx(1.0)
    assert math.fsum(st["value"] for st in steps) == pytest.approx(90.0)
    # Overlap counted once: the second member's exclusive value is not its standalone 90.
    non_res = [st for st in steps if not st.get("residual")]
    assert math.fsum(st["value"] for st in non_res) == pytest.approx(90.0)
    assert any(st["value"] == pytest.approx(0.0) for st in non_res) or len(non_res) == 1


def test_allocate_always_emits_residual_even_when_zero():
    steps = waterfall.allocate_exclusive_steps(
        [{"dimension": "g", "key": "only", "standalone": 10.0}],
        exclusive_values={"g:only": 10.0},
        net_change=10.0,
    )
    res = [st for st in steps if st.get("residual")]
    assert len(res) == 1
    assert res[0]["value"] == pytest.approx(0.0)
    assert res[0]["share_of_net"] == pytest.approx(0.0)
