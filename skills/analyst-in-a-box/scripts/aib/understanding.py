"""E1/E2 understanding checks: relation data verification and eval helpers (C7)."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pandas as pd
import yaml

from .workspace import Workspace


def _relation_id(rel: dict) -> str:
    return f"{rel.get('a')}~{rel.get('b')}"


def verify_same_relation(df: pd.DataFrame, a: str, b: str) -> tuple[bool, str | None]:
    """Return (ok, failed_check). `same` means equal on every row and a bijection on non-null keys."""
    if a not in df.columns or b not in df.columns:
        return False, "missing_column"
    sub = df[[a, b]].copy()
    a_str = sub[a].astype(str)
    b_str = sub[b].astype(str)
    both = sub[a].notna() & sub[b].notna()
    if both.any() and (a_str[both] != b_str[both]).any():
        return False, "row_mismatch"
    pairs = sub[both].drop_duplicates()
    if pairs.empty:
        return True, None
    if len(pairs) != pairs[a].nunique() or len(pairs) != pairs[b].nunique():
        return False, "not_one_to_one"
    return True, None


def verify_relation(df: pd.DataFrame, rel: dict) -> tuple[bool, str | None]:
    kind = rel.get("kind")
    if kind == "same":
        a, b = rel.get("a"), rel.get("b")
        if not a or not b:
            return False, "missing_side"
        return verify_same_relation(df, a, b)
    return True, None


def apply_relation_data_checks(model: dict, df: pd.DataFrame) -> list[dict]:
    """Retire inferred relations that fail on the table. Confirmed relations are not auto-retired."""
    rels = model.get("relations")
    if not isinstance(rels, list):
        return []
    judged = []
    out = []
    for rel in rels:
        item = deepcopy(rel) if isinstance(rel, dict) else rel
        if not isinstance(item, dict):
            out.append(item)
            continue
        src = item.get("source") if isinstance(item.get("source"), dict) else {}
        if item.get("status") == "confirmed" and src.get("kind") == "user":
            out.append(item)
            continue
        ok, check = verify_relation(df, item)
        judged.append({"id": _relation_id(item), "kind": item.get("kind"), "ok": ok, "check": check})
        if ok:
            item.pop("check", None)
            out.append(item)
        else:
            item["status"] = "retired"
            item["check"] = check
            out.append(item)
    model["relations"] = out
    return judged


def load_main_frame(ws: Workspace) -> pd.DataFrame:
    name = next(iter(ws.project.get("sources") or {}), None)
    if not name:
        raise ValueError("workspace has no data source")
    return ws.sources.frame(name)


def exploration_data_checks(workspace: str | Path) -> dict:
    """Run data checks on exploration relations (and key grain). Persist relation retirements to model.yaml."""
    ws = Workspace(workspace)
    if not ws.model.get("exploration"):
        return {"relations_judged": [], "grain_suspect": False}
    df = load_main_frame(ws)
    judged = apply_relation_data_checks(ws.model, df)
    from . import draft

    draft._dump(ws.root / "model.yaml", ws.model)
    gs = bool((ws.model.get("exploration") or {}).get("grain_suspect"))
    return {"relations_judged": judged, "grain_suspect": gs}


def relation_passes(model: dict, spec: dict) -> bool:
    """False specs must be retired with a failed check; true specs must remain active."""
    rels = model.get("relations") or []
    by_id = {_relation_id(r): r for r in rels if isinstance(r, dict)}

    for exp in spec.get("relations_false") or []:
        rid = f"{exp['a']}~{exp['b']}"
        rel = by_id.get(rid)
        if not rel or rel.get("status") != "retired" or not rel.get("check"):
            return False
    for exp in spec.get("relations_true") or []:
        rid = f"{exp['a']}~{exp['b']}"
        rel = by_id.get(rid)
        if not rel or rel.get("status") == "retired":
            return False
    return True


def fixed_drill_dimensions(exploration: dict, expected: dict) -> list[str]:
    """In-network drill order for eval runs: layer0 first, then other drilled dimensions (no data-quality precut)."""
    layer0 = expected["layer0_dimension"]
    families = exploration.get("families") or {}
    dims = exploration.get("dimensions") or {}
    ordered: list[str] = []
    for col, meta in dims.items():
        if not isinstance(meta, dict):
            continue
        fam = meta.get("family")
        if fam == "other":
            continue
        fam_block = families.get(fam) if isinstance(fam, dict) else families.get(fam) or {}
        use = (fam_block or {}).get("use")
        if use == "filter_only":
            continue
        if use == "first_cut":
            continue
        ordered.append(col)
    if layer0 in ordered:
        return [layer0] + [d for d in ordered if d != layer0]
    return [layer0, *ordered]


def eval_windows() -> tuple[list[str], list[str]]:
    gen = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "understanding" / "GENERATOR.yaml"
    data = yaml.safe_load(gen.read_text(encoding="utf-8"))
    return list(data["base"]), list(data["cur"])


def measure_column(df: pd.DataFrame) -> str:
    for c in df.columns:
        if c.lower() in {"amount", "fare", "tuition", "revenue", "spend"}:
            return c
    raise ValueError("no measure column found")


def mix_composition_shifts(rec: dict, layer0: str, *, min_shift: float = 0.02) -> bool:
    """True when base vs current mix shares on layer0 differ (eval tables 5/7/10)."""
    cut = next((c for c in rec.get("cuts") or [] if c.get("dimension") == layer0), None)
    if not cut:
        return False
    segs = (cut.get("result") or {}).get("segments") or []
    if len(segs) < 2:
        return False
    base_total = sum(float(s.get("base") or 0) for s in segs)
    cur_total = sum(float(s.get("cur") or 0) for s in segs)
    if base_total == 0 or cur_total == 0:
        return False
    shifts = []
    for s in segs:
        shifts.append(abs(float(s.get("base") or 0) / base_total - float(s.get("cur") or 0) / cur_total))
    return max(shifts) >= min_shift


def planted_outside_entry(rec: dict, column: str) -> dict | None:
    for row in (rec.get("outside_network") or {}).get("top") or []:
        if row.get("dimension") == column:
            return row
    return None


def planted_share_from_scan(ws: Workspace, rec: dict, metric: str, base, cur, column: str, value) -> float | None:
    from . import search

    cand = search.candidate(ws, metric, column, base, cur, rec.get("filters") or {})
    for seg in (cand.get("_res") or {}).get("segments") or []:
        if seg.get("key") == value and seg.get("share") is not None:
            return float(seg["share"])
    return None