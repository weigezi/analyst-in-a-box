"""P2 route for an explored workspace: the E2 network is a route, not a boundary.

Precedence when choosing the next cut:
  1. an order the user stated (config dimensions, or a confirmed priority order) — unchanged
  2. a route when the workspace has families — data quality, then formula factors, then
     ratios, then drill by family order (confirmed, else the industry pack, else the default)
  3. pure score when there are no families

`other` and `filter_only` are not drilled. A family is skipped when the best out-of-family
score is at least twice the best in-family score. Outside-network columns are scanned after
the route, on explored runs only, and never become the headline.
"""

from __future__ import annotations

FAMILY_SKIP_RATIO = 2.0
MAX_DIM_VALUES = 50


def has_families(ws) -> bool:
    fams = ws.model.get("families")
    return isinstance(fams, dict) and len(fams) > 0


def explored(ws) -> bool:
    from .card import workspace_explored
    return workspace_explored(ws)


def family_of(ws, dim: str) -> str | None:
    meta = (ws.model.get("dimension_fields") or {}).get(dim)
    if isinstance(meta, dict) and meta.get("family"):
        return str(meta["family"])
    for fid, fam in (ws.model.get("families") or {}).items():
        if isinstance(fam, dict) and dim in (fam.get("columns") or []):
            return str(fid)
    return None


def family_use(ws, fid: str | None) -> str | None:
    if not fid:
        return None
    fam = (ws.model.get("families") or {}).get(fid) or {}
    use = fam.get("use")
    return str(use) if use else None


def reach_of(ws, dim: str) -> str:
    """in_network, outside_network, or unsupported (not a single network column)."""
    if not isinstance(dim, str):
        return "unsupported"
    if not has_families(ws):
        return "in_network"
    fid = family_of(ws, dim)
    if fid is None or fid == "other":
        return "outside_network"
    if family_use(ws, fid) == "filter_only":
        return "outside_network"
    return "in_network"


def based_on_inferred(ws, dim: str) -> bool:
    """True when this dimension's definition was not confirmed by the user."""
    meta = (ws.model.get("dimension_fields") or {}).get(dim)
    if not isinstance(meta, dict):
        fid = family_of(ws, dim)
        fam = (ws.model.get("families") or {}).get(fid) if fid else None
        meta = fam if isinstance(fam, dict) else {}
    src = meta.get("source") if isinstance(meta.get("source"), dict) else {}
    kind = src.get("kind")
    status = meta.get("status")
    if status == "confirmed" and kind in ("user", "formula", "system_record", "data"):
        return False
    return True


def is_drillable(ws, dim: str, layer: int) -> bool:
    if reach_of(ws, dim) != "in_network":
        return False
    use = family_use(ws, family_of(ws, dim)) or "drill"
    if use == "filter_only":
        return False
    if use == "first_cut" and layer > 0:
        return False
    return True


def _hierarchy_peers(ws, dim: str) -> set[str]:
    """Other dimensions on the same parent-child hierarchy as ``dim``.

    A family stores that hierarchy as ``[parent, child]`` pairs. Walking either
    way, every dimension that meets ``dim`` through those pairs is one drill,
    not a cross. A dimension with no such pair stays free to cross, including
    one that shares the family.
    """
    adjacent: dict[str, set[str]] = {}
    for fam in (ws.model.get("families") or {}).values():
        if not isinstance(fam, dict):
            continue
        for edge in fam.get("hierarchy") or []:
            if not isinstance(edge, (list, tuple)) or len(edge) != 2:
                continue
            parent, child = edge
            if not isinstance(parent, str) or not isinstance(child, str) or parent == child:
                continue
            adjacent.setdefault(parent, set()).add(child)
            adjacent.setdefault(child, set()).add(parent)
    if dim not in adjacent:
        return set()
    seen: set[str] = set()
    stack = [dim]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(adjacent.get(cur, ()))
    seen.discard(dim)
    return seen


def combination_dimensions(ws, metric: str, block_dim: str, scope_filters: dict) -> list[str]:
    """Dimensions that can still be cut once inside one block.

    Removed: the dimension that already limits the block, dimensions used up by the
    question scope, dimensions on the same parent-child hierarchy (that drill is not
    a cross), families whose use is filter_only, and families that may only be the
    first cut. Every remaining dimension is returned. Route order, name order,
    and explanatory power do not drop any of them.
    """
    used = set(scope_filters or {})
    used.add(block_dim)
    peers = _hierarchy_peers(ws, block_dim)
    out = []
    for dim in sorted(ws.metric_dimensions(metric)):
        if dim in used or dim in peers or not is_drillable(ws, dim, 1):
            continue
        out.append(dim)
    return out


