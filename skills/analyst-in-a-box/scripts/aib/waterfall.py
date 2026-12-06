"""Contribution waterfall as a general method (analysis product card 4).

Outward P2 result after key members are already selected (three-gate AND logic
elsewhere — this module does not decide what is a key member):

- one cross-dimension waterfall of those members plus a residual step
- overlapping contribution counted once (incremental / mutually exclusive allocation)
- main step labels are signed contribution shares of the net change; shares including
  residual sum to 1.0 (100% of net change); absolute amounts are secondary
- when the key-member set is empty: still decompose via the analysis cut's dimension
  values (general-change distribution); residual is only leftover groups not listed —
  never the entire net change relabeled as Residual / 余差
- per-dimension waterfalls remain available as details only

Abstract counterexamples the method must refuse:
- listing only the largest enum and claiming it explains all of the change
- contribution shares that do not sum to 100% of net change with no residual named
- merging residual into the largest item
- promoting a non-selected mover into a key-member step to fill the chart
- presenting Residual as a dimension, a dimension value, or the main finding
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

    Absolute-movement share remains available when net is 0 (offsets cancel) so detail charts still close.
    """
    net = float(net_change or 0.0)
    abs_sum = math.fsum(abs(float(s.get("value") or 0.0)) for s in steps)
    for s in steps:
        val = float(s.get("value") or 0.0)
        s["share_of_net"] = safe_div(val, net) if net else 0.0
        s["share_of_movement"] = safe_div(abs(val), abs_sum) if abs_sum else 0.0


def contribution_steps(result: dict, *, dimension: str, keep: int = 4,
                       filters: dict | None = None) -> dict[str, Any]:
    """Per-dimension detail waterfall: top enums + separate residual (not the main conclusion)."""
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
    if result.get("operator") == "additive":
        net = (cur or 0.0) - (base or 0.0)
    else:
        net = math.fsum(float(x.get(vf) or 0.0) for x in segs)
    _attach_share_of_net(steps, net)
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
        "base": base,
        "current": cur,
        "net_change": net,
        "steps": steps,
        "value_field": vf,
        "parts_closed": closed,
        "shares_sum_to_one": abs(share_sum - 1.0) <= 1e-9 if net else True,
        "residual_folded_into_top": False,
        "residual_dropped": False,
    }


def waterfalls_for_dimensions(ws, metric: str, base, cur, filters: dict,
                              dimensions: list[str], *, keep: int = 4) -> list[dict]:
    """Per-dimension detail waterfalls (not the main cross-dimension conclusion)."""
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


def _standalone_contribution(ws, metric: str, base, cur, filters: dict,
                             dimension: str, key: Any) -> float:
    f = {**(filters or {}), dimension: key}
    return float(ws.total(metric, cur, f) - ws.total(metric, base, f))


def _exclusive_contribution(ws, metric: str, base, cur, filters: dict,
                            dimension: str, key: Any,
                            prior: list[tuple[str, Any]]) -> float:
    """Contribution of rows matching this member and none of the prior members."""
    old = getattr(ws, "run_exclude", None) or {}
    merged = {k: list(v) if not isinstance(v, list) else list(v) for k, v in old.items()}
    for d, k in prior:
        vals = list(merged.get(d) or [])
        if k not in vals:
            vals.append(k)
        merged[d] = vals
    ws.run_exclude = merged
    try:
        # Clearing caches so exclude takes effect on totals.
        if hasattr(ws, "_daily"):
            ws._daily.clear()
        if hasattr(ws, "_unique"):
            ws._unique.clear()
        return _standalone_contribution(ws, metric, base, cur, filters, dimension, key)
    finally:
        ws.run_exclude = old
        if hasattr(ws, "_daily"):
            ws._daily.clear()
        if hasattr(ws, "_unique"):
            ws._unique.clear()


def collect_key_members(ws, metric: str, base, cur, filters: dict,
                        dimensions: list[str]) -> list[dict]:
    """Select key members with the existing three-gate AND logic; do not retune thresholds.

    Members that fail stay out of this list (they belong in residual / general-change
    distribution). This function only selects; allocation happens separately.
    """
    from . import explanation_cells, search

    found: list[dict] = []
    seen: set[str] = set()
    for dim in dimensions:
        try:
            _seg, res = search.decompose(ws, metric, dim, base, cur, filters)
        except ValueError:
            continue
        if res.get("operator") not in ("additive", "divisive"):
            continue
        judged = explanation_cells.judge_cut(res, ws, dimension=dim)
        for f in judged.get("findings") or []:
            cell = f.get("cell") or {}
            key = cell.get("key")
            if key is None:
                continue
            mid = _member_id(dim, key)
            if mid in seen:
                continue
            seen.add(mid)
            standalone = float(cell.get("value") if cell.get("value") is not None
                               else _standalone_contribution(ws, metric, base, cur, filters, dim, key))
            found.append({
                "dimension": dim,
                "key": key,
                "standalone": standalone,
                "gates": f.get("gates"),
                "contribution": cell.get("contribution"),
            })
    found.sort(key=lambda m: abs(float(m.get("standalone") or 0.0)), reverse=True)
    return found


