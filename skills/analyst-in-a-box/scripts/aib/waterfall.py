"""Contribution waterfall arithmetic (a tool: it allocates, it does not judge).

The caller passes the member list; this module only computes:

- exclusive (incremental) allocation, so overlapping contribution is counted once
- on the cross-dimension waterfall (allocate_exclusive_steps): one residual step, always present, so steps +
  residual add up to the net change
- signed share of the net change per step (shares including residual sum to 1.0)
- per-dimension detail waterfalls on request (the caller passes `keep`; without it nothing is merged, a merged tail
  is always listed in full, and when nothing is merged there is no "other" (residual) step at all, see contribution_steps)

It does not choose members, does not fall back to another cut, does not write
sentences, and does not block or refuse a chart. Whether a decomposition is good
enough to say is the analyst's call, not this module's.
"""

from __future__ import annotations

import math
from typing import Any

from .ops.common import is_closed, safe_div
from .params import positive_int_or_none

# A note (never a change of any value) is put on the shares when |net change| is smaller than this share of the total
# movement (the sum of every member's |value|): dividing by a net that small makes every share of net huge.
NET_TINY_VS_MOVEMENT = 1e-6
NOTE_NET_ZERO = "net change is 0, a share of it cannot be computed"
NOTE_NET_TINY = "net change is tiny next to the total movement, so every share of net is huge"
NOTE_VALUE_MISSING = "value is missing"
NOTE_NO_MOVEMENT = "movement is 0, a share of it cannot be computed"


def _value_field(result: dict) -> str:
    op = result.get("operator")
    if op == "additive":
        return "delta"
    if op == "divisive":
        return "total"
    return "delta" if "delta" in (result.get("segments") or [{}])[0] else "total"


def _member_id(dimension: str, key: Any) -> str:
    return f"{dimension}:{key}"


def allocate_exclusive_steps(
    members: list[dict],
    *,
    exclusive_values: dict[str, float],
    net_change: float,
) -> list[dict]:
    """Build steps from already-selected members using precomputed exclusive values.

    `members` are ordered by the caller (typically |standalone| descending).
    `exclusive_values` maps "dimension:key" → mutually exclusive contribution.
    Residual is always appended, including when its value is 0.
    """
    steps: list[dict] = []
    placed = 0.0
    for m in members:
        mid = _member_id(m["dimension"], m["key"])
        val = float(exclusive_values.get(mid, 0.0))
        steps.append({
            "label_key": m["key"],
            "dimension": m["dimension"],
            "value": val,
            "standalone": float(m.get("standalone") or val),
            "residual": False,
        })
        placed = math.fsum([placed, val])
    residual_value = float(net_change) - placed
    # Close tiny float noise into residual so shares of net still sum to 1.0.
    if abs(residual_value) <= 1e-9 * max(1.0, abs(float(net_change) or 1.0)):
        residual_value = 0.0
    steps.append({
        "label_key": None,
        "dimension": None,
        "value": residual_value,
        "others": 0,
        "residual": True,
        "keys": [],
    })
    _attach_share_of_net(steps, net_change)
    return steps


def _attach_share_of_net(steps: list[dict], net_change: float) -> None:
    """Signed contribution share of the net change. Including residual, shares sum to 1.0 when net ≠ 0.

    Absolute-movement share remains available when net is 0 (movements cancel out) so detail charts still close.
    """
    net = float(net_change or 0.0)
    abs_sum = math.fsum(abs(float(s.get("value") or 0.0)) for s in steps)
    for s in steps:
        val = float(s.get("value") or 0.0)
        s["share_of_net"] = safe_div(val, net) if net else 0.0
        s["share_of_movement"] = safe_div(abs(val), abs_sum) if abs_sum else 0.0


def moves_against_total(step: dict) -> bool:
    """True when this step moves against the total (share_of_net < 0).

    share_of_net is already signed relative to the net change (positive = same
    direction as the total). Do not multiply share by net again — that reverses
    the label whenever the total falls.
    """
    share = step.get("share_of_net")
    if share is None:
        return False
    if not (isinstance(share, (int, float)) and math.isfinite(float(share))):
        return False
    return float(share) < 0