def family_order_and_source(ws) -> tuple[list[str], str]:
    """Confirmed order, else the selected industry pack, else the default pack order."""
    model = ws.model
    fo = model.get("family_order")
    if isinstance(fo, dict) and fo.get("status") == "confirmed" and fo.get("order"):
        return [str(x) for x in fo["order"]], "confirmed"
    exp = model.get("exploration") or {}
    if isinstance(exp, dict) and exp.get("family_order_status") == "confirmed" and exp.get("family_order"):
        return [str(x) for x in exp["family_order"]], "confirmed"

    ind = model.get("industry") or {}
    selected = ind.get("selected")
    confirmed = ind.get("status") == "confirmed" or (ind.get("source") or {}).get("kind") == "user"
    if selected and confirmed:
        from .explore import PACK_SELECT_TO_ID, load_industry_packs
        packs = load_industry_packs()
        pid = PACK_SELECT_TO_ID.get(selected, selected)
        pack = packs.get(pid) or packs.get("generic") or {}
        if pack.get("family_order"):
            return [str(x) for x in pack["family_order"]], "industry_pack"

    from .explore import default_probe_order
    return [str(x) for x in default_probe_order()], "default"


def formula_factor_dimensions(ws, metric: str) -> set[str]:
    """Dimensions the route cuts before the ordinary family drill.

    A dimension is a formula factor when its field says so, or a decomposition names it
    for this metric. Shared identity dimensions are not inferred: that would swallow the drill.
    """
    allowed = ws.metric_dimensions(metric)
    out: list[str] = []
    for dim, meta in (ws.model.get("dimension_fields") or {}).items():
        if isinstance(meta, dict) and meta.get("formula_factor") and dim in allowed:
            out.append(dim)
    for dec in ws.model.get("decompositions") or []:
        if not isinstance(dec, dict):
            continue
        if dec.get("metric") and dec.get("metric") != metric:
            continue
        if dec.get("dimension") in allowed:
            out.append(dec["dimension"])
        for dim in dec.get("dimensions") or []:
            if dim in allowed:
                out.append(dim)
    return set(out)


def _col_index(ws, dim: str) -> int:
    fid = family_of(ws, dim)
    cols = ((ws.model.get("families") or {}).get(fid) or {}).get("columns") or []
    return cols.index(dim) if dim in cols else 999


def _fam_key(ws, dim: str, order: list[str]):
    fid = family_of(ws, dim) or ""
    pos = order.index(fid) if fid in order else len(order)
    return (pos, _col_index(ws, dim), dim)


def route_preference(ws, metric: str) -> list[str]:
    """Static route order: data quality, formula factors, then family order.

    Used for fixed mode, each mode, and the ratio-split dimension. Drill mode still
    re-scores each layer so a weak family can be skipped.
    """
    if not has_families(ws):
        return sorted(ws.metric_dimensions(metric))
    order, _ = family_order_and_source(ws)
    allowed = list(ws.metric_dimensions(metric))
    dq = [d for d in allowed if family_of(ws, d) == "data_quality" and is_drillable(ws, d, 0)]
    ff = formula_factor_dimensions(ws, metric)
    ff_dims = [d for d in allowed if d in ff and d not in dq and is_drillable(ws, d, 0)]
    rest = [d for d in allowed if d not in dq and d not in ff_dims and is_drillable(ws, d, 0)]
    return sorted(dq, key=lambda d: _fam_key(ws, d, order)) + \
        sorted(ff_dims, key=lambda d: _fam_key(ws, d, order)) + \
        sorted(rest, key=lambda d: _fam_key(ws, d, order))


