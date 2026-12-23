"""What the report says, computed: main cause, what offset it, what was ruled out, when it started, and chart data.

Every number here comes from the run state or the workspace; report.py only formats it. The structured parts
(`narrative`, `charts`) are also what a page draws from, so they are plain JSON with stable field names.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics

from .defaults import param
from .windows import days

DAY = dt.timedelta(days=1)


def _ratio(ws, m):
    return ws.metrics[m].get("kind") == "ratio"


def leaf(s):
    return next((x for x in s["slots"] if x.get("leaf", True)), None)


def slot_filters(slot):
    f = dict(slot["filters"])
    f.update({d: v for d, v in slot["path"]})
    f[slot["dimension"]] = slot["value"]
    return f


def parent_filters(slot):
    f = dict(slot["filters"])
    f.update({d: v for d, v in slot["path"]})
    return f


# ---------- the rest of the total, against its usual growth ----------

def _part(ws, m, w, scope, top):
    """(value of the scope without the top group, value of the top group) in window w."""
    if _ratio(ws, m):
        mm = ws.metrics[m]
        n_all, d_all = ws.total(mm["numerator"], w, scope), ws.total(mm["denominator"], w, scope)
        n_top, d_top = ws.total(mm["numerator"], w, top), ws.total(mm["denominator"], w, top)
        rest = (n_all - n_top) / (d_all - d_top) if d_all - d_top else None
        return rest, (n_top / d_top if d_top else None)
    t = ws.total(m, w, top)
    return ws.total(m, w, scope) - t, t


def _change(ws, m, b, c):
    if b is None or c is None:
        return None
    if _ratio(ws, m):
        return c - b
    return c / b - 1 if b else None


def rest_of_total(ws, s, slot):
    """Without the main group, how much did the rest change, and is that normal for it?"""
    m = s["metric"]
    scope, top = parent_filters(slot), slot_filters(slot)
    rb, tb = _part(ws, m, s["base"], scope, top)
    rc, tc = _part(ws, m, s["current"], scope, top)
    hist = []
    for w, b in s.get("history_pairs") or []:
        try:
            pb, _ = _part(ws, m, b, scope, top)
            pc, _ = _part(ws, m, w, scope, top)
            g = _change(ws, m, pb, pc)
            if g is not None and math.isfinite(g):
                hist.append(g)
        except (ValueError, ZeroDivisionError):
            continue
    usual = statistics.median(hist) if len(hist) >= 3 else None
    scale = 1.4826 * statistics.median(abs(x - usual) for x in hist) if usual is not None else None
    rc_ = _change(ws, m, rb, rc)
    verdict = None
    if usual is not None and scale and rc_ is not None:
        # same bar a group's own change has to clear to count (segment_z_min_when_unusual)
        z = (rc_ - usual) / scale
        lim = param(ws, "segment_z_min_when_unusual")
        verdict = "as_usual" if abs(z) < lim else "better" if z > 0 else "worse"
    return {"scope": scope, "rest_base": rb, "rest_cur": rc, "rest_change": rc_, "rest_verdict": verdict,
            "rest_usual_change": usual, "rest_usual_scale": scale, "rest_history_n": len(hist),
            "top_base": tb, "top_cur": tc, "top_change": _change(ws, m, tb, tc),
            "kind": "rate_difference" if _ratio(ws, m) else "growth"}


# ---------- when it started ----------

def _series_value(ws, s, slot, day):
    """One day's value of what moved in the slot: an amount for amounts; for a ratio slot led by mix, the group's
    weight in its parent; led by rate, the group's own rate."""
    m = s["metric"]
    w = (day, day)
    if not _ratio(ws, m):
        return ws.total(m, w, slot_filters(slot))
    mm = ws.metrics[m]
    if slot.get("dominant_term") == "structure":
        d_all = ws.total(mm["denominator"], w, parent_filters(slot))
        return ws.total(mm["denominator"], w, slot_filters(slot)) / d_all if d_all else None
    v = ws.total(m, w, slot_filters(slot))
    return v if math.isfinite(v) else None


