"""Record a finding and read earlier findings from world.yaml."""
from __future__ import annotations
import datetime as dt, json, re
from copy import deepcopy
from pathlib import Path
from typing import Any
import yaml
from .workspace import Workspace

_MISSING = object()
_SAFE = re.compile(r"[^a-z0-9]+")

class FindingsError(ValueError):
    def __init__(self, error_id: str, message: str):
        self.error_id = error_id
        super().__init__(message)

def _load(path: Path) -> dict:
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}

class _NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True

def _dump(path: Path, data: dict) -> None:
    path.write_text(yaml.dump(data, Dumper=_NoAliasDumper, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")

def _bucket(world: dict, world_p: Path) -> list:
    if world.get("findings") is None:
        world["findings"] = []
    if not isinstance(world["findings"], list):
        raise FindingsError("findings_not_list", f"{world_p.name} 的 findings 不是列表")
    return world["findings"]

def _resolve_path(obj: Any, path: str) -> Any:
    cur = obj
    for key, idx in re.findall(r"([^.\[\]]+)|\[(\d+)\]", path):
        try:
            cur = cur[int(idx)] if idx else cur[key]
        except (KeyError, IndexError, TypeError):
            return _MISSING
    return cur

def _has_text(obs: Any) -> bool:
    if isinstance(obs, str):
        return bool(obs.strip())
    return isinstance(obs, dict) and any(isinstance(v, str) and v.strip() for v in obs.values())

def _new_id(existing: set[str], obs: Any, today: str) -> str:
    hint = obs if isinstance(obs, str) else ""
    if isinstance(obs, dict):
        hint = next((v for v in (obs.get("en"), obs.get("zh"), *obs.values()) if isinstance(v, str) and v.strip()), "")
    slug = _SAFE.sub("_", hint.lower()).strip("_")[:40] or today.replace("-", "")
    base, n, out = f"find_{slug}", 2, f"find_{slug}"
    while out in existing:
        out, n = f"{base}_{n}", n + 1
    return out

def _paths(numbers: Any) -> list[tuple[str, str]]:
    if not isinstance(numbers, dict):
        return []
    out = []
    for key, spec in numbers.items():
        path = spec if isinstance(spec, str) else (spec.get("path") if isinstance(spec, dict) else None)
        if isinstance(path, str) and path:
            out.append((str(key), path))
    return out

def record_finding(
    ws_root: str | Path,
    spec: dict,
    *,
    run_dir: str | Path | None = None,
    today: str | None = None,
) -> dict:
    """Append one finding or spec['findings'] to world.yaml. Store the given fields as-is."""
    world_p = Path(ws_root) / "world.yaml"
    world = _load(world_p)
    bucket = _bucket(world, world_p)
    items = spec.get("findings") if isinstance(spec, dict) and isinstance(spec.get("findings"), list) else (
        [spec] if isinstance(spec, dict) else None)
    if not items:
        raise FindingsError("findings_invalid", "missing findings")
    today = today or dt.date.today().isoformat()
    rec_path = Path(run_dir) / "record.json" if run_dir is not None else None
    record = json.loads(rec_path.read_text(encoding="utf-8")) if rec_path and rec_path.exists() else None
    existing = {x["id"] for x in bucket if isinstance(x, dict) and x.get("id")}
    added, unresolved, pending = [], [], []
    for raw in items:
        if not isinstance(raw, dict):
            raise FindingsError("findings_invalid", "each finding must be a mapping")
        obs = raw["observation"] if "observation" in raw else raw.get("claim")
        if not _has_text(obs):
            raise FindingsError("observation_required", "missing observation")
        entry = deepcopy(raw)
        fid = entry.get("id") or _new_id(existing, obs, today)
        if fid in existing:
            raise FindingsError("duplicate_id", f"duplicate finding id: {fid}")
        entry["id"], entry["recorded_at"] = fid, today
        if record is not None:
            unresolved.extend({"finding_id": fid, "key": key, "path": path}
                              for key, path in _paths(entry.get("numbers"))
                              if _resolve_path(record, path) is _MISSING)
        pending.append(entry); existing.add(fid); added.append(deepcopy(entry))
    bucket.extend(pending)
    _dump(world_p, world)
    return {"ok": True, "added": added, "unresolved_paths": unresolved, "world": str(world_p)}

def earlier_findings(ws_or_root: Workspace | str | Path) -> list[dict]:
    """Return every finding in world.yaml as stored. Missing status stays readable as None."""
    if isinstance(ws_or_root, Workspace):
        world, world_p = ws_or_root.world or {}, Path(ws_or_root.root) / "world.yaml"
    else:
        world_p = Path(ws_or_root) / "world.yaml"
        world = _load(world_p)
    rows = world.get("findings")
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise FindingsError("findings_not_list", f"{world_p.name} 的 findings 不是列表")
    out = []
    for row in rows:
        item = deepcopy(row)
        if isinstance(item, dict):
            item.setdefault("status", None)
        out.append(item)
    return out