def _score(cand: dict) -> float:
    try:
        return float(cand.get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _best(ws, dims: list[str], by_dim: dict) -> str:
    return min(dims, key=lambda d: (-_score(by_dim[d]), _col_index(ws, d), d))


def _walk_families(ws, dims: list[str], by_dim: dict) -> tuple[str | None, list[dict], bool]:
    """First family whose best member is not beaten by twice that score outside the family.

    The third value is true when every family was skipped and the choice fell back to the
    highest score.
    """
    order, _ = family_order_and_source(ws)
    fams = list(dict.fromkeys([*order, *sorted({family_of(ws, d) or "" for d in dims})]))
    skips = []
    for fid in fams:
        in_fam = [d for d in dims if (family_of(ws, d) or "") == fid]
        if not in_fam:
            continue
        out = [d for d in dims if (family_of(ws, d) or "") != fid]
        best_in = _best(ws, in_fam, by_dim)
        sin = _score(by_dim[best_in])
        if out:
            best_out = _best(ws, out, by_dim)
            sout = _score(by_dim[best_out])
            if sout >= FAMILY_SKIP_RATIO * sin and sout > sin:
                skips.append({
                    "family": fid,
                    "best_in": best_in,
                    "best_in_score": sin,
                    "best_out": best_out,
                    "best_out_score": sout,
                    "rule": "family_skip",
                    "ratio": FAMILY_SKIP_RATIO,
                })
                continue
        return best_in, skips, False
    if dims:
        return _best(ws, dims, by_dim), skips, True
    return None, skips, True


def pick_dimension(ws, s, left: list[str], layer: int, filters: dict):
    """Return (dimension, rule, candidates, family_skip notes)."""
    from . import search
    m = s["metric"]
    cands = [search.candidate(ws, m, d, s["base"], s["current"], filters) for d in left]
    by_dim = {c["dimension"]: c for c in cands}
    dq = [d for d in left if family_of(ws, d) == "data_quality"]
    if dq:
        return _best(ws, dq, by_dim), "data_quality", cands, []
    ff = [d for d in left if d in formula_factor_dimensions(ws, m)]
    if ff:
        dim, skips, fell_back = _walk_families(ws, ff, by_dim)
        return dim, "highest_score" if fell_back else "formula_factor", cands, skips
    dim, skips, fell_back = _walk_families(ws, left, by_dim)
    if fell_back:
        rule = "highest_score"
    else:
        rule = "ratio" if search.is_ratio(ws, m) else "family_route"
    return dim, rule, cands, skips


def route_drill(ws, s, depth: int, top_k: int, cut_fn) -> list:
    """Drill by the route. `cut_fn(dim, filters, path, cand, candidates, rule)` appends the cut."""
    m = s["metric"]
    filters, path = dict(s["filters"]), []
    for layer in range(depth):
        scope_dims = set((s.get("question_scope") or {}))
        left = [d for d in ws.metric_dimensions(m)
                if d not in filters and d not in scope_dims and is_drillable(ws, d, layer)]
        if not left:
            break
        dim, rule, cands, skips = pick_dimension(ws, s, left, layer, filters)
        for sk in skips:
            s["notes"].append({"family_skip": sk})
        if dim is None:
            break
        if layer == 0:
            s["notes"].append({"first_cut": {"dimension": dim, "rule": rule}})
        cand = next((c for c in cands if c["dimension"] == dim and "error" not in c), None)
        ranked = sorted((c for c in cands if "error" not in c), key=lambda c: c.get("score", -1), reverse=True)
        cut = cut_fn(dim, filters, path, cand, ranked[:top_k], rule)
        if cut is None or cut["decision"]["then"].get("action") != "drill":
            break
        key = cut["result"]["top1_key"]
        s["slots"].append({
            "id": "/".join(f"{d}={v}" for d, v in [*path, (dim, key)]),
            "dimension": dim, "value": key,
            "path": [list(p) for p in path], "filters": dict(filters),
            "cut": len(s["cuts"]) - 1, "extra": [],
        })
        filters[dim] = key
        path.append((dim, key))
    return path


def _primary_measure(ws, metric: str) -> tuple[str, dict]:
    m = ws.metrics[metric]
    if m.get("kind") == "ratio":
        m = ws.metrics[m["numerator"]]
    name = m["measure"]
    return name, ws.measures[name]


def _excluded_columns(ws, metric: str) -> set[str]:
    cols: set[str] = set()
    m = ws.metrics[metric]
    names = []
    if m.get("kind") == "ratio":
        names = [ws.metrics[m["numerator"]]["measure"], ws.metrics[m["denominator"]]["measure"]]
    else:
        names = [m["measure"]]
    for name in names:
        spec = ws.measures[name]
        if spec.get("column"):
            cols.add(spec["column"])
        if spec.get("date"):
            cols.add(spec["date"])
        key = (ws.sources.specs.get(spec["source"]) or {}).get("key")
        if isinstance(key, str):
            cols.add(key)
        elif isinstance(key, (list, tuple)):
            cols.update(key)
    time_cols = ((ws.model.get("families") or {}).get("time") or {}).get("columns") or []
    cols.update(time_cols)
    return cols


def _share_of_change(cand: dict):
    res = cand.get("_res") or {}
    top = cand.get("top1_key")
    for seg in res.get("segments") or []:
        if seg.get("key") == top and seg.get("share") is not None:
            return seg.get("share")
    return cand.get("top1_abs_share")


def _scan_outside(ws, s) -> None:
    """Every single cut-eligible column the route did not cut. Top 3 by |share of change|."""
    from . import search
    metric = s["metric"]
    cut_dims = {c.get("dimension") for c in s.get("cuts") or [] if isinstance(c.get("dimension"), str)}
    try:
        _name, spec = _primary_measure(ws, metric)
        frame = ws.sources.frame(spec["source"])
    except (KeyError, ValueError) as exc:
        raise RuntimeError(str(exc)) from exc
    excluded = _excluded_columns(ws, metric)
    columns, skipped = [], []
    scope_dims = set((s.get("question_scope") or s.get("filters") or {}))
    for dim in sorted(ws.metric_dimensions(metric)):
        if dim in cut_dims or reach_of(ws, dim) != "outside_network":
            continue
        if dim in scope_dims:
            skipped.append({"dimension": dim, "reason": "question_scope_filter"})
            continue
        col = (ws.dimensions.get(dim) or {}).get("column", dim)
        if isinstance(col, (list, tuple)):
            continue
        if dim in excluded or col in excluded or col not in frame.columns:
            skipped.append({"dimension": dim, "reason": "not_cut_eligible"})
            continue
        nunique = int(frame[col].dropna().nunique())
        from .assemble import dim_value_ok, has_landing
        if has_landing(ws.root):
            # Landing: no 0.95 id guess — only ≥2 values (keys/measures/dates already excluded upstream).
            if nunique < 2 or not dim_value_ok(frame[col], workspace=ws.root):
                skipped.append({"dimension": dim, "reason": "not_cut_eligible", "n_values": nunique})
                continue
        elif not (2 <= nunique <= MAX_DIM_VALUES):
            skipped.append({"dimension": dim, "reason": "not_cut_eligible", "n_values": nunique})
            continue
        cand = search.candidate(ws, metric, dim, s["base"], s["current"], s.get("filters") or {})
        if cand.get("error"):
            skipped.append({"dimension": dim, "reason": cand["error"], "reach": "unsupported", "rule": "outside_scan"})
            continue
        columns.append({
            "dimension": dim,
            "reach": "outside_network",
            "rule": "outside_scan",
            "based_on_inferred": based_on_inferred(ws, dim),
            "share_of_change": _share_of_change(cand),
            "surprise": cand.get("surprise"),
            "top1_key": cand.get("top1_key"),
            "top1_abs_share": cand.get("top1_abs_share"),
        })
    ranked = sorted(
        columns,
        key=lambda c: (-abs(c["share_of_change"] or 0.0), -(c["surprise"] or 0.0), str(c["dimension"])),
    )
    if columns and not skipped:
        status = "ok"
    elif columns and skipped:
        status = "partial"
    elif skipped and not columns:
        status = "all_skipped"
    else:
        status = "ok"
    s["outside_network"] = {"status": status, "columns": ranked, "top": ranked[:3], "skipped": skipped}


def scan_outside(ws, s) -> None:
    """Explored runs only. A scan failure is recorded and does not stop the run."""
    try:
        _scan_outside(ws, s)
    except Exception as exc:  # the scan is extra; a failure must not stop the analysis
        s["outside_network"] = {"status": "error", "error": str(exc), "columns": [], "top": [], "skipped": []}
        s["errors"].append({
            "outside_network": True,
            "dimension": None,
            "filters": dict(s.get("filters") or {}),
            "error": str(exc),
            "reach": "unsupported",
            "rule": "outside_scan",
        })


def run_cells(s) -> list[dict]:
    """In-network cells the route claimed: leaf slots, else the first in-network top group."""
    cells = []
    cuts = s.get("cuts") or []
    for slot in s.get("slots") or []:
        if not slot.get("leaf", True):
            continue
        cut = cuts[slot["cut"]] if isinstance(slot.get("cut"), int) and slot["cut"] < len(cuts) else {}
        if cut.get("reach") == "outside_network":
            continue
        cell = dict(slot.get("filters") or {})
        for pair in slot.get("path") or []:
            cell[pair[0]] = pair[1]
        cell[slot["dimension"]] = slot["value"]
        cells.append(cell)
    if cells:
        return cells
    for cut in cuts:
        dim = cut.get("dimension")
        top = (cut.get("result") or {}).get("top1_key")
        if cut.get("reach") == "outside_network" or cut.get("role") not in (None, "layer"):
            continue
        if isinstance(dim, str) and top is not None:
            return [{**(cut.get("filters") or {}), dim: top}]
    return []


def layer0_from_run(ws, s) -> str | None:
    """First business cut (not the data-quality pre-cut) — set C's one-period values."""
    cuts = [c for c in (s.get("cuts") or []) if c.get("role") in (None, "layer") and c.get("reach") != "outside_network"]
    for cut in cuts:
        dim = cut.get("dimension")
        if isinstance(dim, str) and family_of(ws, dim) != "data_quality":
            return dim
    for cut in cuts:
        dim = cut.get("dimension")
        if isinstance(dim, str):
            return dim
    return None


def outside_cells(s) -> list[dict]:
    cells = []
    for col in (s.get("outside_network") or {}).get("top") or []:
        dim, key = col.get("dimension"), col.get("top1_key")
        if dim and key is not None:
            cells.append({dim: key})
    return cells


def in_network_dims(ws, metric: str) -> list[str]:
    return [d for d in sorted(ws.metric_dimensions(metric)) if reach_of(ws, d) == "in_network"]


def _empty_coverage() -> dict:
    return {
        "family_order": [],
        "family_order_source": None,
        "in_network_dimensions": [],
        "drilled": [],
        "outside_eligible": [],
        "in_network_share": None,
    }


def _empty_alternative() -> dict:
    return {
        "dimension": None,
        "top1_key": None,
        "share_of_change": None,
        "surprise": None,
        "d_standalone": None,
        "revise_card_suggested": False,
    }


def attach_coverage(ws, s) -> None:
    """network_coverage and alternative are always present on an explored run."""
    try:
        order, source = family_order_and_source(ws) if has_families(ws) else ([], None)
        metric = s.get("metric")
        in_net = in_network_dims(ws, metric) if metric else []
        drilled = [c.get("dimension") for c in s.get("cuts") or []
                   if c.get("reach") == "in_network" and isinstance(c.get("dimension"), str)]
        outside = [c.get("dimension") for c in (s.get("outside_network") or {}).get("columns") or []]
        residual = s.get("residual") or {}
        share = ((residual.get("sets") or {}).get("A") or {}).get("share")
        s["network_coverage"] = {
            "family_order": order,
            "family_order_source": source,
            "in_network_dimensions": in_net,
            "drilled": drilled,
            "outside_eligible": outside,
            "in_network_share": share,
        }
        alt = _empty_alternative()
        top = ((s.get("outside_network") or {}).get("top") or [None])[0]
        if isinstance(top, dict):
            alt.update(dimension=top.get("dimension"), top1_key=top.get("top1_key"),
                       share_of_change=top.get("share_of_change"), surprise=top.get("surprise"))
        alt["d_standalone"] = residual.get("d_standalone")
        alt["revise_card_suggested"] = bool(residual.get("revise_card_suggested"))
        s["alternative"] = alt
    except Exception as exc:  # coverage is a label for the run, not a second analysis
        cov = _empty_coverage()
        cov["error"] = str(exc)
        s["network_coverage"] = cov
        s["alternative"] = _empty_alternative()


def explored_tail(ws, s) -> None:
    """Outside-network scan, residual, coverage. Explored runs only. Never raises."""
    if "outside_network" not in s:
        scan_outside(ws, s)
    if "residual" not in s:
        try:
            from .residual import attach_residual
            attach_residual(ws, s)
        except Exception as exc:
            s["residual"] = {
                "status": "error", "error": str(exc), "kind": None, "sets": {},
                "closure_ok": False, "unstable": True, "revise_card_suggested": False,
                "d_standalone": None, "delta_t": None,
            }
            s["errors"].append({
                "residual": True, "dimension": None, "filters": dict(s.get("filters") or {}),
                "error": str(exc), "reach": "unsupported", "rule": "residual",
            })
    attach_coverage(ws, s)