def onset(ws, s, slot, weeks=None):
    """The day the slot's year-on-year gap shifted, by a single mean-shift change point (least squares).

    Series: day by day, the slot's value minus its value on the paired base day, over the last `weeks` weeks up to
    the end of the current window. The split minimising the within-segment sum of squares is the maximum-likelihood
    single change point for a shift in mean under normal errors. Source: D. V. Hinkley (1970), "Inference about the
    change-point in a sequence of random variables", Biometrika 57(1); the binary-segmentation use of it in
    R. Killick, P. Fearnhead & I. A. Eckley (2012), JASA 107(500)."""
    weeks = weeks or int(param(ws, "onset_lookback_weeks"))
    shift = s["current"][0] - s["base"][0]
    end = s["current"][1]
    start = end - (7 * weeks - 1) * DAY
    xs, ds = [], []
    for day in days((start, end)):
        a, b = _series_value(ws, s, slot, day), _series_value(ws, s, slot, day - shift)
        if a is None or b is None:
            continue
        xs.append(a - b)
        ds.append(day)
    n = len(xs)
    if n < 14:
        return None
    best = None
    for k in range(7, n - 2):
        L, R = xs[:k], xs[k:]
        ml, mr = statistics.fmean(L), statistics.fmean(R)
        sse = math.fsum((x - ml) ** 2 for x in L) + math.fsum((x - mr) ** 2 for x in R)
        if best is None or sse < best[0]:
            best = (sse, k, ml, mr)
    _, k, ml, mr = best
    sd = math.sqrt(best[0] / max(n - 2, 1))
    size = (mr - ml) / sd if sd else None
    found = size is not None and abs(size) >= param(ws, "onset_min_shift_sd")
    out = {"method": "single_mean_shift_least_squares", "series": "slot_minus_paired_base_day",
           "lookback_days": n, "start": ds[k].isoformat() if found else None, "candidate": ds[k].isoformat(),
           "mean_before": ml, "mean_after": mr, "shift_in_sd": size, "found": found,
           "daily": [{"day": d.isoformat(), "gap": x} for d, x in zip(ds, xs)]}
    events = []
    for c in slot.get("citations", []):
        e = next((x for x in ws.world.get("events", []) if x["id"] == c["id"]), None)
        if e and e.get("start") and found:
            gap = (dt.date.fromisoformat(str(e["start"])) - ds[k]).days
            events.append({"event": e["id"], "event_start": str(e["start"]), "days_from_onset": gap})
    out["events"] = events
    return out


def _weight(ws, m, w, slot):
    mm = ws.metrics[m]
    d = ws.total(mm["denominator"], w, parent_filters(slot))
    return ws.total(mm["denominator"], w, slot_filters(slot)) / d if d else None


def recent_weeks(ws, s, slot, n=4):
    """Week by week for the last n weeks ending with the current window (same base rule): the whole number's change
    and the slot's. For a ratio slot led by mix, the slot's change is its weight's change (what moved), not its rate."""
    m = s["metric"]
    f = slot_filters(slot)
    shift = s["current"][0] - s["base"][0]
    mix = _ratio(ws, m) and slot.get("dominant_term") == "structure"
    out = []
    for i in range(n - 1, -1, -1):
        w = (s["current"][0] - 7 * i * DAY, s["current"][1] - 7 * i * DAY)
        b = (w[0] - shift, w[1] - shift)
        try:
            row = {"window": [w[0].isoformat(), w[1].isoformat()],
                   "whole_change": _change(ws, m, ws.total(m, b, s["filters"]), ws.total(m, w, s["filters"]))}
            if mix:
                wb, wc = _weight(ws, m, b, slot), _weight(ws, m, w, slot)
                row.update(measure="weight", base=wb, current=wc, change=(wc - wb) if wb is not None and wc is not None else None)
            else:
                row.update(measure="value", change=_change(ws, m, ws.total(m, b, f), ws.total(m, w, f)))
            out.append(row)
        except (ValueError, ZeroDivisionError):
            continue
    return out


# ---------- the whole story ----------

def _value_field(r):
    return {"additive": "delta", "divisive": "total"}.get(r["operator"], "total" if "sides" in r["operator"] else "change")


def _total_of(r):
    return r.get({"additive": "total_delta", "divisive": "rate_delta"}.get(r["operator"],
                 "gap" if "sides" in r["operator"] else "growth_change"))


