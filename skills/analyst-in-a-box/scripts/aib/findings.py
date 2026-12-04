"""Findings and outside-network candidates on world.yaml (C6).

Findings are observations tied to a run, with numbers resolved from record.json paths.
Candidates are promoted from explored runs' outside_network.top (never auto-confirmed).
"""

from __future__ import annotations

import datetime as dt
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from . import reportpage
from .workspace import Workspace
_AUTO_ORIGINS = frozenset({"outside_network", "post_card"})
_ID_SAFE = re.compile(r"[^a-z0-9]+")


class FindingsError(ValueError):
    def __init__(self, error_id: str, message: str):
        self.error_id = error_id
        super().__init__(message)


class _NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def _dump(path: Path, data: dict) -> None:
    path.write_text(
        yaml.dump(data, Dumper=_NoAliasDumper, allow_unicode=True, sort_keys=False, width=120),
        encoding="utf-8",
    )


def _slug(text: str) -> str:
    return _ID_SAFE.sub("_", str(text).lower()).strip("_")[:40] or "item"


def _next_id(existing: set[str], prefix: str, hint: str) -> str:
    base = f"{prefix}_{_slug(hint)}"
    out, n = base, 2
    while out in existing:
        out, n = f"{base}_{n}", n + 1
    return out


def _load_world(path: Path) -> dict:
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def resolve_numbers(record: dict, numbers: dict | None) -> tuple[dict, dict, bool]:
    """Resolve paths in `numbers` against `record`. Returns (values, paths, all_ok).

  Raises FindingsError when any path is missing (unresolved).
    """
    if not numbers:
        return {}, {}, True
    if not isinstance(numbers, dict):
        raise FindingsError("numbers_invalid", "numbers must be a mapping of labels to JSON paths")
    values: dict[str, Any] = {}
    paths: dict[str, str] = {}
    for key, spec in numbers.items():
        if not isinstance(key, str):
            raise FindingsError("numbers_invalid", "each numbers key must be a string label")
        path = spec if isinstance(spec, str) else (spec.get("path") if isinstance(spec, dict) else None)
        if not path or not isinstance(path, str):
            raise FindingsError("numbers_invalid", f"numbers[{key!r}] must be a path string or {{path: ...}}")
        got = reportpage.resolve(record, path)
        if got is reportpage._MISSING:
            raise FindingsError("path_unresolved", f"path does not resolve in record.json: {path}")
        values[key] = got
        paths[key] = path
    return values, paths, True


def _normalize_origin(origin: str | None) -> str:
    o = (origin or "agent").strip()
    if o not in _AUTO_ORIGINS and o != "agent":
        raise FindingsError("origin_invalid", f"origin must be agent, outside_network, or post_card, not {o!r}")
    return o


def _finding_source(origin: str, today: str) -> dict:
    src = {"kind": "inferred", "date": today}
    if origin != "agent":
        src["origin"] = origin
    return src


def record_finding(
    ws_root: str | Path,
    run_dir: str | Path,
    spec: dict,
    *,
    today: str | None = None,
) -> dict:
    """Append findings from `spec` to world.yaml. `spec` is {findings: [...]}."""
    root = Path(ws_root)
    run_path = Path(run_dir)
    rec_path = run_path / "record.json"
    if not rec_path.exists():
        raise FindingsError("no_record", f"record.json not found under {run_dir}")
    record = json.loads(rec_path.read_text(encoding="utf-8"))
    if record.get("blocked"):
        raise FindingsError("run_blocked", "this run is blocked; record no findings until checks pass")

    items = spec.get("findings")
    if not isinstance(items, list) or not items:
        raise FindingsError("findings_invalid", "file must contain a non-empty findings list")

    today = today or dt.date.today().isoformat()
    world_p = root / "world.yaml"
    world = _load_world(world_p)
    bucket = world.setdefault("findings", [])
    if not isinstance(bucket, list):
        bucket = []
        world["findings"] = bucket
    existing_ids = {x["id"] for x in bucket if isinstance(x, dict) and x.get("id")}
    run_id = record.get("run_id") or run_path.name
    added = []

    for raw in items:
        if not isinstance(raw, dict):
            raise FindingsError("findings_invalid", "each finding must be a mapping")
        obs = raw.get("observation") or raw.get("claim")
        if not isinstance(obs, dict) or not (obs.get("en") or obs.get("zh")):
            raise FindingsError("observation_required", "each finding needs observation or claim with en or zh text")
        origin = _normalize_origin(raw.get("origin"))
        values, paths, ok = resolve_numbers(record, raw.get("numbers"))
        hint = obs.get("en") or obs.get("zh") or "finding"
        fid = raw.get("id") or _next_id(existing_ids, "find", hint)
        if fid in existing_ids:
            raise FindingsError("duplicate_id", f"finding id already exists: {fid}")
        entry = {
            "id": fid,
            "observation": obs,
            "run_id": run_id,
            "numbers": values,
            "number_paths": paths,
            "numbers_resolved": bool(ok and paths),
            "origin": origin,
            "source": _finding_source(origin, today),
            "status": "proposed",
            "recorded_at": today,
        }
        if raw.get("slot"):
            entry["slot"] = raw["slot"]
        # outside_network / post_card are never promoted to fact without a person (confirm via correct).
        if origin in _AUTO_ORIGINS:
            entry["auto"] = False
        bucket.append(entry)
        existing_ids.add(fid)
        added.append(fid)

    _dump(world_p, world)
    return {"ok": True, "added": added, "run_id": run_id, "world": str(world_p)}