def cross_dimension_waterfall(ws, metric: str, base, cur, filters: dict,
                              key_members: list[dict], *,
                              net_change: float | None = None) -> dict[str, Any]:
    """One main waterfall: already-selected key members (exclusive) + residual.

    Does not decide key members. Residual always appears as a step.
    Callers must not use an empty key_members list to mean "show Residual as the
    whole change" — use `analysis_cut_waterfall` for the empty-key general-change path.
    """
    filt = dict(filters or {})
    if net_change is None:
        net_change = float(ws.total(metric, cur, filt) - ws.total(metric, base, filt))
    ordered = sorted(key_members, key=lambda m: abs(float(m.get("standalone") or 0.0)), reverse=True)
    exclusive_values: dict[str, float] = {}
    prior: list[tuple[str, Any]] = []
    for m in ordered:
        dim, key = m["dimension"], m["key"]
        val = _exclusive_contribution(ws, metric, base, cur, filt, dim, key, prior)
        exclusive_values[_member_id(dim, key)] = val
        prior.append((dim, key))
    steps = allocate_exclusive_steps(ordered, exclusive_values=exclusive_values, net_change=net_change)
    share_sum = math.fsum(s["share_of_net"] for s in steps)
    base_v = float(ws.total(metric, base, filt))
    cur_v = float(ws.total(metric, cur, filt))
    return {
        "kind": "cross_dimension",
        "dimension": None,  # members may come from several dimensions
        "filters": filt,
        "base": base_v,
        "current": cur_v,
        "net_change": float(net_change),
        "steps": steps,
        "key_members": [{"dimension": m["dimension"], "key": m["key"]} for m in ordered],
        "parts_closed": is_closed(float(net_change), [s["value"] for s in steps]),
        "shares_sum_to_one": abs(share_sum - 1.0) <= 1e-9 if net_change else True,
        "residual_folded_into_top": False,
        "residual_dropped": False,
        "selects_key_members": False,
        "general_change_distribution": False,
    }


def analysis_cut_waterfall(result: dict, *, dimension: str, keep: int = 4,
                           filters: dict | None = None,
                           net_change: float | None = None,
                           base: float | None = None,
                           current: float | None = None,
                           unit: str | None = None) -> dict[str, Any]:
    """Main chart when no key member passed the three gates.

    Decompose the net change with the analysis cut already computed. Steps are that
    cut's dimension values (distribution of a general change) — not key members / main
    causes. Residual is only groups not listed; it has no dimension and no member key.
    """
    wf = contribution_steps(result, dimension=dimension, keep=keep, filters=filters)
    for st in wf["steps"]:
        if st.get("residual"):
            st["dimension"] = None
            st["label_key"] = None
            st["key_member"] = False
        else:
            st["key_member"] = False
    if net_change is not None:
        wf["net_change"] = float(net_change)
        _attach_share_of_net(wf["steps"], float(net_change))
        share_sum = math.fsum(s["share_of_net"] for s in wf["steps"])
        wf["shares_sum_to_one"] = abs(share_sum - 1.0) <= 1e-9 if net_change else True
        wf["parts_closed"] = is_closed(float(net_change), [s["value"] for s in wf["steps"]])
    if base is not None:
        wf["base"] = float(base)
    if current is not None:
        wf["current"] = float(current)
    if unit is not None:
        wf["unit"] = unit
    # Keep the main-chart kind so share-of-net labels and report wiring stay consistent.
    wf["kind"] = "cross_dimension"
    wf["key_members"] = []
    wf["selects_key_members"] = False
    wf["general_change_distribution"] = True
    wf["analysis_dimension"] = dimension
    return wf


