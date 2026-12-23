"""Register arbitrary received materials into a workspace, read-only.

Landing only archives, hashes, and classifies by file shape (extension / name
pattern). It does not guess which table is main or write a questionnaire.
`landing.json` is written when the caller asks for the continuous landing entry.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
from pathlib import Path

TABLE_SUFFIXES = (".csv", ".csv.gz", ".tsv", ".xlsx", ".xls")
DOC_SUFFIXES = (".md", ".txt", ".rst", ".pdf", ".docx", ".html", ".htm")
SQL_SUFFIXES = (".sql",)


def _suffix(path: Path) -> str:
    return "".join(path.suffixes).lower()


def classify_material(path: Path) -> tuple[str, str]:
    """Return (kind, materials subdir) from extension and generic name tokens only."""
    name = path.name.lower()
    suf = _suffix(path)
    if any(suf.endswith(s) for s in TABLE_SUFFIXES):
        return "table", "tables"
    if any(suf.endswith(s) for s in SQL_SUFFIXES):
        return "sql", "sql"
    if "schema" in name and any(suf.endswith(s) for s in (".md", ".txt", ".rst")):
        return "schema_doc", "docs"
    if "report" in name:
        return "report", "reports"
    if any(suf.endswith(s) for s in DOC_SUFFIXES):
        return "doc", "docs"
    return "other", "other"


def _iter_files(paths) -> list[Path]:
    out: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            out.extend(sorted(x for x in p.rglob("*") if x.is_file()))
        elif p.is_file():
            out.append(p)
        else:
            raise FileNotFoundError(p)
    return out


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _unique_name(dest_dir: Path, name: str, used: set[str]) -> str:
    dest_name = name
    n = 2
    while dest_name in used or (dest_dir / dest_name).exists():
        stem = Path(name).stem
        suffixes = "".join(Path(name).suffixes)
        dest_name = f"{stem}_{n}{suffixes}"
        n += 1
    used.add(dest_name)
    return dest_name


def load_materials(workspace) -> list[dict]:
    """Read materials.json when present. Missing or empty returns []."""
    path = Path(workspace) / "materials.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def find_material_row(materials: list[dict], ref: str | None) -> dict | None:
    """Find a registered material row by id, relative path, or basename."""
    if not ref or not isinstance(ref, str):
        return None
    target = ref.strip()
    for row in materials:
        if not isinstance(row, dict):
            continue
        if row.get("id") == target or row.get("path") == target:
            return row
        p = row.get("path")
        if isinstance(p, str) and Path(p).name == target:
            return row
    return None


def register_materials(
    paths,
    workspace,
    *,
    landing: bool = True,
    received_at: str | None = None,
) -> dict:
    """Copy files into workspace materials/<kind>/, mark read-only, write materials.json.

    When `landing` is true, also write `landing.json`. A later call appends to any
    existing materials.json instead of replacing it.
    """
    ws = Path(workspace)
    ws.mkdir(parents=True, exist_ok=True)
    mats_root = ws / "materials"
    mats_root.mkdir(parents=True, exist_ok=True)
    stamp = received_at or dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    existing = load_materials(ws)
    used: set[str] = {Path(m.get("path", "")).name for m in existing if m.get("path")}
    known_hash = {m.get("sha256") for m in existing if m.get("sha256")}
    next_id = 1
    for m in existing:
        mid = str(m.get("id") or "")
        if mid.startswith("m") and mid[1:].isdigit():
            next_id = max(next_id, int(mid[1:]) + 1)
    added: list[dict] = []
    for src in _iter_files(paths):
        digest = _sha256(src)
        if digest in known_hash:
            continue
        kind, subdir = classify_material(src)
        dest_dir = mats_root / subdir
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_name = _unique_name(dest_dir, src.name, used)
        dest = dest_dir / dest_name
        shutil.copy2(src, dest)
        dest.chmod(0o444)
        rel = dest.relative_to(ws).as_posix()
        row = {
            "id": f"m{next_id}",
            "kind": kind,
            "path": rel,
            "sha256": digest,
            "size": dest.stat().st_size,
            "received_at": stamp,
            "original_name": src.name,
        }
        next_id += 1
        known_hash.add(digest)
        added.append(row)
    all_materials = existing + added
    (ws / "materials.json").write_text(
        json.dumps(all_materials, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    if landing:
        lp = ws / "landing.json"
        meta = {}
        if lp.is_file():
            try:
                loaded = json.loads(lp.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    meta = loaded
            except (OSError, json.JSONDecodeError):
                meta = {}
        meta.setdefault("route", "landing")
        meta.setdefault("mode", "continuous_landing")
        meta.setdefault("created_at", stamp)
        meta["updated_at"] = stamp
        lp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return {
        "workspace": str(ws),
        "landing": bool(landing),
        "added": len(added),
        "materials": all_materials,
    }


def _resolved_under_materials(ws: Path, rel: str) -> Path:
    """Resolve a materials.json path; reject absolute paths, .. segments, and escapes."""
    raw = str(rel or "").replace("\\", "/")
    if not raw or raw.startswith("/") or raw.startswith("~"):
        raise ValueError(f"invalid material path: {rel!r}")
    parts = Path(raw).parts
    if ".." in parts or parts[0] != "materials":
        raise ValueError(f"material path escapes materials/: {rel}")
    mats = (ws / "materials").resolve()
    stored = (ws / Path(*parts)).resolve()
    try:
        stored.relative_to(mats)
    except ValueError as exc:
        raise ValueError(f"material path outside materials/: {rel}") from exc
    return stored


def verify_materials(workspace) -> list[dict]:
    """Check every materials.json entry against the file on disk.

    Raises on missing files, path escape, or hash mismatch.
    """
    ws = Path(workspace)
    path = ws / "materials.json"
    if not path.is_file():
        raise ValueError("materials.json is missing; nothing to verify")
    materials = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(materials, list):
        raise ValueError("materials.json must be a list of material records")
    for row in materials:
        rel = row.get("path")
        expected = row.get("sha256")
        if not rel or not expected:
            raise ValueError(f"material record incomplete: {row!r}")
        stored = _resolved_under_materials(ws, str(rel))
        if not stored.is_file():
            raise ValueError(f"material missing on disk: {rel}")
        actual = _sha256(stored)
        if actual != expected:
            raise ValueError(f"material hash mismatch (file changed or tampered): {rel}")
    return materials