def earlier_findings(ws: Workspace, current_run_id: str | None) -> list[dict]:
    """Findings from world.yaml for runs other than the current one (status not retired)."""
    out = []
    for x in ws.world.get("findings") or []:
        if not isinstance(x, dict):
            continue
        if x.get("status") == "retired":
            continue
        if current_run_id and x.get("run_id") == current_run_id:
            continue
        out.append(deepcopy(x))
    return out


def _candidate_id(dimension: str) -> str:
    return f"cand_{_slug(dimension)}"


def _family_for_dimension(ws: Workspace, dimension: str) -> str:
    for fid, fam in (ws.model.get("families") or {}).items():
        if not isinstance(fam, dict):
            continue
        cols = fam.get("columns") or []
        dim_col = (ws.dimensions.get(dimension) or {}).get("column", dimension)
        if dimension in cols or dim_col in cols:
            return fid
    return "other"


def sync_candidates(ws: Workspace, record: dict) -> list[str]:
    """After an explored run, merge outside_network.top into world.yaml candidates (dedupe seen_in)."""
    from .route import explored

    if not explored(ws):
        return []
    top = (record.get("outside_network") or {}).get("top") or []
    if not top:
        return []

    world_p = ws.root / "world.yaml"
    world = _load_world(world_p)
    bucket = world.setdefault("candidates", [])
    if not isinstance(bucket, list):
        bucket = []
        world["candidates"] = bucket
    by_id = {x["id"]: x for x in bucket if isinstance(x, dict) and x.get("id")}
    run_id = record.get("run_id") or ""
    today = dt.date.today().isoformat()
    touched = []

    for col in top:
        dim = col.get("dimension")
        if not dim:
            continue
        cid = _candidate_id(dim)
        dim_col = (ws.dimensions.get(dim) or {}).get("column", dim)
        stamp = {
            "run_id": run_id,
            "top1_key": col.get("top1_key"),
            "share_of_change": col.get("share_of_change"),
            "surprise": col.get("surprise"),
            "rule": col.get("rule"),
            "reach": col.get("reach"),
        }
        if cid in by_id:
            entry = by_id[cid]
            seen = entry.setdefault("seen_in", [])
            if not any(isinstance(s, dict) and s.get("run_id") == run_id for s in seen):
                seen.append(stamp)
            touched.append(cid)
            continue
        entry = {
            "id": cid,
            "kind": "dimension",
            "dimension": dim,
            "column": dim_col,
            "family": _family_for_dimension(ws, dim),
            "origin": "outside_network",
            "source": {"kind": "inferred", "date": today, "origin": "outside_network"},
            "status": "proposed",
            "seen_in": [stamp],
            "auto": False,
        }
        bucket.append(entry)
        by_id[cid] = entry
        touched.append(cid)

    if touched:
        _dump(world_p, world)
        ws.world = world
    return touched


def promote_candidate_dimension(ws_root: str | Path, entry: dict, family: str) -> None:
    """Add a confirmed candidate's dimension to model (dimensions + family columns)."""
    root = Path(ws_root)
    model_p = root / "model.yaml"
    model = yaml.safe_load(model_p.read_text(encoding="utf-8")) if model_p.exists() else {}
    dim = entry.get("dimension") or entry.get("column")
    if not dim:
        return
    dims = model.setdefault("dimensions", {})
    if dim not in dims:
        col = entry.get("column", dim)
        dims[dim] = {"label": {"en": dim, "zh": dim}, "column": col}
    families = model.setdefault("families", {})
    fam = families.setdefault(family, {"id": family, "columns": [], "use": "drill"})
    cols = fam.setdefault("columns", [])
    if dim not in cols:
        cols.append(dim)
    entry["promoted"] = {"family": family, "dimension": dim}
    _dump(model_p, model)


def undo_candidate_promotion(ws_root: str | Path, entry: dict) -> None:
    """On retire: remove promotion made for this candidate if recorded."""
    promo = entry.get("promoted")
    if not isinstance(promo, dict):
        return
    root = Path(ws_root)
    model_p = root / "model.yaml"
    if not model_p.exists():
        return
    model = yaml.safe_load(model_p.read_text(encoding="utf-8")) or {}
    fam_id = promo.get("family")
    dim = promo.get("dimension")
    fam = (model.get("families") or {}).get(fam_id) or {}
    cols = fam.get("columns") or []
    if dim in cols:
        fam["columns"] = [c for c in cols if c != dim]
    entry.pop("promoted", None)
    _dump(model_p, model)