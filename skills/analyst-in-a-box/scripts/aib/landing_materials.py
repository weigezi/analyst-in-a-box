"""Register arbitrary received materials into a workspace, read-only.

Landing only archives, hashes, and classifies by file shape (extension / name
pattern). It does not guess which table is main or write a questionnaire.
`landing.json` is written only when the caller asks for the continuous landing
entry; workspaces without that marker keep the old intake path unchanged.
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
            # Recurse so nested notes / sql / docs are not silently skipped.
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


def register_materials(paths, workspace, *, landing: bool = True,
                       received_at: str | None = None) -> dict:
    """Copy files into workspace materials/<kind>/, mark read-only, write materials.json.

    When ``landing`` is true, also write ``landing.json``. Old workspaces that never
    call this entry keep working without that marker. A later call appends to any
    existing materials.json instead of replacing it.
    """
    ws = Path(workspace)
    ws.mkdir(parents=True, exist_ok=True)
    mats_root = ws / "materials"
    mats_root.mkdir(parents=True, exist_ok=True)
    stamp = received_at or dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    existing: list[dict] = []
    mats_path = ws / "materials.json"
    if mats_path.is_file():
        raw = json.loads(mats_path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            existing = raw
    used: set[str] = {Path(m.get("path", "")).name for m in existing if m.get("path")}
    known_hash = {m.get("sha256") for m in existing if m.get("sha256")}
    next_id = 1
    for m in existing:
        mid = str(m.get("id") or "")
        if mid.startswith("m") and mid[1:].isdigit():
            next_id = max(next_id, int(mid[1:]) + 1)
    added: list[dict] = []
    for src in _iter_files(paths):
        kind, sub = classify_material(src)
        digest = _sha256(src)
        # Same content already archived: keep the historical record, do not duplicate.
        if digest in known_hash:
            continue
        dest_dir = mats_root / sub
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_name = _unique_name(dest_dir, src.name, used)
        dest = dest_dir / dest_name
        if src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        dest.chmod(0o444)
        rel = f"materials/{sub}/{dest_name}"
        row = {
            "id": f"m{next_id}",
            "path": rel,
            "kind": kind,
            "sha256": _sha256(dest),
            "received_at": stamp,
        }
        next_id += 1
        known_hash.add(row["sha256"])
        added.append(row)
    materials = existing + added
    mats_path.write_text(json.dumps(materials, ensure_ascii=False, indent=1), encoding="utf-8")
    if landing:
        (ws / "landing.json").write_text(
            json.dumps({"route": "landing", "created": stamp[:10]}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    return {"materials": materials, "landing": bool(landing), "added": added}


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