def _merged_item(x: dict, vf: str, net: float, net_note: str | None, step_movement: float) -> dict:
    """One value that went into the merged step, with its own number.

    share_of_net is value / net change. share_of_movement is |value| / the sum of |value| of the steps (the same
    denominator the steps' own share_of_movement uses). A share that cannot be computed is None and says why in a
    *_note field (never 0.0, which would read as "no contribution"); a missing value stays None."""
    raw = x.get(vf)
    item: dict[str, Any] = {"key": x.get("key"), "value": None if raw is None else float(raw)}
    if raw is None:
        item.update(share_of_net=None, share_of_movement=None,
                    share_of_net_note=NOTE_VALUE_MISSING, share_of_movement_note=NOTE_VALUE_MISSING)
        return item
    val = float(raw)
    item["share_of_net"] = safe_div(val, net) if net else None
    if net_note:
        item["share_of_net_note"] = net_note
    if step_movement:
        item["share_of_movement"] = safe_div(abs(val), step_movement)
    else:
        item["share_of_movement"] = None
        item["share_of_movement_note"] = NOTE_NO_MOVEMENT
    return item


def contribution_steps(result: dict, *, dimension: str, keep: int | None = None,
                       filters: dict | None = None) -> dict[str, Any]:
    """Per-dimension detail waterfall (not the main conclusion).

    `keep` is the AI's own choice and has no default. Not given: every value is a step and nothing is merged.
    Given: it must be a positive integer (anything else raises params.BadParam naming it); the largest |value|
    steps stay and the rest are merged into one residual ("other") step, which exists only when something was merged:
    with no `keep`, or `keep` at or above the number of values, there is no residual step at all.
    That step never hides what it merged:
    `others` counts the values, `keys` and `merged` list every one of them with its own value and its signed
    share of the net change, and its own `share_of_net` is the merged share of the total.
    """
    keep = positive_int_or_none("keep", keep)
    vf = _value_field(result)
    segs = list(result.get("segments") or [])
    segs = sorted(segs, key=lambda x: abs(x.get(vf) or 0.0), reverse=True)
    # No keep passed: keep every item, merge nothing. keep passed: merge the rest into residual (only if any).
    top, rest = (segs, []) if keep is None else (segs[:keep], segs[keep:])
    steps = []
    for x in top:
        val = float(x.get(vf) or 0.0)
        steps.append({
            "label_key": x.get("key"),
            "dimension": dimension,
            "value": val,
            "residual": False,
        })
    if rest:   # nothing merged, no "other" step
        steps.append({
            "label_key": None,
            "dimension": dimension,
            "value": math.fsum(float(x.get(vf) or 0.0) for x in rest),
            "others": len(rest),
            "residual": True,
            "keys": [x.get("key") for x in rest],
        })
    base = result["total_base"] if result.get("operator") == "additive" else result.get("rate_base")
    cur = result["total_cur"] if result.get("operator") == "additive" else result.get("rate_cur")
    if result.get("operator") == "additive":
        net = (cur or 0.0) - (base or 0.0)
    else:
        net = math.fsum(float(x.get(vf) or 0.0) for x in segs)
    _attach_share_of_net(steps, net)
    movement = math.fsum(abs(float(x.get(vf) or 0.0)) for x in segs)
    if not net:
        net_note = NOTE_NET_ZERO
    elif movement and abs(net) < NET_TINY_VS_MOVEMENT * movement:
        net_note = NOTE_NET_TINY
    else:
        net_note = None
    if net_note:
        for s in steps:
            s["share_of_net_note"] = net_note   # the values stay as they are; the note says how to read them
    step_movement = math.fsum(abs(s["value"]) for s in steps)
    if rest:
        steps[-1]["merged"] = [_merged_item(x, vf, net, net_note, step_movement) for x in rest]
    values = [s["value"] for s in steps]
    share_sum = math.fsum(s["share_of_net"] for s in steps)
    if result.get("operator") == "additive":
        closed = is_closed(net, values)
    else:
        closed = is_closed(math.fsum(float(x.get(vf) or 0.0) for x in segs), values)
    return {
        "kind": "per_dimension",
        "dimension": dimension,
        "filters": dict(filters or {}),
        "keep": keep,
        "n_members": len(segs),
        "base": base,
        "current": cur,
        "net_change": net,
        "movement": movement,
        "share_of_net_note": net_note,
        "steps": steps,
        "value_field": vf,
        "parts_closed": closed,
        "shares_sum_to_one": abs(share_sum - 1.0) <= 1e-9 if net else True,
        "residual_folded_into_top": False,
        "residual_dropped": False,
    }


def waterfalls_for_dimensions(ws, metric: str, base, cur, filters: dict,
                              dimensions: list[str], *, keep: int | None = None) -> list[dict]:
    """Per-dimension detail waterfalls (not the main cross-dimension conclusion)."""
    from . import search

    positive_int_or_none("keep", keep)   # a bad keep is an error even when no dimension gets cut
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


def _standalone_contribution(ws, metric: str, base, cur, filters: dict,
                             dimension: str, key: Any) -> float:
    f = {**(filters or {}), dimension: key}
    return float(ws.total(metric, cur, f) - ws.total(metric, base, f))