def _rebound(s) -> dict | None:
    """When the base window itself moved outside its usual range in the opposite direction of this period,
    the current move looks like a rebound.

    Decision (maintainer): only for period-over-period (`base: pop`, or an explicit base that resolves to a
    pop rule). Under yoy, each history entry is a year-on-year change, so "the base window's own change"
    is not defined the same way and rebound is not emitted.
    """
    q = s.get("qualify") or {}
    how = s.get("config", {}).get("base", "yoy")
    kind = s.get("history_kind") or (q.get("history_basis") or {}).get("kind") or ""
    yoy_rules = {"same_weekdays_364_days", "calendar_month_last_year"}
    if how == "yoy" or kind in yoy_rules:
        return None
    # Match the base window in history (never assume history[0]).
    base = [str(x) for x in s["base"]]
    row = next((h for h in q.get("history") or [] if list(h.get("window") or []) == base), None)
    if row is None or row.get("change") is None:
        return None
    usual, cur = q.get("usual_range"), q.get("current_change")
    if usual is None or cur is None:
        return None
    lo, hi = usual
    bc = float(row["change"])
    if not (bc < lo or bc > hi) or bc * cur >= 0:
        return None
    prior_level = current_vs_prior = None
    total_base, total_cur = q.get("total_base"), q.get("total_cur")
    if total_base is not None and bc != -1:
        prior_level = total_base / (1 + bc)
        if total_cur is not None:
            current_vs_prior = total_cur - prior_level
    return {"base_window": list(row["window"]), "base_change": bc, "prior_level": prior_level,
            "current_vs_prior": current_vs_prior, "prior_window": list(row.get("base") or [])}


def _is_structure_dim(ws, s, dim) -> bool:
    from . import structure_cause
    return bool(dim) and structure_cause.dimension_comes_from_metric(ws, s.get("metric"), dim)


def strip_structure_path(ws, s, path) -> list:
    """Drop metric-derived structure steps from a displayed cause path."""
    return [(d, v) for d, v in (path or []) if not _is_structure_dim(ws, s, d)]


def _cut_judgment(ws, cut):
    from . import explanation_cells
    op = (cut.get("result") or {}).get("operator")
    if op not in ("additive", "divisive"):
        return None
    return explanation_cells.judge_cut(cut["result"], ws, dimension=cut.get("dimension"))


def _cut_stop_forbids_naming(cut) -> bool:
    """Breakdown stopped this cut, so the report must not name its top group as a cause."""
    then = ((cut.get("decision") or {}).get("then") or {})
    return then.get("action") == "stop"


def _cut_sample_too_small(ws, cut) -> bool:
    n = (cut.get("gate") or {}).get("top1_n")
    if n is None:
        return False
    try:
        return float(n) < float(param(ws, "segment_min_n"))
    except (TypeError, ValueError):
        return False


def _leaf_backs_finding(ws, s, cut, judgment) -> bool:
    """True when an eligible non-structure leaf slot names this cut's finding."""
    dim = cut.get("dimension")
    key = ((judgment.get("main") or {}).get("cell") or {}).get("key")
    if not dim or key is None:
        return False
    leaves = [sl for sl in (s.get("slots") or []) if sl.get("leaf", True)]
    if not leaves:
        return False
    slots_by_id = {sl.get("id"): sl for sl in (s.get("slots") or []) if sl.get("id")}
    for sl in leaves:
        if _is_structure_dim(ws, s, sl.get("dimension")):
            continue
        if sl.get("dimension") == dim and sl.get("value") == key:
            return True
        if any(d == dim and v == key for d, v in (sl.get("path") or [])):
            return True
        for sid in sl.get("merged_from") or []:
            src = slots_by_id.get(sid) or {}
            if src.get("dimension") == dim and src.get("value") == key:
                return True
    return False


def _finding_may_be_named(ws, s, cut, judgment, *, require_leaf: bool) -> bool:
    if not cut or not judgment:
        return False
    if _cut_stop_forbids_naming(cut) or _cut_sample_too_small(ws, cut):
        return False
    if require_leaf and (s.get("slots") or []) and not _leaf_backs_finding(ws, s, cut, judgment):
        return False
    return True


def _non_structure_finding(ws, s):
    """A sibling or later cut whose dimension is not structure and that cleared the three gates.

    A cut whose stop decision forbids naming a winner, whose top group is under the
    sample threshold, or that is not backed by an eligible non-structure leaf slot
    is not promoted into narrative.main.
    """
    scope_dims = set(s.get("question_scope") or {})
    best = None
    for cut in s.get("cuts") or []:
        dim = cut.get("dimension")
        if not dim or dim in scope_dims or cut.get("role") == "cross_check":
            continue
        if _is_structure_dim(ws, s, dim):
            continue
        judgment = _cut_judgment(ws, cut)
        if not judgment or judgment.get("kind") != "findings" or not judgment.get("main"):
            continue
        if not _finding_may_be_named(ws, s, cut, judgment, require_leaf=True):
            continue
        contrib = ((judgment["main"].get("cell") or {}).get("contribution") or 0.0)
        if best is None or contrib > best[0]:
            best = (contrib, cut, judgment)
    return None if best is None else best[1:]


