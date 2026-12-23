"""E1/E2 understanding checks: relation data verification and eval helpers (C7)."""

from __future__ import annotations

import datetime as dt
import json
from copy import deepcopy
from pathlib import Path

import pandas as pd
import yaml

from .workspace import Workspace


class UnderstandingRejected(ValueError):
    error_id = "understanding_rejected"

    def __init__(self, message: str):
        super().__init__(message)


def _today() -> str:
    return dt.date.today().isoformat()


def load_materials(workspace) -> list:
    path = Path(workspace) / "materials.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def _material_row(materials: list, ref: str) -> dict | None:
    for row in materials:
        if not isinstance(row, dict):
            continue
        if row.get("id") == ref or row.get("path") == ref:
            return row
    return None


def _material_file_ok(workspace, materials: list, ref: str | None) -> bool:
    if not ref:
        return False
    row = _material_row(materials, str(ref))
    if row is None:
        return False
    rel = row.get("path") or ref
    return (Path(workspace) / rel).is_file()


def _recalc_ok(workspace, basis: dict) -> bool:
    recalc = (basis or {}).get("recalc")
    if not recalc:
        return False
    root = Path(workspace).resolve()
    path = (Path(workspace) / str(recalc)).resolve()
    if not path.is_relative_to(root):
        return False
    return path.is_file()


def is_checked(workspace, record: dict) -> bool:
    """Checked only when the materials list is non-empty, the basis points at a listed material, and a recalc file exists."""
    materials = load_materials(workspace)
    if not materials:
        return False
    basis = record.get("basis") if isinstance(record.get("basis"), dict) else {}
    if basis.get("type") != "material":
        return False
    if not _material_file_ok(workspace, materials, basis.get("material")):
        return False
    return _recalc_ok(workspace, basis)


def _load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _judge_record(workspace, row: dict) -> dict:
    """Status comes from what the entry wrote. A hand-edited data_checked line does not count."""
    out = dict(row)
    status = out.get("status")
    quote = str(out.get("quote") or "").strip()
    if status == "data_checked":
        # Minimal entry has no data-check run of its own, so a claimed data_checked is inferred.
        status = "inferred"
    if status == "user_confirmed" and not quote:
        status = "inferred"
    if status not in ("inferred", "data_checked", "user_confirmed"):
        status = "inferred"
    out["status"] = status
    out["checked"] = is_checked(workspace, out)
    return out


def read_records(workspace) -> list[dict]:
    rows = _load_jsonl(Path(workspace) / "understanding.jsonl")
    return [_judge_record(workspace, row) for row in rows]


def record(workspace, payload: dict, today: str | None = None) -> dict:
    """Append one understanding record. Missing basis or a missing basis file is refused and nothing is written."""
    root = Path(workspace)
    if not isinstance(payload, dict):
        raise UnderstandingRejected("understanding record must be a mapping")
    basis = payload.get("basis")
    if not isinstance(basis, dict) or not basis.get("type"):
        raise UnderstandingRejected("basis is required")
    materials = load_materials(root)
    if basis.get("type") == "material":
        ref = basis.get("material")
        if not _material_file_ok(root, materials, ref):
            raise UnderstandingRejected("basis material file not found")
    today = today or _today()
    status = payload.get("status") or "inferred"
    quote = payload.get("quote")
    quote_s = "" if quote is None else str(quote)
    if status == "user_confirmed" and not quote_s.strip():
        status = "inferred"
        quote_s = ""
    elif status == "data_checked":
        # The entry stores data_checked only after it has run the check and left output. This minimal entry cannot.
        status = "inferred"
    elif status != "user_confirmed":
        status = "inferred"
    row = {
        "id": payload.get("id"),
        "content": payload.get("content", ""),
        "status": status,
        "basis": basis,
        "quote": quote_s.strip() if status == "user_confirmed" else "",
        "applies_to": payload.get("applies_to", ""),
        "recorded": today,
    }
    path = root / "understanding.jsonl"
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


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