def _with_run_exclude(ws, prior: list[tuple[str, Any]], fn):
    """Run `fn` with prior members added to run_exclude; restore caches afterward.

    Exclude values are normalised with workspace._as_filter_values so a scalar
    string (or int) stays one member — never list("mobile") → ['m','o',...].
    The original `ws.run_exclude` object is restored exactly afterward.
    """
    from .workspace import _as_filter_values

    old = getattr(ws, "run_exclude", None) or {}
    merged = {k: _as_filter_values(v) for k, v in old.items()}
    for d, k in prior:
        vals = list(merged.get(d) or [])
        if k not in vals:
            vals.append(k)
        merged[d] = vals
    ws.run_exclude = merged
    try:
        if hasattr(ws, "_daily"):
            ws._daily.clear()
        if hasattr(ws, "_unique"):
            ws._unique.clear()
        return fn()
    finally:
        ws.run_exclude = old
        if hasattr(ws, "_daily"):
            ws._daily.clear()
        if hasattr(ws, "_unique"):
            ws._unique.clear()


def _exclusive_contribution(ws, metric: str, base, cur, filters: dict,
                            dimension: str, key: Any,
                            prior: list[tuple[str, Any]]) -> float:
    """Contribution of rows matching this member and none of the prior members."""
    return _with_run_exclude(
        ws, prior,
        lambda: _standalone_contribution(ws, metric, base, cur, filters, dimension, key))


def ratio_parts_additive(ws, metric: str) -> bool:
    """True when both numerator and denominator measures add across segments (or metric is not a ratio)."""
    m = ws.metrics.get(metric) or {}
    if m.get("kind") != "ratio":
        return True
    for part in (m["numerator"], m["denominator"]):
        name = ws.metrics[part]["measure"]
        if not ws._additive_by_day(name):
            return False
    return True


def _ratio_quad(ws, metric: str, base, cur, filters: dict) -> tuple[float, float, float, float]:
    m = ws.metrics[metric]
    num, den = m["numerator"], m["denominator"]
    return (
        float(ws.total(num, base, filters) or 0.0),
        float(ws.total(den, base, filters) or 0.0),
        float(ws.total(num, cur, filters) or 0.0),
        float(ws.total(den, cur, filters) or 0.0),
    )


def _quad_empty(quad: tuple[float, float, float, float]) -> bool:
    return all(float(x) == 0.0 for x in quad)


def _ratio_partition_segments(ws, metric: str, base, cur, filters: dict,
                              ordered_members: list[dict]) -> tuple[dict, dict]:
    """Mutually exclusive blocks covering all rows → {block_id: (n0,d0,n1,d1)} plus block metadata.

    Empty blocks (no rows in either period) are dropped from the segment dict but kept in `blocks`
    with `dropped: true` so the chart can name them without a numeric step.
    """
    from .ops.common import key_str

    filt = dict(filters or {})
    segments: dict = {}
    blocks: list[dict] = []
    kept: list[dict] = []
    prior: list[tuple[str, Any]] = []
    for m in ordered_members:
        dim, key = m["dimension"], m["key"]
        mid = _member_id(dim, key)
        quad = _with_run_exclude(
            ws, prior,
            lambda dim=dim, key=key: _ratio_quad(ws, metric, base, cur, {**filt, dim: key}))
        block = {"id": mid, "dimension": dim, "key": key, "residual": False,
                 "key_str": key_str(key)}
        if _quad_empty(quad):
            block["dropped"] = True
            block["reason"] = "contained_in_earlier_members"
            block["contained_in"] = [{"dimension": d, "key": k} for d, k in prior]
            blocks.append(block)
        else:
            segments[mid] = quad
            block["dropped"] = False
            blocks.append(block)
            kept.append(m)
        prior.append((dim, key))
    rest_quad = _with_run_exclude(ws, prior, lambda: _ratio_quad(ws, metric, base, cur, filt))
    rest_block = {"id": "rest", "key": "rest", "residual": True, "dropped": False}
    if _quad_empty(rest_quad):
        rest_block["dropped"] = True
        rest_block["reason"] = "empty_rest"
    else:
        segments["rest"] = rest_quad
    blocks.append(rest_block)
    return segments, {"blocks": blocks, "kept_members": kept}


