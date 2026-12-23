"""Pure arithmetic for explanation cells: numbers only, no finding/general-change judgment.

Kept: cell_numbers, distribution_and_residual (and their share helpers).
Finding gates and cut judgments were removed in card 2.
"""

from __future__ import annotations

import math
import numbers
from typing import Any

from .ops.common import safe_div


def _base_share(seg: dict, result: dict) -> float | None:
    if seg.get("weight_base") is not None:
        return seg.get("weight_base")
    tb = result.get("total_base")
    if tb and seg.get("base") is not None:
        return safe_div(seg["base"], tb)
    return None


def _cur_share(seg: dict, result: dict) -> float | None:
    if seg.get("weight_cur") is not None:
        return seg.get("weight_cur")
    tc = result.get("total_cur")
    if tc and seg.get("cur") is not None:
        return safe_div(seg["cur"], tc)
    return None


def _contribution_share(seg: dict, result: dict) -> float | None:
    """Share of all movement this segment carries (absolute contribution share)."""
    if seg.get("abs_share") is not None:
        return abs(seg["abs_share"])
    segs = result.get("segments") or []
    field = "total" if result.get("operator") == "divisive" else "delta"
    if field in seg:
        abs_sum = math.fsum(abs(x.get(field) or 0.0) for x in segs)
        return safe_div(abs(seg.get(field) or 0.0), abs_sum)
    return None


def cell_numbers(seg: dict, result: dict) -> dict[str, Any]:
    """Three separate numbers for one explanation cell, plus supporting context."""
    contrib = _contribution_share(seg, result)
    base_share = _base_share(seg, result)
    cur_share = _cur_share(seg, result)
    share_change = None
    if base_share is not None and cur_share is not None:
        share_change = cur_share - base_share
    excess_multiple = None
    if contrib is not None and base_share is not None and base_share > 0:
        excess_multiple = contrib / base_share
    return {
        "key": seg.get("key"),
        "contribution": contrib,
        "excess_multiple": excess_multiple,
        "share_change": share_change,
        "base_share": base_share,
        "cur_share": cur_share,
        "n_groups": len(result.get("segments") or []),
        "value": seg.get("total" if result.get("operator") == "divisive" else "delta"),
    }


def distribution_and_residual(result: dict, keep: int | None = None) -> dict:
    """How the change is spread, plus residual (everything beyond the listed enums).

    keep is the caller's choice: without it every group is listed and the residual is empty.
    A keep that is not a whole number of 1 or more (zero, negative, True, a decimal, a string) is an input
    error (ValueError naming keep and the value received, in Chinese and in English).

    The residual lists every folded group one by one in ``items`` (key, value, contribution), so nothing that
    was merged into "the rest" is only a key.
    """
    if keep is not None and (isinstance(keep, bool) or not isinstance(keep, numbers.Integral) or keep < 1):
        raise ValueError(
            f"keep 必须是 None（全部保留）或 1 以上的整数；收到 {keep!r} / "
            f"keep must be a whole number of 1 or more, or None to keep every item; got {keep!r}"
        )
    segs = list(result.get("segments") or [])
    field = "total" if result.get("operator") == "divisive" else "delta"
    total_abs = math.fsum(abs(x.get(field) or 0.0) for x in segs) or 0.0
    ranked = sorted(segs, key=lambda x: abs(x.get(field) or 0.0), reverse=True)
    main, rest = (ranked, []) if keep is None else (ranked[:keep], ranked[keep:])
    residual_value = math.fsum(x.get(field) or 0.0 for x in rest)
    residual_abs = math.fsum(abs(x.get(field) or 0.0) for x in rest)
    return {
        "distribution": [
            {"key": x.get("key"), "value": x.get(field),
             "contribution": safe_div(abs(x.get(field) or 0.0), total_abs)}
            for x in main
        ],
        "residual": {
            "value": residual_value,
            "contribution": safe_div(residual_abs, total_abs) if total_abs else 0.0,
            "n_groups": len(rest),
            "keys": [x.get("key") for x in rest],
            "items": [
                {"key": x.get("key"), "value": x.get(field),
                 "contribution": safe_div(abs(x.get(field) or 0.0), total_abs) if total_abs else 0.0}
                for x in rest
            ],
        },
        "n_groups": len(segs),
    }
