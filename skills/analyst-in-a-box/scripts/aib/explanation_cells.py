"""What counts as a main problem: explanation-cell judgment (analysis product card 2).

Judge each cell with three separate numbers — contribution, excess multiple
(contribution share ÷ base-period share), and share change — not one combined score.
High contribution that is expected (few values, or a large base share with excess
multiple near 1) is not a finding. If nothing passes, report a general change with
the distribution and residual; do not invent a main cause or pair "main / secondary"
boilerplate. Putting a dimension in data quality or a first cut does not replace this.
Thresholds are named params and are not calibrated here — the decision logic is.
"""

from __future__ import annotations

import math
from typing import Any

from .defaults import param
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
    # Ratios: |total| / sum(|total|)
    segs = result.get("segments") or []
    field = "total" if result.get("operator") == "divisive" else "delta"
    if field in seg:
        abs_sum = math.fsum(abs(x.get(field) or 0.0) for x in segs)
        return safe_div(abs(seg.get(field) or 0.0), abs_sum)
    return result.get("top1_abs_share") if seg.get("key") == result.get("top1_key") else None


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


def excess_near_one(excess_multiple: float | None, band: float) -> bool:
    if excess_multiple is None:
        return False
    return abs(excess_multiple - 1.0) <= band


def is_expected_high_contribution(cell: dict, *, near_band: float, large_base: float) -> bool:
    """High contribution that looks like the base mix repeating itself — not a finding.

    Includes: few enum values with excess multiple near 1; or the slice already had a large
    base share and excess multiple is near 1. Does NOT mean few values can never be a problem.
    """
    contrib = cell.get("contribution")
    if contrib is None or contrib <= 0:
        return False
    near = excess_near_one(cell.get("excess_multiple"), near_band)
    if not near:
        return False
    n = cell.get("n_groups") or 0
    base = cell.get("base_share")
    if n and n <= 2:
        return True
    if base is not None and base >= large_base:
        return True
    return False


def clearly_unusual(cell: dict, *, min_excess_multiple: float, min_share_change: float) -> bool:
    """Few values may still pass when excess multiple and share change are clearly large."""
    em = cell.get("excess_multiple")
    sc = cell.get("share_change")
    if em is None or sc is None:
        return False
    return em >= min_excess_multiple and abs(sc) >= min_share_change


def passes_as_finding(cell: dict, ws) -> dict[str, Any]:
    """Judge one cell with three separate gates (AND), not a combined score.

    Thresholds are named params; they are not calibrated in this change — only the logic is.
    """
    near_band = float(param(ws, "finding_excess_near_one_band"))
    large_base = float(param(ws, "finding_large_base_share"))
    min_contrib = float(param(ws, "finding_min_contribution"))
    min_excess = float(param(ws, "finding_min_excess_multiple"))
    min_share_chg = float(param(ws, "finding_min_share_change"))

    reasons = []
    expected = is_expected_high_contribution(cell, near_band=near_band, large_base=large_base)
    unusual = clearly_unusual(cell, min_excess_multiple=min_excess, min_share_change=min_share_chg)

    # Counterexample: few values with clearly large excess multiple and share change may still pass.
    if expected and not unusual:
        return {"pass": False, "reason": "expected_from_base_mix", "cell": cell,
                "gates": {"contribution": False, "excess_multiple": False, "share_change": False}}

    c_ok = cell.get("contribution") is not None and cell["contribution"] >= min_contrib
    e_ok = cell.get("excess_multiple") is not None and cell["excess_multiple"] >= min_excess
    s_ok = cell.get("share_change") is not None and abs(cell["share_change"]) >= min_share_chg
    if not c_ok:
        reasons.append("contribution_below_threshold")
    if not e_ok:
        reasons.append("excess_multiple_below_threshold")
    if not s_ok:
        reasons.append("share_change_below_threshold")
    ok = c_ok and e_ok and s_ok
    return {
        "pass": ok,
        "reason": "passes_three_gates" if ok else (reasons[0] if reasons else "failed"),
        "reasons": reasons,
        "cell": cell,
        "gates": {"contribution": c_ok, "excess_multiple": e_ok, "share_change": s_ok},
    }


def distribution_and_residual(result: dict, keep: int = 4) -> dict:
    """How the change is spread, plus residual (everything beyond the main enums)."""
    segs = list(result.get("segments") or [])
    field = "total" if result.get("operator") == "divisive" else "delta"
    total_abs = math.fsum(abs(x.get(field) or 0.0) for x in segs) or 0.0
    ranked = sorted(segs, key=lambda x: abs(x.get(field) or 0.0), reverse=True)
    main, rest = ranked[:keep], ranked[keep:]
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
        },
        "n_groups": len(segs),
    }


