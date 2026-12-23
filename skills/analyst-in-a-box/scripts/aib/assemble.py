"""Assemble per-question model.yaml / project.yaml from landing.json + knowledge/records.jsonl.

Only workspaces that have landing.json use this path. Tool only: preserves source
and status verbatim from records, never auto-confirms, never guesses keys or units
by column name.
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path

import pandas as pd
import yaml

from . import defaults, draft, landing_materials
from .workspace import LANDING_SOURCE_KINDS, SOURCE_KINDS

TOPICS = frozenset({
    "tables", "relations", "metrics", "conventions", "sql-patterns",
    "pitfalls", "glossary", "open-questions",
})
RECOMMENDED_SOURCE_KINDS = frozenset(LANDING_SOURCE_KINDS)
STATUSES = frozenset({"confirmed", "inferred", "open", "rejected"})

ID_UNIQUE_SHARE = 0.95

_RATIO_RE = re.compile(
    r"^\s*([A-Za-z_][\w]*)\s*=\s*([A-Za-z_][\w]*)\s*/\s*([A-Za-z_][\w]*)\s*$"
)
_SUM_RE = re.compile(
    r"^\s*([A-Za-z_][\w]*)\s*=\s*sum\(\s*([A-Za-z_][\w]*)\s*\)\s*$", re.I
)


class AssembleError(ValueError):
    error_id = "assemble_failed"

    def __init__(self, message: str, *, status: str = "failed", details: dict | None = None):
        self.status = status
        self.details = details or {}
        super().__init__(message)


def _dump(path: Path, data) -> None:
    draft._dump(path, data)


def has_landing(workspace) -> bool:
    return (Path(workspace) / "landing.json").is_file()


def load_landing(workspace) -> dict:
    path = Path(workspace) / "landing.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def load_materials(workspace) -> list:
    """Read materials.json when present. Missing or empty is fine."""
    return landing_materials.load_materials(workspace)


def _load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _copy_source(src: dict) -> dict:
    """Preserve source labels as written (including unknown / legacy kinds). Do not rewrite."""
    if not isinstance(src, dict):
        return {}
    return deepcopy(src)


def _normalize_record(row: dict) -> dict:
    """Normalize list fields only. Source kind and status are kept verbatim (no defaults)."""
    out = dict(row)
    src_in = out.get("source") if isinstance(out.get("source"), dict) else {}
    out["source"] = _copy_source(src_in)
    if "about" in out and not isinstance(out["about"], list):
        out["about"] = [out["about"]] if out["about"] else []
    if "evidence" in out and not isinstance(out["evidence"], list):
        out["evidence"] = [out["evidence"]] if out["evidence"] else []
    return out


def load_active_records(workspace) -> list[dict]:
    """Load knowledge/records.jsonl, keep source/status verbatim, drop superseded ids."""
    root = Path(workspace)
    rows = [_normalize_record(r) for r in _load_jsonl(root / "knowledge" / "records.jsonl")
            if isinstance(r, dict) and r.get("id")]
    superseded = {r.get("supersedes") for r in rows if r.get("supersedes")}
    return [r for r in rows if r["id"] not in superseded]


def is_identifier_column(series: pd.Series) -> bool:
    """True for nearly-unique id columns (integer identifiers or almost-per-row keys)."""
    s = series.dropna()
    if len(s) == 0:
        return False
    nun = int(s.nunique())
    if nun < 2:
        return False
    if nun / len(s) >= ID_UNIQUE_SHARE:
        return True
    try:
        if draft.is_identifier(series):
            return True
    except Exception:
        pass
    return False


def dim_value_ok(series: pd.Series, workspace=None) -> bool:
    """Landing: >=2 values only — no 0.95 / name-based id guess (profiles go to the model).

    Old workspaces (no landing.json): still drop id-like columns and apply the 50-value cap.
    """
    s = series.dropna()
    if len(s) == 0:
        return False
    nun = int(s.nunique())
    if nun < 2:
        return False
    if workspace is not None and has_landing(workspace):
        return True
    if is_identifier_column(series):
        return False
    return nun <= getattr(draft, "MAX_DIM_VALUES", 50)


def cut_eligible(
    df: pd.DataFrame,
    key_cols: list,
    measure_cols: list,
    date_cols: list,
    workspace=None,
) -> list[str]:
    """Cut-eligible columns. Landing: keep high-cardinality business dims; drop declared keys/measures/dates."""
    skip = set(key_cols) | set(measure_cols) | set(date_cols)
    out = []
    for c in df.columns:
        if c in skip:
            continue
        if not dim_value_ok(df[c], workspace=workspace):
            continue
        out.append(c)
    return out


def _column_profiles(df: pd.DataFrame, records: list[dict], table: str) -> list[dict]:
    """Samples + nunique + field notes for the model — no decided id/date flags."""
    about_notes: dict[str, list[str]] = {}
    prefix = f"{table}."
    for r in records:
        note = str(r.get("content") or "").strip()
        if not note:
            continue
        for about in r.get("about") or []:
            a = str(about)
            if a.startswith(prefix):
                col = a[len(prefix):]
            elif "." not in a:
                col = a
            else:
                continue
            if col:
                about_notes.setdefault(col, []).append(note)
    profiles = []
    for col in df.columns:
        s = df[col]
        sample = [None if (isinstance(v, float) and pd.isna(v)) else v
                  for v in s.dropna().astype(object).head(5).tolist()]
        sample = [str(v) if not isinstance(v, (int, float, str, bool, type(None))) else v for v in sample]
        profiles.append({
            "column": col,
            "nunique": int(s.nunique(dropna=True)),
            "non_null": int(s.notna().sum()),
            "sample": sample,
            "description": "; ".join(about_notes.get(col) or []) or None,
            "decided_by": "model",
        })
    return profiles


def _default_date_from_records(records: list[dict], table: str, candidates: list[str]) -> str | None:
    """Optional default among already-known project date candidates — never invents date_columns."""
    if not candidates:
        return None
    for r in records:
        if r.get("topic") not in ("conventions", "tables"):
            continue
        content = str(r.get("content") or "")
        text = content.lower()
        if re.search(r"\bno default\b", text):
            continue
        points_default = bool(re.search(r"\bdefault\b", text)) or "analyse by" in text or "analyze by" in text
        points_use = bool(re.search(r"\buse\s+\w*_?date\b", text))
        if not (points_default or points_use):
            continue
        for col in candidates:
            if col.lower() in text or f"{table}.{col}".lower() in text:
                return col
        for about in r.get("about") or []:
            col = str(about).split(".", 1)[-1]
            if col in candidates:
                return col
    return None


def _record_meta_for_about(records: list[dict], name: str) -> tuple[dict | None, str | None]:
    for r in records:
        about = [str(a).split(".")[-1] for a in (r.get("about") or [])]
        if name in about or name in (r.get("about") or []):
            return deepcopy(r.get("source") or {}), r.get("status")
    return None, None


def _parse_metric_records(records: list[dict]) -> tuple[dict, dict, dict, dict]:
    """Return (additive_metrics, ratio_metrics, sources_by_name, statuses_by_name)."""
    additive: dict[str, str] = {}
    ratios: dict[str, tuple[str, str]] = {}
    sources: dict[str, dict] = {}
    statuses: dict[str, str | None] = {}
    for r in records:
        if r.get("topic") != "metrics":
            continue
        content = str(r.get("content") or "").strip()
        about = [str(a).split(".")[-1] for a in (r.get("about") or [])]
        src = deepcopy(r.get("source") or {})
        st = r.get("status")
        m_ratio = _RATIO_RE.match(content)
        m_sum = _SUM_RE.match(content)
        if m_ratio:
            name, num, den = m_ratio.group(1), m_ratio.group(2), m_ratio.group(3)
            ratios[name] = (num, den)
            sources[name] = src
            statuses[name] = st
        elif m_sum:
            name, col = m_sum.group(1), m_sum.group(2)
            additive[name] = col
            sources[name] = src
            statuses[name] = st
        elif about:
            name = about[0]
            additive.setdefault(name, name)
            sources.setdefault(name, src)
            statuses.setdefault(name, st)
    return additive, ratios, sources, statuses


def _load_frame(workspace, table: str, project: dict) -> pd.DataFrame:
    src = (project.get("sources") or {}).get(table) or {}
    path = Path(workspace) / (src.get("path") or f"data/{table}.csv")
    return pd.read_csv(path)


def assemble(workspace, question: dict | None = None) -> dict:
    """Build model.yaml / project.yaml for one question. Requires landing.json."""
    root = Path(workspace)
    question = dict(question or {})
    if not has_landing(root):
        return {
            "ok": False,
            "status": "failed",
            "error": "no_landing",
            "message": "assemble only applies to workspaces with landing.json",
        }

    load_materials(root)
    landing = load_landing(root)
    records = load_active_records(root)
    table = question.get("table") or landing.get("table") or "orders"

    project_path = root / "project.yaml"
    project = yaml.safe_load(project_path.read_text(encoding="utf-8")) if project_path.is_file() else {
        "name": "landing", "language": "en", "sources": {},
    }

    src_spec = (project.get("sources") or {}).get(table) or {}
    date_cols = list(src_spec.get("date_columns") or [])
    date_columns_decided_by = "project" if date_cols else None

    default_date = _default_date_from_records(records, table, date_cols)
    q_date = question.get("date") or question.get("date_column")
    chosen_date = q_date or default_date
    if q_date:
        date_columns_decided_by = "question"

    frame = _load_frame(root, table, project)
    profiles = _column_profiles(frame, records, table)

    if chosen_date and chosen_date not in frame.columns:
        raise AssembleError(
            f"missing column: date column {chosen_date!r} is not in table {table}",
            status="failed",
            details={"date": chosen_date, "columns": list(frame.columns)},
        )

    if len(date_cols) >= 2 and not chosen_date:
        return {
            "ok": False,
            "status": "needs_clarification",
            "error": "needs_date",
            "message": "missing field 'date': multiple date columns exist",
            "date_columns": date_cols,
            "column_profiles": profiles,
            "date_columns_decided_by": date_columns_decided_by,
            "records_used": [r["id"] for r in records],
        }

    if chosen_date and chosen_date not in date_cols:
        date_cols = list(dict.fromkeys([*date_cols, chosen_date]))
        if date_columns_decided_by is None:
            date_columns_decided_by = "question" if q_date else "project"

    if not chosen_date:
        chosen_date = (date_cols[0] if len(date_cols) == 1 else None) or src_spec.get("date")
        if not chosen_date and date_cols:
            chosen_date = date_cols[0]
        if chosen_date and date_columns_decided_by is None:
            date_columns_decided_by = "project"

    # Only use declared source key — never guess a key by column name.
    key = src_spec.get("key")
    key_cols = [key] if isinstance(key, str) else list(key or [])

    additive, ratios, metric_sources, metric_statuses = _parse_metric_records(records)

    needed_add = set(additive)
    for num, den in ratios.values():
        needed_add.add(num)
        needed_add.add(den)
    for name in needed_add:
        additive.setdefault(name, name)

    asked_dims = list(question.get("dimensions") or [])
    measure_cols = sorted({col for col in additive.values() if col in frame.columns})
    dims: list[str] = []
    for d in asked_dims:
        if d in key_cols or d not in frame.columns:
            continue
        if d in measure_cols or d in (date_cols or []) or d == chosen_date:
            continue
        if d not in dims:
            dims.append(d)

    measures = {}
    metrics = {}
    for name, col in additive.items():
        if col not in frame.columns and name not in frame.columns:
            continue
        use_col = col if col in frame.columns else name
        mid = f"{name}_m"
        measures[mid] = {
            "source": table,
            "agg": "sum",
            "column": use_col,
            "date": chosen_date,
            "dimensions": list(dims),
        }
        src = metric_sources.get(name) if name in metric_sources else {"kind": "data_inferred", "probe": f"sum_column:{use_col}"}
        st = metric_statuses.get(name) if name in metric_statuses else None
        entry = {
            "label": name,
            "measure": mid,
            "source": src,
        }
        if st is not None:
            entry["status"] = st
        metrics[name] = entry

    for name, (num, den) in ratios.items():
        if num not in metrics or den not in metrics:
            continue
        src = metric_sources.get(name) if name in metric_sources else {"kind": "data_inferred", "probe": f"ratio:{num}/{den}"}
        st = metric_statuses.get(name) if name in metric_statuses else None
        entry = {
            "label": name,
            "kind": "ratio",
            "numerator": num,
            "denominator": den,
            "source": src,
        }
        if st is not None:
            entry["status"] = st
        metrics[name] = entry

    dimensions = {}
    for d in dims:
        src, st = _record_meta_for_about(records, d)
        if src is None:
            src = {"kind": "data_inferred", "probe": f"dimension:{d}"}
        entry = {
            "label": d,
            "column": d,
            "source": src,
        }
        if st is not None:
            entry["status"] = st
        dimensions[d] = entry

    north = question.get("metric") or next(iter(metrics), None)
    model = {
        "north_star": north,
        "measures": measures,
        "metrics": metrics,
        "identities": [],
        "dimensions": dimensions,
        "column_profiles": profiles,
        "priorities": {
            north: {
                "order": list(dims),
                "mode": "drill",
                "source": {"kind": "data_inferred", "probe": "question_dimensions"},
            }
        } if north else {},
        "comparisons": [],
        "assembled_from": {
            "records": [r["id"] for r in records],
            "question": {k: question.get(k) for k in ("table", "date", "metric", "dimensions") if k in question or question.get(k) is not None},
            "date": chosen_date,
        },
    }
    gloss = [r for r in records if r.get("topic") == "glossary"]
    if gloss:
        model["glossary"] = [
            {"id": r["id"], "about": r.get("about"), "content": r.get("content"), "source": r.get("source")}
            for r in gloss
        ]

    sources = dict(project.get("sources") or {})
    entry = dict(sources.get(table) or {})
    entry.setdefault("type", "csv")
    entry.setdefault("path", f"data/{table}.csv")
    if date_cols:
        entry["date_columns"] = list(date_cols)
    elif chosen_date:
        entry["date_columns"] = [chosen_date]
        if date_columns_decided_by is None:
            date_columns_decided_by = "question"
    if key:
        entry["key"] = key
    sources[table] = entry
    project = {
        **project,
        "sources": sources,
        "language": project.get("language") or "en",
        "name": project.get("name") or landing.get("name") or "landing",
    }

    rules_path = root / "rules.yaml"
    if not rules_path.is_file():
        _dump(rules_path, defaults.rules())
    world_path = root / "world.yaml"
    if not world_path.is_file():
        _dump(world_path, {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})

    _dump(root / "model.yaml", model)
    _dump(root / "project.yaml", project)

    return {
        "ok": True,
        "status": "assembled",
        "date": chosen_date,
        "metric": north,
        "dimensions": dims,
        "metrics": list(metrics),
        "column_profiles": profiles,
        "date_columns_decided_by": date_columns_decided_by,
        "records_used": [r["id"] for r in records],
        "glossary": [{"id": g["id"], "content": g.get("content")} for g in gloss],
        "model": str(root / "model.yaml"),
        "project": str(root / "project.yaml"),
    }