def _structure_cuts(ws, s) -> list:
    scope_dims = set(s.get("question_scope") or {})
    out = []
    for cut in s.get("cuts") or []:
        dim = cut.get("dimension")
        if dim and dim not in scope_dims and _is_structure_dim(ws, s, dim):
            out.append(cut)
    return out


def _set_main_from_finding(out, cut, judgment, path=None):
    cell = judgment["main"]["cell"]
    out["main"] = {
        "dimension": cut["dimension"], "key": cell["key"],
        "value": cell.get("value"), "status": "finding",
        "path": list(path or []),
        "gates": judgment["main"].get("gates"),
    }
    out["explanation"] = judgment
    out["distribution"] = judgment.get("distribution")
    out["residual"] = judgment.get("residual")
    out["general_change"] = False
    out["structure_only"] = False


def _judgment_with_ongoing(ws, result, dimension, judgment):
    """Use the ongoing findings when a structure split hid them inside a general change.

    The full-cut ``judge_cut`` result is kept whenever it is already findings, or
    the tail is too small to split off.
    """
    from .explanation_cells import ongoing_findings

    if (result or {}).get("operator") != "additive" or judgment.get("kind") != "general_change":
        return judgment
    return ongoing_findings(ws, result, dimension) or judgment


def _filters_narrower(inner: dict, outer: dict) -> bool:
    """True when ``inner`` keeps every filter of ``outer`` and adds one."""
    if len(inner) <= len(outer):
        return False
    return all(inner.get(name) == value for name, value in outer.items())


def _structural_groups(s) -> list[dict]:
    """Exit and entrant groups the structure split took out of this run's cuts.

    The same keys on a coarser cut and a finer cut are one group. The finer cut
    is the one kept.
    """
    from .explanation_cells import structure_split

    found = []
    for cut in s.get("cuts") or []:
        if cut.get("role") == "combination":
            continue
        split = structure_split(cut.get("result") or {})
        if split is None:
            continue
        filters = dict(cut.get("filters") or {})
        for group in split["groups"]:
            found.append({**group, "dimension": cut.get("dimension"), "filters": filters})
    kept = []
    for group in found:
        ident = (group.get("kind"), frozenset(group.get("keys") or []))
        match = next((i for i, prev in enumerate(kept)
                      if (prev.get("kind"), frozenset(prev.get("keys") or [])) == ident), None)
        if match is None:
            kept.append(group)
            continue
        prev = kept[match]
        if _filters_narrower(group.get("filters") or {}, prev.get("filters") or {}):
            kept[match] = group
    return kept


def _cut_named_by_structure(ws, cut) -> bool:
    """True when this cut's ongoing values are findings, or it holds a main or secondary landing."""
    from .explanation_cells import judge_cut, ongoing_findings

    blobs = []
    if cut.get("role") == "combination":
        blobs.append(cut)
    nested = cut.get("combination")
    if isinstance(nested, dict):
        blobs.append(nested)
    blobs.extend(x for x in (cut.get("combinations") or []) if isinstance(x, dict))
    for blob in blobs:
        if (blob.get("landing") or {}).get("from") in ("main", "secondary"):
            return True
    result = cut.get("result") or {}
    if result.get("operator") != "additive":
        return False
    judged = judge_cut(result, ws, dimension=cut.get("dimension"))
    if judged.get("kind") != "general_change":
        return False
    return ongoing_findings(ws, result, cut.get("dimension")) is not None


