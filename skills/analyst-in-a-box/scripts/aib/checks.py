"""Standalone closure and add-up checks. Evidence only: got / want / gap / closed.

Never sets blocked, never raises on mismatch. Wired as `aib check <name>`.
"""

from __future__ import annotations

import math
from typing import Any

from .ops.common import REL_TOL, is_closed

_EVIDENCE_KEYS = ("got", "want", "gap", "closed")


def _evidence(got: float, want: float) -> dict[str, Any]:
    gap = float(got) - float(want)
    scale = max(1.0, abs(float(want)), abs(float(got)))
    return {
        "got": float(got),
        "want": float(want),
        "gap": gap,
        "closed": abs(gap) <= REL_TOL * scale,
    }


def reconcile(*, got: float, want: float) -> dict[str, Any]:
    """Compare one computed total to an expected total."""
    return _evidence(got, want)


def every_decomposition_closes(results: list[dict]) -> dict[str, Any]:
    """results: [{label, closed, closure_gap}, ...]. closed iff every row closed.

    gap is the first non-zero closure_gap (or 0 when all close).
    """
    bad = [r for r in (results or []) if not r.get("closed")]
    if not bad:
        return {"got": 0.0, "want": 0.0, "gap": 0.0, "closed": True,
                "labels": [r.get("label") for r in (results or [])]}
    gap = float(bad[0].get("closure_gap") or 0.0)
    return {
        "got": gap,
        "want": 0.0,
        "gap": gap,
        "closed": False,
        "labels": [r.get("label") for r in bad],
    }


def contribution_shares_sum_to_100pct(*, shares: list[float | None]) -> dict[str, Any]:
    """Shares of one cut must sum to 1.0 when every share is defined."""
    vals = list(shares or [])
    if not vals or any(x is None for x in vals):
        # Undefined shares: report got as None-sum situation via closed False only when present & off.
        defined = [float(x) for x in vals if x is not None]
        if len(defined) != len(vals) or not vals:
            return {"got": float("nan"), "want": 1.0, "gap": float("nan"), "closed": False}
        got = math.fsum(defined)
        return _evidence(got, 1.0)
    got = math.fsum(float(x) for x in vals)
    return _evidence(got, 1.0)


def segments_add_up_to_total(
    *,
    groups: list[dict],
    expected_total_base: float,
    expected_total_current: float,
) -> dict[str, Any]:
    """groups: [{group_value, base, current}, ...]. Compare group sums to expected totals."""
    sum_base = math.fsum(float(g.get("base") or 0.0) for g in (groups or []))
    sum_cur = math.fsum(float(g.get("current") or 0.0) for g in (groups or []))
    base = _evidence(sum_base, expected_total_base)
    cur = _evidence(sum_cur, expected_total_current)
    closed = base["closed"] and cur["closed"]
    return {
        "got": sum_cur,
        "want": float(expected_total_current),
        "gap": cur["gap"],
        "closed": closed,
        "sum_base": sum_base,
        "expected_total_base": float(expected_total_base),
        "gap_base": base["gap"],
        "closed_base": base["closed"],
        "sum_current": sum_cur,
        "expected_total_current": float(expected_total_current),
        "gap_current": cur["gap"],
        "closed_current": cur["closed"],
    }


def main_chart_adds_up(*, net_change: float, steps: list[dict]) -> dict[str, Any]:
    """steps: [{value}, ...]. Parts must add to net_change; non-finite values open the check."""
    vals = []
    for s in steps or []:
        v = s.get("value")
        if v is None or not math.isfinite(float(v)):
            return {"got": float("nan"), "want": float(net_change), "gap": float("nan"), "closed": False}
        vals.append(float(v))
    got = math.fsum(vals)
    return _evidence(got, float(net_change))


# Alias matching the former private name in run.py
_main_chart_adds_up = main_chart_adds_up
_reconcile = reconcile
