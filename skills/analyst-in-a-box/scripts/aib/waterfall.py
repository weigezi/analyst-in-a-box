"""Contribution waterfall as a general method (analysis product card 4).

After choosing a dimension, split the total change across that dimension's main enum
values, including residual, so the parts add back to 100%. Residual is always a
separate step — never folded into the top item and never dropped when there are
remaining groups. Multiple dimensions may each get a waterfall for comparison.

Abstract counterexamples the method must refuse:
- listing only the largest enum and claiming it explains all of the change
- contribution shares that do not sum to 100% with no residual named
- merging residual into the largest item
"""

from __future__ import annotations

import math
from typing import Any

from .ops.common import is_closed, safe_div


def _value_field(result: dict) -> str:
    op = result.get("operator")
    if op == "additive":
        return "delta"
    if op == "divisive":
        return "total"
    return "delta" if "delta" in (result.get("segments") or [{}])[0] else "total"


def contribution_steps(result: dict, *, dimension: str, keep: int = 4,
                       filters: dict | None = None) -> dict[str, Any]:
    """Build waterfall steps for one dimension: main enums + separate residual."""
    vf = _value_field(result)
    segs = list(result.get("segments") or [])
    segs = sorted(segs, key=lambda x: abs(x.get(vf) or 0.0), reverse=True)
    top, rest = segs[:keep], segs[keep:]
    steps = []
    for x in top:
        val = float(x.get(vf) or 0.0)
        steps.append({
            "label_key": x.get("key"),
            "dimension": dimension,
            "value": val,
            "residual": False,
        })
    # Residual is always a separate step. Never fold into top; never drop remaining groups.
    # When every enum is already listed, residual value is 0 but the step remains so callers
    # can assert the parts close and the residual was not omitted.
    residual_value = math.fsum(float(x.get(vf) or 0.0) for x in rest)
    steps.append({
        "label_key": None,
        "dimension": dimension,
        "value": residual_value,
        "others": len(rest),
        "residual": True,
        "keys": [x.get("key") for x in rest],
    })
    base = result["total_base"] if result.get("operator") == "additive" else result.get("rate_base")
    cur = result["total_cur"] if result.get("operator") == "additive" else result.get("rate_cur")
    values = [s["value"] for s in steps]
    # Shares of absolute movement, including residual, sum to 100% when there is movement.
    abs_sum = math.fsum(abs(v) for v in values)
    for s in steps:
        s["share_of_movement"] = safe_div(abs(s["value"]), abs_sum) if abs_sum else 0.0
    share_sum = math.fsum(s["share_of_movement"] for s in steps)
    if result.get("operator") == "additive":
        closed = is_closed((cur or 0.0) - (base or 0.0), values)
    else:
        # Divisive segment totals already partition the rate change; residual completes them.
        closed = is_closed(math.fsum(float(x.get(vf) or 0.0) for x in segs), values)
    return {
        "dimension": dimension,
        "filters": dict(filters or {}),
        "base": base,
        "current": cur,
        "steps": steps,
        "value_field": vf,
        "parts_closed": closed,
        "shares_sum_to_one": abs(share_sum - 1.0) <= 1e-9 if abs_sum else True,
        "residual_folded_into_top": False,
        "residual_dropped": False,
    }


def waterfalls_for_dimensions(ws, metric: str, base, cur, filters: dict,
                              dimensions: list[str], *, keep: int = 4) -> list[dict]:
    """One waterfall per dimension, for comparing where the change concentrates."""
    from . import search

    out = []
    for dim in dimensions:
        try:
            _seg, res = search.decompose(ws, metric, dim, base, cur, filters)
        except ValueError:
            continue
        if res.get("operator") not in ("additive", "divisive"):
            continue
        wf = contribution_steps(res, dimension=dim, keep=keep, filters=filters)
        wf["unit"] = (ws.metrics.get(metric) or {}).get("unit")
        out.append(wf)
    return out


def refuse_bad_claims(steps: list[dict], *, claimed_explains_all: bool) -> list[str]:
    """Abstract checks against the counterexamples in the card."""
    errors = []
    residual = [s for s in steps if s.get("residual") or s.get("others")]
    main = [s for s in steps if not (s.get("residual") or s.get("others"))]
    abs_sum = math.fsum(abs(s.get("value") or 0.0) for s in steps)
    if claimed_explains_all and main and residual and abs(residual[0].get("value") or 0.0) > 0:
        errors.append("largest_enums_claimed_to_explain_all_while_residual_nonzero")
    share_sum = math.fsum(s.get("share_of_movement") or 0.0 for s in steps)
    if abs_sum and abs(share_sum - 1.0) > 1e-6 and not residual:
        errors.append("shares_not_100pct_and_no_residual_named")
    if any(s.get("residual_folded_into_top") for s in steps):
        errors.append("residual_merged_into_largest")
    return errors
