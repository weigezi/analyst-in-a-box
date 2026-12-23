"""E1/E2 understanding checks: relation data verification and eval helpers (C7)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from .workspace import Workspace


def _relation_id(rel: dict) -> str:
    return f"{rel.get('a')}~{rel.get('b')}"


def same_relation_evidence(df: pd.DataFrame, a: str, b: str, *, sample_size: int = 5) -> dict:
    """Numbers only: how often column a equals column b, and how many distinct values pair up. No verdict."""
    missing = [c for c in (a, b) if c not in df.columns]
    if missing:
        return {"missing_columns": missing}
    sub = df[[a, b]]
    both = sub[a].notna() & sub[b].notna()
    equal = sub[a].astype(str) == sub[b].astype(str)
    mismatch = both & ~equal
    pairs = sub[both].drop_duplicates()
    samples = [
        {"row_index": int(i), a: _plain(sub.at[i, a]), b: _plain(sub.at[i, b])}
        for i in sub.index[mismatch][:sample_size]
    ]
    return {
        "match_rows": int((both & equal).sum()),
        "mismatch_rows": int(mismatch.sum()),
        "null_rows": int((~both).sum()),
        "sample_mismatches": samples,
        "distinct_pairs": int(len(pairs)),
        "distinct_a": int(pairs[a].nunique()),
        "distinct_b": int(pairs[b].nunique()),
    }


def _plain(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return item()
        except (ValueError, TypeError):
            pass
    return str(value)


def apply_relation_data_checks(model: dict, df: pd.DataFrame) -> list[dict]:
    """Evidence for every relation on the table. The model is left exactly as it is: no status or source is touched."""
    rels = model.get("relations")
    if not isinstance(rels, list):
        return []
    evidence = []
    for rel in rels:
        if not isinstance(rel, dict):
            continue
        row = {"id": _relation_id(rel), "kind": rel.get("kind")}
        a, b = rel.get("a"), rel.get("b")
        if a and b:
            row.update(same_relation_evidence(df, a, b))
        evidence.append(row)
    return evidence


def load_main_frame(ws: Workspace) -> pd.DataFrame:
    name = next(iter(ws.project.get("sources") or {}), None)
    if not name:
        raise ValueError("workspace has no data source")
    return ws.sources.frame(name)


def exploration_data_checks(workspace: str | Path) -> dict:
    """Evidence on the exploration relations and the key grain. Nothing is written back to model.yaml."""
    from .explore import grain_suspect

    ws = Workspace(workspace)
    df = load_main_frame(ws)
    key_cols = list((ws.model.get("process") or {}).get("key") or [])
    return {
        "relation_evidence": apply_relation_data_checks(ws.model, df),
        "grain_suspect": grain_suspect(df, key_cols),
    }


def eval_windows() -> tuple[list[str], list[str]]:
    gen = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "understanding" / "GENERATOR.yaml"
    data = yaml.safe_load(gen.read_text(encoding="utf-8"))
    return list(data["base"]), list(data["cur"])


def mix_composition_shifts(rec: dict, layer0: str) -> dict:
    """Numbers only: base share, current share and share change of each segment on layer0, plus the largest change."""
    out = {"dimension": layer0, "segments": [], "max_share_change": None}
    cut_ = next((c for c in rec.get("cuts") or [] if c.get("dimension") == layer0), None)
    if not cut_:
        return out
    segs = (cut_.get("result") or {}).get("segments") or []
    base_total = sum(float(s.get("base") or 0) for s in segs)
    cur_total = sum(float(s.get("cur") or 0) for s in segs)
    rows = []
    for s in segs:
        base_share = float(s.get("base") or 0) / base_total if base_total else None
        cur_share = float(s.get("cur") or 0) / cur_total if cur_total else None
        change = cur_share - base_share if base_share is not None and cur_share is not None else None
        rows.append({"key": s.get("key"), "base_share": base_share, "cur_share": cur_share, "share_change": change})
    out["segments"] = rows
    changes = [abs(r["share_change"]) for r in rows if r["share_change"] is not None]
    out["max_share_change"] = max(changes) if changes else None
    return out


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