def build(ws, s) -> dict:
    from . import explanation_cells

    out = {"main": None, "secondary": None, "offsets": [], "ruled_out": [], "rest": None, "onset": None,
           "recent_weeks": [], "estimate_notes": [], "rebound": None,
           "general_change": False, "explanation": None, "distribution": None, "residual": None,
           "decomposition_sentence": None, "residual_concentrated_note": False,
           "structure_only": False, "structure_dimension": None,
           "combinations": [], "structural_groups": []}
    q = s["qualify"]
    out["rebound"] = _rebound(s)
    if q.get("own_part_usual") is not None:
        out["market"] = {"plain_own_part": q.get("own_part"), "usual_gap": q["usual_gap"], "expected_growth": q["expected_growth"],
                         "expected_part": q["expected_part"], "own_part": q["own_part_usual"], "is_estimate": True}
        out["estimate_notes"].append("market_usual_gap")
    scope_dims = set(s.get("question_scope") or {})
    first = next((c for c in s["cuts"] if c.get("role") in ("layer", "each", None)
                  and c.get("dimension") not in scope_dims), None)
    judgment = None
    if first and first.get("result", {}).get("operator") in ("additive", "divisive"):
        judgment = explanation_cells.judge_cut(first["result"], ws, dimension=first["dimension"])
        judgment = _judgment_with_ongoing(ws, first["result"], first["dimension"], judgment)
        out["explanation"] = judgment
        out["distribution"] = judgment.get("distribution")
        out["residual"] = judgment.get("residual")
        r = first["result"]
        vf, tot = _value_field(r), _total_of(r)
        segs = sorted(r["segments"], key=lambda x: abs(x[vf]), reverse=True)
        sign = 1 if (tot or 0) >= 0 else -1
        out["offsets"] = [{"dimension": first["dimension"], "key": x["key"], "value": x[vf]} for x in segs
                          if x[vf] * sign < 0 and abs(x[vf]) > 0.05 * abs(tot or 1)][:3]
        # Drop boilerplate main/secondary pairing. Only cells that pass the three gates are findings.
        out["secondary"] = None
        first_is_structure = _is_structure_dim(ws, s, first["dimension"])
        if first_is_structure:
            # Structure is never a main cause, and a structure-only general_change must not
            # wipe a sibling non-structure finding that already cleared the three gates.
            out["structure_dimension"] = first["dimension"]
        elif judgment.get("kind") == "general_change":
            out["general_change"] = True
            out["main"] = None
        elif judgment.get("kind") == "findings" and judgment.get("main"):
            f0 = judgment["main"]
            out["main"] = {
                "dimension": first["dimension"], "key": f0["cell"]["key"],
                "value": f0["cell"].get("value"), "status": "finding", "path": [],
                "gates": f0.get("gates"),
            }
    sl = leaf(s)
    if sl and sl.get("dimension") not in scope_dims:
        cut = s["cuts"][sl["cut"]]
        row = next((x for x in cut["result"]["segments"] if x["key"] == sl["value"]), {})
        vf = _value_field(cut["result"])
        # Always judge the leaf's own cut — do not compare leaf keys against a parent cut's findings.
        # Three-gate judgment applies to additive/divisive cells; other operators (e.g. second-order
        # sides) keep the leaf as the narrative focus without inventing a general_change wipe.
        cell_ok = False
        leaf_judgment = None
        op = (cut.get("result") or {}).get("operator")
        adopted = False
        if op in ("additive", "divisive"):
            leaf_judgment = explanation_cells.judge_cut(cut["result"], ws, dimension=sl["dimension"])
            if leaf_judgment.get("kind") == "general_change" and op == "additive":
                ongoing = _judgment_with_ongoing(ws, cut["result"], sl["dimension"], leaf_judgment)
                if ongoing is not leaf_judgment and any(
                        f["cell"].get("key") == sl["value"] for f in ongoing.get("findings") or []):
                    leaf_judgment = ongoing
                    adopted = True
            cell_ok = any(f["cell"].get("key") == sl["value"] for f in leaf_judgment.get("findings") or [])
        else:
            cell_ok = True
        leaf_is_structure = _is_structure_dim(ws, s, sl["dimension"])
        # A metric-derived structure leaf is never the main cause. A non-structure
        # leaf may replace a general-change ruling only when ongoing findings adopted it.
        if cell_ok and not leaf_is_structure and (not out["general_change"] or adopted):
            out["main"] = {"slot": sl["id"], "dimension": sl["dimension"], "key": sl["value"],
                           "path": strip_structure_path(ws, s, sl["path"]),
                           "value": row.get(vf), "term": sl.get("dominant_term"), "status": sl["status"]}
            out["general_change"] = False
            out["structure_only"] = False
            out["explanation"] = leaf_judgment or out.get("explanation")
            if leaf_judgment:
                out["distribution"] = leaf_judgment.get("distribution")
                out["residual"] = leaf_judgment.get("residual")
            if s["order"] == "first":
                out["rest"] = rest_of_total(ws, s, sl)
                out["onset"] = onset(ws, s, sl)
                out["recent_weeks"] = recent_weeks(ws, s, sl)
            for c in sl.get("citations") or []:
                if c.get("explains") and c["explains"] != "change":
                    out["ruled_out"].append({"kind": "record_cannot_explain", "id": c["id"], "why": c["explains"]})
                elif c.get("external") and c["checks"]["status"] != "supported":
                    out["ruled_out"].append({"kind": "outside_event_not_proven", "id": c["id"], "why": c["checks"]["status"]})
        elif cell_ok and leaf_is_structure:
            # Structure dim cleared the gates: keep distribution, never elevate to main cause.
            out["explanation"] = leaf_judgment or out.get("explanation")
            if leaf_judgment:
                out["distribution"] = leaf_judgment.get("distribution")
                out["residual"] = leaf_judgment.get("residual")
            out["secondary"] = None
            out["structure_dimension"] = sl["dimension"]
        elif out.get("main") and not out.get("general_change"):
            # Parent cut already cleared the three gates; leaf did not. Keep the parent finding —
            # do not invent a deeper main cause, and do not wipe a valid parent finding.
            out["secondary"] = None
        else:
            sibling = _non_structure_finding(ws, s)
            if sibling:
                cut_s, judgment_s = sibling
                _set_main_from_finding(out, cut_s, judgment_s)
            elif _structure_cuts(ws, s) and not any(
                    c.get("dimension") and c.get("dimension") not in scope_dims
                    and not _is_structure_dim(ws, s, c.get("dimension"))
                    and c.get("role") != "cross_check"
                    for c in s.get("cuts") or []):
                # Only metric-derived structure cuts: not a general-change wipe.
                out["general_change"] = False
                out["main"] = None
                out["secondary"] = None
                out["structure_only"] = True
                if not out.get("structure_dimension"):
                    out["structure_dimension"] = _structure_cuts(ws, s)[0]["dimension"]
            else:
                # No parent finding and leaf failed → general change (distribution/residual already set).
                out["general_change"] = True
                out["main"] = None
                out["secondary"] = None
                if leaf_judgment and leaf_judgment.get("kind") == "general_change":
                    out["explanation"] = leaf_judgment
                    out["distribution"] = leaf_judgment.get("distribution")
                    out["residual"] = leaf_judgment.get("residual")
    elif not out.get("main"):
        sibling = _non_structure_finding(ws, s)
        if sibling:
            cut_s, judgment_s = sibling
            _set_main_from_finding(out, cut_s, judgment_s)
        elif _structure_cuts(ws, s) and all(
                _is_structure_dim(ws, s, c.get("dimension"))
                for c in s.get("cuts") or []
                if c.get("dimension") and c.get("dimension") not in scope_dims
                and c.get("role") != "cross_check"):
            out["general_change"] = False
            out["structure_only"] = True
            out["structure_dimension"] = out.get("structure_dimension") or _structure_cuts(ws, s)[0]["dimension"]
    if out.get("main") and out["main"].get("path"):
        out["main"]["path"] = strip_structure_path(ws, s, out["main"]["path"])
    if not out.get("main") and _structure_cuts(ws, s) and not any(
            c.get("dimension") and c.get("dimension") not in scope_dims
            and not _is_structure_dim(ws, s, c.get("dimension"))
            and c.get("role") != "cross_check"
            for c in s.get("cuts") or []):
        out["structure_only"] = True
        out["general_change"] = False
        out["structure_dimension"] = out.get("structure_dimension") or _structure_cuts(ws, s)[0]["dimension"]
    elif out.get("main"):
        out["structure_only"] = False
    if out.get("market") and out["market"]["own_part"] is not None:
        d = q["total_cur"] - q["total_base"]
        if d and abs(out["market"]["expected_part"]) < abs(d):
            out["ruled_out"].append({"kind": "market", "why": "market_explains_little", "expected_part": out["market"]["expected_part"]})
    for c in s["cuts"]:
        if c.get("dimension") in scope_dims:
            continue
        if c.get("role") == "layer" and c["decision"]["then"].get("action") == "stop" and c is not first \
                and not _cut_named_by_structure(ws, c):
            out["ruled_out"].append({"kind": "cut_spread", "dimension": c["dimension"], "filters": c["filters"],
                                     "why": c["decision"]["then"].get("reason")})
    if first and first["decision"]["then"].get("action") == "stop" and not _cut_named_by_structure(ws, first):
        out["ruled_out"].append({"kind": "cut_spread", "dimension": first["dimension"], "filters": first["filters"],
                                 "why": first["decision"]["then"].get("reason")})
    # Read combination landings already recorded on cuts; do not re-judge concentration.
    out["combinations"] = _recorded_combinations(s)
    out["structural_groups"] = _structural_groups(s)
    return out