def judge_cut(result: dict, ws, *, dimension: str | None = None) -> dict:
    """Judge a cut's segments. First-cut / data-quality placement does not replace this."""
    segs = result.get("segments") or []
    findings = []
    for seg in segs:
        cell = cell_numbers(seg, result)
        verdict = passes_as_finding(cell, ws)
        if verdict["pass"]:
            findings.append({**verdict, "dimension": dimension})
    findings.sort(key=lambda f: -(f["cell"].get("contribution") or 0.0))
    dist = distribution_and_residual(result)
    if not findings:
        return {
            "kind": "general_change",
            "findings": [],
            "main": None,
            "secondary": None,  # never invent a main/secondary pairing
            "distribution": dist["distribution"],
            "residual": dist["residual"],
            "n_groups": dist["n_groups"],
            "dimension": dimension,
        }
    return {
        "kind": "findings",
        "findings": findings,
        "main": findings[0],
        # No boilerplate secondary pairing — only additional cells that independently pass.
        "secondary": None,
        "additional": findings[1:],
        "distribution": dist["distribution"],
        "residual": dist["residual"],
        "n_groups": dist["n_groups"],
        "dimension": dimension,
    }


# Exits or entrants this large are taken out before the ongoing values are judged.
# Below this, a thin tail stays in the same denominator. Not a calibrated default.
STRUCTURE_GROUP_MIN_SHARE = 0.15


def segment_exit(seg) -> bool:
    return float(seg.get("base") or 0.0) > 0.0 and float(seg.get("cur") or 0.0) == 0.0


def segment_entrant(seg) -> bool:
    return float(seg.get("base") or 0.0) == 0.0 and float(seg.get("cur") or 0.0) > 0.0


def segment_ongoing(seg) -> bool:
    return float(seg.get("base") or 0.0) > 0.0 and float(seg.get("cur") or 0.0) > 0.0


def structure_split(result: dict) -> dict | None:
    """Exit and entrant groups when a thin tail is large enough to split off.

    Additive cuts only. A group is kept when its absolute movement is at least
    ``STRUCTURE_GROUP_MIN_SHARE`` of the cut, and at least two ongoing values
    remain with a base, a current total, and some movement. Returns None when
    the tail stays in the same denominator. Does not call ``judge_cut``.
    """
    if (result or {}).get("operator") != "additive":
        return None
    segments = list(result.get("segments") or [])
    total_abs = math.fsum(abs(s.get("delta") or 0.0) for s in segments)
    if total_abs <= 0:
        return None

    def pack(kind: str, pred) -> dict | None:
        chosen = [s for s in segments if pred(s)]
        moved = math.fsum(abs(s.get("delta") or 0.0) for s in chosen)
        share = moved / total_abs
        if share < STRUCTURE_GROUP_MIN_SHARE or not chosen:
            return None
        ordered = sorted(chosen, key=lambda s: (-abs(s.get("delta") or 0.0), str(s.get("key"))))
        return {
            "kind": kind,
            "count": len(ordered),
            "keys": [s.get("key") for s in ordered],
            "delta": math.fsum(s.get("delta") or 0.0 for s in ordered),
            "share": share,
        }

    groups = [g for g in (pack("exit", segment_exit), pack("entrant", segment_entrant)) if g]
    if not groups:
        return None
    ongoing = [s for s in segments if segment_ongoing(s)]
    if len(ongoing) < 2:
        return None
    total_base = math.fsum(float(s.get("base") or 0.0) for s in ongoing)
    total_cur = math.fsum(float(s.get("cur") or 0.0) for s in ongoing)
    moved = math.fsum(abs(float(s.get("delta") or 0.0)) for s in ongoing)
    if total_base <= 0 or total_cur <= 0 or moved <= 0:
        return None
    cleaned = [
        {k: v for k, v in s.items() if k not in ("abs_share", "weight_base", "weight_cur")}
        for s in ongoing
    ]
    return {
        "groups": groups,
        "ongoing_result": {
            "operator": "additive",
            "total_base": total_base,
            "total_cur": total_cur,
            "total_delta": total_cur - total_base,
            "segments": cleaned,
        },
    }


def ongoing_findings(ws, result, dimension):
    """Re-judge ongoing values when the structure split applies and they are findings.

    ``judge_cut`` on the full cut is unchanged. Returns the ongoing judgment, or
    None when the tail is too small or those values are not findings.
    """
    split = structure_split(result)
    if split is None:
        return None
    judged = judge_cut(split["ongoing_result"], ws, dimension=dimension)
    if judged.get("kind") != "findings":
        return None
    return judged
