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
    with `dropped: true` so the chart/sentence can name them without a numeric step.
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
        "selects_key_members": False,
        "general_change_distribution": False,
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
            _ = totals["rest"]  # kept for record / callers reading blocks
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
        "selects_key_members": False,
        "general_change_distribution": False,
    }


def cross_dimension_waterfall(ws, metric: str, base, cur, filters: dict,
                              key_members: list[dict], *,
                              net_change: float | None = None) -> dict[str, Any]:
    """One main waterfall: already-selected key members (exclusive) + residual.

    Does not decide key members. Residual always appears as a step.
    Callers must not use an empty key_members list to mean "show Residual as the
    whole change" — use `analysis_cut_waterfall` for the empty-key general-change path.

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


def _signed_pct(share: float) -> str:
    """Signed percent with a real minus (U+2212), never a hyphen, for negative shares."""
    raw = f"{share:+.0%}"
    return "\u2212" + raw[1:] if raw.startswith("-") else raw


def sentence_no_cut() -> dict:
    return {
        "en": "No cut was made in this run, so there is no breakdown.",
        "zh": "本次没有做切分，所以没有拆解。",
        "from_chart": None,
        "no_cut": True,
    }


def sentence_non_additive_ratio() -> dict:
    return {
        "en": ("This metric's numerator or denominator cannot be added across segments "
               "(distinct count or mean), so no cross-dimension breakdown is drawn this time."),
        "zh": "这个指标的分子或分母不能按段相加（去重计数或均值），所以本次不画跨维度拆解。",
        "from_chart": None,
        "non_additive_ratio": True,
    }


def sentence_main_chart_blocked() -> dict:
    return {
        "en": ("One step in the main chart is not a finite number, or the steps do not add up "
               "to the net change; do not use this breakdown."),
        "zh": "主图里有一步不是有限数字，或各步加起来不等于总变化；这份报告的拆解不能用。",
        "from_chart": "charts.waterfall",
        "blocked": True,
    }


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
    Dropped empty blocks (contained in earlier members) get a no-number note naming them.
    """
    labels = labels or {}
    labels_en = labels_en or labels
    labels_zh = labels_zh or labels
    parts_en, parts_zh = [], []
    offsets_en, offsets_zh = [], []
    residual_en = residual_zh = None
    net = float(wf.get("net_change") or 0.0) if wf.get("net_change") is not None else 0.0
    if not math.isfinite(net):
        net = 0.0
    if general_change is None:
        general_change = bool(wf.get("general_change_distribution")) and not (wf.get("key_members") or [])
    for st in wf.get("steps") or []:
        share = st.get("share_of_net")
        if share is not None and not (isinstance(share, (int, float)) and math.isfinite(float(share))):
            share = None
        if st.get("residual"):
            if share is not None:
                # Residual keeps unsigned percent text; only the minus glyph is normalized.
                res_pct = f"{share:.0%}".replace("-", "\u2212")
                residual_en = f"residual {res_pct}"
                residual_zh = f"余差 {res_pct}"
            else:
                residual_en, residual_zh = "residual", "余差"
            continue
        mid = _member_id(st.get("dimension"), st.get("label_key"))
        fallback = f"{st.get('dimension')}={st.get('label_key')}"
        lab_en = labels_en.get(mid) or fallback
        lab_zh = labels_zh.get(mid) or fallback
        piece_en = f"{lab_en} {_signed_pct(share)}" if share is not None else lab_en
        piece_zh = f"{lab_zh} {_signed_pct(share)}" if share is not None else lab_zh
        if moves_against_total(st):
            offsets_en.append(piece_en)
            offsets_zh.append(piece_zh)
        else:
            parts_en.append(piece_en)
            parts_zh.append(piece_zh)

    def _join(xs, empty="none"):
        return ", ".join(xs) if xs else empty

    dropped_notes_en, dropped_notes_zh = [], []
    for b in wf.get("blocks") or []:
        if not b.get("dropped") or b.get("reason") != "contained_in_earlier_members":
            continue
        mid = _member_id(b.get("dimension"), b.get("key"))
        fallback = f"{b.get('dimension')}={b.get('key')}"
        lab_en = labels_en.get(mid) or fallback
        lab_zh = labels_zh.get(mid) or fallback
        dropped_notes_en.append(
            f"{lab_en}'s rows are all inside earlier members, so it has no step of its own.")
        dropped_notes_zh.append(f"{lab_zh} 的行已经全部包含在前面的成员里，不单独成步。")

    if general_change:
        # Distribution of a general change — do not call steps key members / main causes.
        empty_en = "spread across groups"
        empty_zh = "分散在各组"
        en = (f"This is a general change. Of the net change, {_join(parts_en, empty_en)}"
              + (f"; offsets {_join(offsets_en)}" if offsets_en else "")
              + (f"; {residual_en} remains" if residual_en else "")
              + ".")
        zh = (f"这是普遍变化。净变化中，{_join(parts_zh, empty_zh)}"
              + (f"；对冲 {_join(offsets_zh)}" if offsets_zh else "")
              + (f"；{residual_zh}为剩余" if residual_zh else "")
              + "。")
    else:
        en = (f"Of the net change, {_join(parts_en, 'no key members')}"
              + (f"; offsets {_join(offsets_en)}" if offsets_en else "")
              + (f"; {residual_en} remains" if residual_en else "")
              + ".")
        zh = (f"净变化中，{_join(parts_zh, '无过关关键成员')}"
              + (f"；对冲 {_join(offsets_zh)}" if offsets_zh else "")
              + (f"；{residual_zh}为剩余" if residual_zh else "")
              + "。")
    if dropped_notes_en:
        en = en + " " + " ".join(dropped_notes_en)
        zh = zh + "".join(dropped_notes_zh)
    return {
        "en": en,
        "zh": zh,
        "from_chart": "charts.waterfall",
        "net_change": net,
        "shares_sum_to_one": wf.get("shares_sum_to_one"),
        "general_change": bool(general_change),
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