def decomposition_sentence_payload(wf: dict, *, labels: dict[str, str] | None = None,
                                   labels_en: dict[str, str] | None = None,
                                   labels_zh: dict[str, str] | None = None,
                                   general_change: bool | None = None) -> dict:
    """One bilingual-ready payload that accounts for 100% of the net change from the chart steps.

    Report/P5 cites this; it must not re-select or re-judge members.
    `labels` / `labels_en` / `labels_zh` map "dimension:key" → display label (optional;
    raw dimension=key is used only when a language has no label — callers should pass
    human labels so visitors never see engine codes).
    When the chart is a general-change distribution (empty key members), the sentence
    says so and states that distribution — never "no key members; residual 100% remains".
    """
    labels = labels or {}
    labels_en = labels_en or labels
    labels_zh = labels_zh or labels
    parts_en, parts_zh = [], []
    offsets_en, offsets_zh = [], []
    residual_en = residual_zh = None
    net = float(wf.get("net_change") or 0.0)
    if general_change is None:
        general_change = bool(wf.get("general_change_distribution")) and not (wf.get("key_members") or [])
    absorbed_en, absorbed_zh = [], []
    for st in wf.get("steps") or []:
        share = st.get("share_of_net")
        if st.get("residual"):
            residual_en = f"residual {share:.0%}" if share is not None else "residual"
            residual_zh = f"余差 {share:.0%}" if share is not None else "余差"
            continue
        mid = _member_id(st.get("dimension"), st.get("label_key"))
        fallback = f"{st.get('dimension')}={st.get('label_key')}"
        lab_en = labels_en.get(mid) or fallback
        lab_zh = labels_zh.get(mid) or fallback
        piece_en = f"{lab_en} {share:+.0%}" if share is not None else lab_en
        piece_zh = f"{lab_zh} {share:+.0%}" if share is not None else lab_zh
        stand = float(st.get("standalone") if st.get("standalone") is not None else (st.get("value") or 0.0))
        excl = float(st.get("value") or 0.0)
        # Exclusive far below standalone: overlap absorbed by earlier members — say so in the body.
        if abs(stand) > 1e-9 and abs(excl) < 0.5 * abs(stand):
            absorbed_en.append(lab_en)
            absorbed_zh.append(lab_zh)
            st["absorbed_by_prior"] = True
        if share is not None and share * net < 0:
            offsets_en.append(piece_en)
            offsets_zh.append(piece_zh)
        else:
            parts_en.append(piece_en)
            parts_zh.append(piece_zh)

    def _join(xs, empty="none"):
        return ", ".join(xs) if xs else empty

    if not absorbed_en:
        absorb_en = absorb_zh = ""
    elif len(absorbed_en) == 1:
        absorb_en = f" {_join(absorbed_en)} was absorbed by earlier members."
        absorb_zh = f"{_join(absorbed_zh)}被前面的成员吸收。"
    else:
        absorb_en = f" {_join(absorbed_en)} were absorbed by earlier members."
        absorb_zh = f"{_join(absorbed_zh)}被前面的成员吸收。"

    if general_change:
        # Distribution of a general change — do not call steps key members / main causes.
        empty_en = "spread across groups"
        empty_zh = "分散在各组"
        en = (f"This is a general change. Of the net change, {_join(parts_en, empty_en)}"
              + (f"; offsets {_join(offsets_en)}" if offsets_en else "")
              + (f"; {residual_en} remains" if residual_en else "")
              + "."
              + absorb_en)
        zh = (f"这是普遍变化。净变化中，{_join(parts_zh, empty_zh)}"
              + (f"；对冲 {_join(offsets_zh)}" if offsets_zh else "")
              + (f"；{residual_zh}为剩余" if residual_zh else "")
              + "。"
              + absorb_zh)
    else:
        en = (f"Of the net change, {_join(parts_en, 'no key members')}"
              + (f"; offsets {_join(offsets_en)}" if offsets_en else "")
              + (f"; {residual_en} remains" if residual_en else "")
              + "."
              + absorb_en)
        zh = (f"净变化中，{_join(parts_zh, '无过关关键成员')}"
              + (f"；对冲 {_join(offsets_zh)}" if offsets_zh else "")
              + (f"；{residual_zh}为剩余" if residual_zh else "")
              + "。"
              + absorb_zh)
    return {
        "en": en,
        "zh": zh,
        "from_chart": "charts.waterfall",
        "net_change": net,
        "shares_sum_to_one": wf.get("shares_sum_to_one"),
        "general_change": bool(general_change),
        "absorbed": [{"dimension": st.get("dimension"), "key": st.get("label_key")}
                     for st in (wf.get("steps") or []) if st.get("absorbed_by_prior")],
    }


def refuse_bad_claims(steps: list[dict], *, claimed_explains_all: bool) -> list[str]:
    """Abstract checks against the counterexamples in the card."""
    errors = []
    residual = [s for s in steps if s.get("residual") or s.get("others")]
    main = [s for s in steps if not (s.get("residual") or s.get("others"))]
    abs_sum = math.fsum(abs(s.get("value") or 0.0) for s in steps)
    if claimed_explains_all and main and residual and abs(residual[0].get("value") or 0.0) > 0:
        errors.append("largest_enums_claimed_to_explain_all_while_residual_nonzero")
    share_field = "share_of_net" if any("share_of_net" in s for s in steps) else "share_of_movement"
    share_sum = math.fsum(s.get(share_field) or 0.0 for s in steps)
    if abs_sum and abs(share_sum - 1.0) > 1e-6 and not residual:
        errors.append("shares_not_100pct_and_no_residual_named")
    if any(s.get("residual_folded_into_top") for s in steps):
        errors.append("residual_merged_into_largest")
    # Lone residual carrying ~100% of net (empty key-member plug path) is not a valid decomposition.
    if not main and residual and abs(float(residual[0].get(share_field) or 0.0)) >= 0.999:
        errors.append("lone_residual_presents_entire_net_change_as_finding")
    for st in residual:
        if st.get("label_key") is not None or (
                st.get("dimension") is not None and st.get("residual") and st.get("keys") == []):
            # Main-chart residual leftover must not look like a dimension value; detail charts may
            # keep the cut dimension on the residual bucket (keys listed) — skip those.
            if st.get("keys") == [] or st.get("keys") is None:
                if st.get("label_key") is not None:
                    errors.append("residual_step_has_member_key")
    return errors