def _recorded_combinations(s) -> list[dict]:
    """Copy landing and shares already stored on cuts. Do not judge them again.

    The same cell written with the dimensions swapped is one record.
    """
    found = []
    seen = set()

    def add(landing, shares, filters=None):
        if not isinstance(landing, dict) or not isinstance(shares, dict):
            return
        kept_filters = dict(filters or {})
        key = (frozenset(zip(landing.get("dimensions") or [], landing.get("values") or [])),
               frozenset(kept_filters.items()))
        if not key[0] or key in seen:
            return
        seen.add(key)
        found.append({"landing": landing, "shares": shares, "filters": kept_filters})

    for cut in s.get("cuts") or []:
        if cut.get("role") == "combination":
            add(cut.get("landing"), cut.get("shares"), cut.get("filters"))
        nested = cut.get("combination")
        if isinstance(nested, dict):
            add(nested.get("landing"), nested.get("shares"), nested.get("filters") or cut.get("filters"))
        for extra in cut.get("combinations") or []:
            if isinstance(extra, dict):
                add(extra.get("landing"), extra.get("shares"), extra.get("filters") or cut.get("filters"))
    return found


def _dims_for_waterfall(ws, s) -> list[str]:
    """Dimensions actually cut this run (never question-scope filters; never uncut candidates).

    Key-member steps may only come from dimensions present in `s["cuts"]`. When nothing was
    cut, return empty so the caller can skip the main chart rather than invent a distribution.
    """
    scope_dims = set(s.get("question_scope") or {})
    dims: list[str] = []
    for c in s.get("cuts") or []:
        d = c.get("dimension")
        if not d or d in scope_dims or d in dims:
            continue
        op = (c.get("result") or {}).get("operator")
        if op is not None and op not in ("additive", "divisive"):
            continue
        dims.append(d)
    return dims