def _cross_dimension_additive(ws, metric: str, base, cur, filters: dict,
                              key_members: list[dict], *,
                              net_change: float) -> dict[str, Any]:
    """Additive metrics: exclusive row allocation (unchanged path)."""
    filt = dict(filters or {})
    ordered = sorted(key_members, key=lambda m: abs(float(m.get("standalone") or 0.0)), reverse=True)
    exclusive_values: dict[str, float] = {}
    prior: list[tuple[str, Any]] = []
    blocks: list[dict] = []
    for m in ordered:
        dim, key = m["dimension"], m["key"]
        mid = _member_id(dim, key)
        val = _exclusive_contribution(ws, metric, base, cur, filt, dim, key, prior)
        exclusive_values[mid] = val
        blocks.append({"id": mid, "dimension": dim, "key": key, "residual": False, "dropped": False})
        prior.append((dim, key))
    blocks.append({"id": "rest", "key": "rest", "residual": True, "dropped": False})
    steps = allocate_exclusive_steps(ordered, exclusive_values=exclusive_values, net_change=net_change)
    share_sum = math.fsum(s["share_of_net"] for s in steps)
    base_v = float(ws.total(metric, base, filt))
    cur_v = float(ws.total(metric, cur, filt))
    return {
        "kind": "cross_dimension",
        "dimension": None,
        "filters": filt,
        "base": base_v,
        "current": cur_v,
        "net_change": float(net_change),
        "steps": steps,
        "key_members": [{"dimension": m["dimension"], "key": m["key"]} for m in ordered],
        "blocks": blocks,
        "method": "exclusive_additive",
        "parts_closed": is_closed(float(net_change), [s["value"] for s in steps]),
        "shares_sum_to_one": abs(share_sum - 1.0) <= 1e-9 if net_change else True,
        "residual_folded_into_top": False,
        "residual_dropped": False,
    }


def _cross_dimension_ratio(ws, metric: str, base, cur, filters: dict,
                           key_members: list[dict], *,
                           net_change: float) -> dict[str, Any]:
    """Ratio metrics: exclusive partitions + one Kitagawa / divisive.decompose pass."""
    from .ops import divisive
    from .ops.common import key_str

    filt = dict(filters or {})
    ordered = sorted(
        key_members,
        key=lambda m: (-abs(float(m.get("standalone") or 0.0)), m["dimension"], key_str(m["key"])),
    )
    segments, meta = _ratio_partition_segments(ws, metric, base, cur, filt, ordered)
    kept = meta["kept_members"]
    blocks = meta["blocks"]
    if not segments:
        # No non-empty blocks — fall back to residual-only accounting of the net change.
        steps = allocate_exclusive_steps([], exclusive_values={}, net_change=net_change)
    else:
        result = divisive.decompose(segments, label="cross_dimension")
        totals = divisive.segment_contribution_totals(result)
        exclusive_values = {
            _member_id(m["dimension"], m["key"]): float(totals.get(_member_id(m["dimension"], m["key"]), 0.0))
            for m in kept
        }
        steps = allocate_exclusive_steps(kept, exclusive_values=exclusive_values, net_change=net_change)
        # Residual step should match the rest block's contribution when present.
        if "rest" in totals:
            res = next(st for st in steps if st.get("residual"))
            # Prefer closure via net − placed; rest total is the mathematical counterpart.
            res["rest_block_total"] = float(totals["rest"])
    share_sum = math.fsum(s["share_of_net"] for s in steps)
    base_v = float(ws.total(metric, base, filt))
    cur_v = float(ws.total(metric, cur, filt))
    return {
        "kind": "cross_dimension",
        "dimension": None,
        "filters": filt,
        "base": base_v,
        "current": cur_v,
        "net_change": float(net_change),
        "steps": steps,
        "key_members": [{"dimension": m["dimension"], "key": m["key"]} for m in kept],
        "blocks": blocks,
        "method": "partition_ratio_decompose",
        "parts_closed": is_closed(float(net_change), [s["value"] for s in steps]),
        "shares_sum_to_one": abs(share_sum - 1.0) <= 1e-9 if net_change else True,
        "residual_folded_into_top": False,
        "residual_dropped": False,
    }


def cross_dimension_waterfall(ws, metric: str, base, cur, filters: dict,
                              key_members: list[dict], *,
                              net_change: float | None = None) -> dict[str, Any]:
    """One cross-dimension waterfall: the members the caller passes (exclusive) + residual.

    Every member passed in is allocated; nothing is selected, dropped or truncated here
    (apart from ratio members wholly contained in earlier ones, reported in `blocks`).
    Residual always appears as a step. An empty member list gives a residual-only step.

    Additive metrics keep exclusive row allocation. Ratio metrics use mutually exclusive
    partitions and one divisive.decompose pass so steps are contributions to the rate change.
    """
    from . import search

    filt = dict(filters or {})
    if net_change is None:
        net_change = float(ws.total(metric, cur, filt) - ws.total(metric, base, filt))
    if search.is_ratio(ws, metric):
        return _cross_dimension_ratio(ws, metric, base, cur, filt, key_members, net_change=float(net_change))
    return _cross_dimension_additive(ws, metric, base, cur, filt, key_members, net_change=float(net_change))