def _analysis_cut_for_main(s, dims_for_compare: list[str]) -> dict | None:
    """The already-computed analysis cut used when no key member passed the three gates."""
    scope_dims = set(s.get("question_scope") or {})
    prefer = dims_for_compare[0] if dims_for_compare else None
    for c in s.get("cuts") or []:
        if c.get("dimension") in scope_dims:
            continue
        if c.get("role") not in ("layer", "each", None):
            continue
        if (c.get("result") or {}).get("operator") not in ("additive", "divisive"):
            continue
        if prefer is None or c.get("dimension") == prefer:
            return c
    return None


def charts(ws, s) -> dict:
    """Outward P2 charts: one cross-dimension waterfall (+ residual), details per dimension, daily.

    Key members are selected by the existing three-gate logic; the chart only places them
    with exclusive allocation. When none pass, the main chart still decomposes via the
    analysis cut (general-change distribution) — Residual is never the whole net change.
    Per-dimension waterfalls belong in details only.
    """
    from . import waterfall as wf_mod
    from .defaults import param

    out = {}
    m, q = s["metric"], s["qualify"]
    keep = int(param(ws, "waterfall_top_enums"))
    dims_for_compare = _dims_for_waterfall(ws, s)
    filt = s.get("filters") or {}
    unit = ws.metrics[m].get("unit")
    narr = s.get("narrative") if isinstance(s.get("narrative"), dict) else None
    from . import search as search_mod

    def _set_sentence(payload: dict) -> None:
        if narr is not None:
            narr["decomposition_sentence"] = payload

    # Main conclusion: key members across dimensions + residual; or analysis-cut distribution.
    if not dims_for_compare:
        # Default route made no cut — do not invent a distribution or the forbidden residual sentence.
        _set_sentence(wf_mod.sentence_no_cut())
        out["waterfall_skip"] = {"reason": "no_cut"}
    elif search_mod.is_ratio(ws, m) and not wf_mod.ratio_parts_additive(ws, m):
        _set_sentence(wf_mod.sentence_non_additive_ratio())
        out["waterfall_skip"] = {"reason": "non_additive_ratio_parts"}
    else:
        key_members = wf_mod.collect_key_members(
            ws, m, s["base"], s["current"], filt, dims_for_compare)
        net = float(q.get("total_cur", 0) - q.get("total_base", 0))
        base_v = float(q.get("total_base", 0))
        cur_v = float(q.get("total_cur", 0))
        if key_members:
            main = wf_mod.cross_dimension_waterfall(
                ws, m, s["base"], s["current"], filt, key_members, net_change=net)
        else:
            # Empty key-member set: do not append Residual = 100% of net. Use the analysis cut.
            cut = _analysis_cut_for_main(s, dims_for_compare)
            if cut is not None:
                main = wf_mod.analysis_cut_waterfall(
                    cut["result"], dimension=cut["dimension"], keep=keep,
                    filters=filt, net_change=net, base=base_v, current=cur_v, unit=unit)
            else:
                # No usable cut result — last resort exclusive allocation (should be rare).
                main = wf_mod.cross_dimension_waterfall(
                    ws, m, s["base"], s["current"], filt, key_members, net_change=net)
        main["base_window"] = [str(x) for x in s["base"]]
        main["current_window"] = [str(x) for x in s["current"]]
        main["unit"] = unit
        # Optional note when residual itself is concentrated — never promote into a key member.
        res_step = next((st for st in main["steps"] if st.get("residual")), None)
        if res_step and abs(float(res_step.get("share_of_net") or 0.0)) >= 0.5 and key_members:
            main["residual_concentrated_note"] = True
        out["waterfall"] = main
        # Details only: one waterfall per dimension (legacy key kept as alias of details).
        details = wf_mod.waterfalls_for_dimensions(
            ws, m, s["base"], s["current"], filt, dims_for_compare, keep=keep)
        for wf in details:
            wf["base_window"] = [str(x) for x in s["base"]]
            wf["current_window"] = [str(x) for x in s["current"]]
            wf["unit"] = unit
        out["waterfall_details"] = details
        out["waterfalls"] = details  # alias: callers that listed compare dims now get details
        # P5 cites this sentence; build it from the same main chart (do not re-judge members).
        if narr is not None:
            # The narrative already decided whether the cut is a general change.
            # A chart that still shows the full distribution does not put that
            # sentence back once ongoing values were adopted as findings.
            general = bool(narr.get("general_change"))
            # Human labels only — never leave raw dimension=key codes for the visitor page.
            from .explain import World
            from .report import seg_label
            world = World(ws)
            labels_en, labels_zh = {}, {}
            for st in main.get("steps") or []:
                if st.get("residual") or st.get("dimension") is None or st.get("label_key") is None:
                    continue
                mid = wf_mod._member_id(st["dimension"], st["label_key"])
                labels_en[mid] = seg_label(ws, world, st["dimension"], st["label_key"], "en")
                labels_zh[mid] = seg_label(ws, world, st["dimension"], st["label_key"], "zh")
            for b in main.get("blocks") or []:
                if b.get("residual") or b.get("dimension") is None or b.get("key") is None:
                    continue
                mid = wf_mod._member_id(b["dimension"], b["key"])
                if mid not in labels_en:
                    labels_en[mid] = seg_label(ws, world, b["dimension"], b["key"], "en")
                    labels_zh[mid] = seg_label(ws, world, b["dimension"], b["key"], "zh")
            narr["decomposition_sentence"] = wf_mod.decomposition_sentence_payload(
                main, labels_en=labels_en, labels_zh=labels_zh, general_change=general)
            if main.get("residual_concentrated_note"):
                narr["residual_concentrated_note"] = True
    cd, bd = days(s["current"]), days(s["base"])
    if len(cd) == len(bd) and len(cd) <= 92:
        def val(d):
            v = ws.total(m, (d, d), s["filters"])
            return v if math.isfinite(v) else None
        out["daily"] = {"unit": unit,
                        "current": [{"day": d.isoformat(), "value": val(d)} for d in cd],
                        "base": [{"day": d.isoformat(), "value": val(d)} for d in bd],
                        "excluded_days": sorted(s.get("excluded_days") or [])}
    out["range"] = {"current_change": q.get("current_change"), "usual_range": q.get("usual_range"),
                    "unusual_below": q.get("unusual_below"), "unusual_above": q.get("unusual_above"),
                    "history": q.get("history", [])}
    return out
