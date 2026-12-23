"""E1 explore (onboarding / 入职): load exploration.yaml, validate, store draft network in model.yaml, render card.yaml."""

from __future__ import annotations

import datetime as dt
from copy import deepcopy
from pathlib import Path

import pandas as pd
import yaml

from . import draft
from .ops.common import REL_TOL
from .workspace import Workspace

SKILL_ROOT = Path(__file__).resolve().parents[2]
FAMILIES_PATH = SKILL_ROOT / "templates" / "families.yaml"
INDUSTRIES_DIR = SKILL_ROOT / "templates" / "industries"

INDUSTRY_CARD_OPTIONS = [
    "on-demand delivery",
    "ride-hailing",
    "travel",
    "freight",
    "pickup",
    "retail e-commerce",
    "saas",
    "none / not sure",
]

PACK_SELECT_TO_ID = {
    "retail e-commerce": "retail",
    "travel": "travel",
    "saas": "saas",
    "on-demand delivery": "generic",
    "ride-hailing": "generic",
    "freight": "generic",
    "pickup": "generic",
    "none / not sure": "generic",
}


class ExploreError(ValueError):
    def __init__(self, error_id: str, message: str, *, details: list | None = None):
        self.error_id = error_id
        self.details = details or []
        super().__init__(message)


class _NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def _dump(path: Path, data) -> None:
    path.write_text(
        yaml.dump(data, Dumper=_NoAliasDumper, allow_unicode=True, sort_keys=False, width=120),
        encoding="utf-8",
    )


def _read_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_families_catalog() -> dict:
    return (_read_yaml(FAMILIES_PATH).get("families") or {})


def load_industry_packs() -> dict[str, dict]:
    out = {}
    for p in sorted(INDUSTRIES_DIR.glob("*.yaml")):
        pack = _read_yaml(p)
        if pack.get("id"):
            out[str(pack["id"])] = pack
    return out


def default_probe_order(packs: dict[str, dict] | None = None) -> list[str]:
    packs = packs or load_industry_packs()
    return list((packs.get("generic") or {}).get("family_order") or [])


def validate_exploration(df: pd.DataFrame, exploration: dict) -> list[str]:
    """Return format problems only: which referenced column is missing, which entry is not a mapping/pair."""
    problems = []
    if not isinstance(exploration, dict):
        return ["exploration must be a mapping"]

    process = exploration.get("process") or {}
    key_cols = list(process.get("key") or [])

    families = exploration.get("families") or {}
    for fid, fam in families.items():
        if not isinstance(fam, dict):
            problems.append(f"family {fid} must be a mapping")
            continue
        for c in fam.get("columns") or []:
            if c not in df.columns:
                problems.append(f"family {fid} references missing column {c}")
        for rel in fam.get("relations") or []:
            problems.extend(_relation_problems(df, rel, prefix=f"family {fid}"))
        for edge in fam.get("hierarchy") or []:
            if not isinstance(edge, (list, tuple)) or len(edge) != 2:
                problems.append(f"family {fid} hierarchy entries must be [parent, child] pairs")

    for c in key_cols:
        if c not in df.columns:
            problems.append(f"process.key column missing: {c}")

    dims = exploration.get("dimensions") or {}
    for col in dims:
        if col not in df.columns:
            problems.append(f"dimension references missing column {col}")

    for rel in exploration.get("relations") or []:
        problems.extend(_relation_problems(df, rel, prefix="top-level"))

    return problems


def _relation_problems(df: pd.DataFrame, rel: dict | None, prefix: str) -> list[str]:
    """Format check only: relation is a mapping and every column it names exists. Any relation kind word is accepted."""
    out = []
    if not isinstance(rel, dict):
        return [f"{prefix}: relation must be a mapping"]
    for side in ("a", "b", "whole"):
        col = rel.get(side)
        if col and col not in df.columns:
            out.append(f"{prefix}: relation references missing column {col}")
    for col in rel.get("parts") or []:
        if col not in df.columns:
            out.append(f"{prefix}: relation references missing column {col}")
    return out


def _native(value):
    """Plain python value for yaml/json evidence."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    item = getattr(value, "item", None)
    if callable(item):
        try:
            value = item()
        except (ValueError, TypeError):
            return str(value)
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
    return str(value)


def exclusive_additive_evidence(df: pd.DataFrame, whole: str, parts: list[str], *, sample_size: int = 5) -> dict:
    """Numbers only: how far the parts' sum is from the whole on each row. Never raises on a gap; no verdict."""
    missing = [c for c in [whole, *parts] if c not in df.columns]
    if missing:
        raise ExploreError("exploration_invalid", f"missing column {missing[0]}", details=[f"missing column {c}" for c in missing])
    lhs = pd.to_numeric(df[whole], errors="coerce")
    rhs = sum(pd.to_numeric(df[p], errors="coerce").fillna(0) for p in parts)
    gap = (lhs - rhs).abs()
    scale = max(1.0, float(lhs.abs().max()), float(rhs.abs().max())) if len(df) else 1.0
    unclosed = gap > REL_TOL * scale
    indices = [int(i) for i in gap[unclosed].index.tolist()] if unclosed.any() else []
    samples = []
    for i in indices[:sample_size]:
        row = {c: _native(df.at[i, c]) for c in [whole, *parts]}
        row["row_index"] = i
        row["diff"] = _native(float(gap.at[i]))
        samples.append(row)
    max_gap = gap.max()
    return {
        "whole": whole,
        "parts": list(parts),
        "rows": int(len(df)),
        "max_abs_diff": float(max_gap) if pd.notna(max_gap) else 0.0,
        "unclosed_rows": int(unclosed.sum()),
        "unclosed_row_indices": indices,
        "sample_rows": samples,
    }


def _exclusive_additive_evidence_list(df: pd.DataFrame, exploration: dict) -> list[dict]:
    out = []
    scopes = [("top-level", exploration.get("relations") or [])]
    for fid, fam in (exploration.get("families") or {}).items():
        if isinstance(fam, dict):
            scopes.append((f"family {fid}", fam.get("relations") or []))
    for scope, rels in scopes:
        for rel in rels:
            if isinstance(rel, dict) and rel.get("whole") and rel.get("parts"):
                out.append({"scope": scope, **exclusive_additive_evidence(df, rel["whole"], list(rel["parts"]))})
    return out


def grain_suspect(df: pd.DataFrame, key_cols: list, *, sample_size: int = 5) -> dict:
    """Objective key evidence from the data only: row count, distinct keys, duplicate rows, sample duplicated keys."""
    key_cols = [c for c in key_cols if c in df.columns]
    total = int(len(df))
    if not key_cols:
        return {"key_columns": [], "total_rows": total, "distinct_keys": None, "duplicate_rows": None,
                "null_key_rows": None, "sample_duplicates": []}
    keys = df[key_cols]
    present = keys.dropna()
    distinct = int(len(present.drop_duplicates()))
    dup_mask = present.duplicated(keep=False)
    sample = present[dup_mask].drop_duplicates().head(sample_size)
    if len(key_cols) == 1:
        sample_vals = [_native(v) for v in sample[key_cols[0]].tolist()]
    else:
        sample_vals = [[_native(v) for v in row] for row in sample.itertuples(index=False, name=None)]
    return {
        "key_columns": list(key_cols),
        "total_rows": total,
        "distinct_keys": distinct,
        "duplicate_rows": int(len(present)) - distinct,
        "null_key_rows": total - int(len(present)),
        "sample_duplicates": sample_vals,
    }


def _user_answered(item) -> bool:
    """An item the user has answered, in whatever word: it carries their original answer or a user source."""
    if not isinstance(item, dict):
        return False
    src = item.get("source")
    return "answered" in item or item.get("status") == "confirmed" or (isinstance(src, dict) and src.get("kind") == "user")


def _merge_preserve_confirmed(old: dict | list | None, new: dict | list | None):
    """Re-run explore: entries and list items the user has answered (in any word) are not overwritten."""
    if isinstance(old, dict) and isinstance(new, dict):
        if _user_answered(old):
            return deepcopy(old)
        out = {}
        for k, v in new.items():
            prev = old.get(k)
            if _user_answered(prev):
                out[k] = prev
            elif isinstance(v, dict):
                out[k] = _merge_preserve_confirmed(prev if isinstance(prev, dict) else {}, v)
            else:
                out[k] = v
        for k, v in old.items():
            if k not in out and _user_answered(v):
                out[k] = v
        return out
    if isinstance(old, list) and isinstance(new, list):
        by_id = {x.get("id"): x for x in old if isinstance(x, dict) and x.get("id") and _user_answered(x)}
        out = []
        seen = set()
        for item in new:
            if not isinstance(item, dict):
                out.append(item)
                continue
            iid = item.get("id")
            if iid and iid in by_id:
                out.append(by_id[iid])
                seen.add(iid)
            else:
                out.append(deepcopy(item))
                if iid:
                    seen.add(iid)
        for iid, item in by_id.items():
            if iid not in seen:
                out.append(item)
        return out
    return new


def _light_profile(df: pd.DataFrame, depth: str) -> dict:
    prof = draft.profile(df)
    if depth == "minimal":
        slim = []
        for p in prof:
            slim.append({
                "column": p["column"],
                "shape": p["shape"],
                "distinct": p["distinct"],
                "nulls": p["nulls"],
            })
        return {p["column"]: p for p in slim}
    return {p["column"]: p for p in prof}


def _load_main_frame(ws: Workspace) -> pd.DataFrame:
    specs = ws.project.get("sources") or {}
    if not specs:
        raise ExploreError("exploration_invalid", "workspace has no data sources; run intake confirm first")
    name = next(iter(specs))
    return ws.sources.frame(name)


def render_card_yaml(model_like: dict, *, depth: str, lang: str) -> dict:
    """C3.1 full card shape for display only (generated; edits are ignored). No business-conclusion numbers."""
    from .card import card_definition_payload, most_uncertain_items

    payload = card_definition_payload(model_like)
    industry = model_like.get("industry") or {}
    return {
        "generated": "# generated; edits are ignored — use confirm-card with answers.yaml",
        "stage": "E1",
        "depth": depth,
        "sections": [
            {"id": "purpose", "title": {"en": "Purpose", "zh": "目的"}, "body": payload.get("purpose") or {}},
            {"id": "process", "title": {"en": "Process", "zh": "过程"}, "body": payload.get("process") or {}},
            {"id": "industry_prior", "title": {"en": "Industry (optional)", "zh": "行业（可选）"},
             "body": {
                 "options": payload.get("industry_prior", {}).get("options") or list(INDUSTRY_CARD_OPTIONS),
                 "suggested": payload.get("industry_prior", {}).get("suggested"),
                 "note": {"en": "Your selection is only recorded; no template is applied.",
                          "zh": "你的选择只做记录，不会套用任何行业模板。"},
             }},
            {"id": "must_answer", "title": {"en": "Must answer (ranked by uncertainty)", "zh": "必答题（按不确定度排序）"},
             "body": payload.get("must_answer") or {}},
            {"id": "families", "title": {"en": "Families", "zh": "切片族"}, "body": payload.get("families") or {}},
            {"id": "decompositions", "title": {"en": "Decompositions", "zh": "分解式"}, "body": payload.get("decompositions") or []},
            {"id": "route", "title": {"en": "Route dimension", "zh": "路径维度"}, "body": {"column": payload.get("route")}},
            {"id": "most_uncertain", "title": {"en": "Most uncertain (≤3)", "zh": "最不确定（≤3）"},
             "body": most_uncertain_items(model_like, limit=3)},
            {"id": "premortem", "title": {"en": "What could overturn this", "zh": "什么会推翻它"},
             "body": payload.get("premortem")},
            {"id": "approval", "title": {"en": "Approval", "zh": "确认"},
             "body": {
                 "en": "Run confirm-card --workspace <dir> --answers answers.yaml and answer each item in your own words; your answer is stored exactly as written (card: approve_direction records that you confirmed the direction).",
                 "zh": "运行 confirm-card --workspace <目录> --answers answers.yaml，每个条目用你自己的话回答；你写的原样存下（card: approve_direction 只记录你确认过方向）。",
             }},
        ],
    }


def explore(
    workspace: str | Path,
    exploration_file: str | Path,
    *,
    depth: str = "full",
) -> dict:
    if depth not in ("full", "minimal"):
        raise ExploreError("exploration_invalid", f"depth must be full or minimal, not {depth!r}")
    ws_root = Path(workspace)
    ws = Workspace(ws_root)
    df = _load_main_frame(ws)
    exp_path = Path(exploration_file)
    exploration = _read_yaml(exp_path)
    problems = validate_exploration(df, exploration)
    if problems:
        raise ExploreError("exploration_invalid", "; ".join(problems), details=problems)

    process = exploration.get("process") or {}
    key_cols = list(process.get("key") or [])
    must_answer = exploration.get("must_answer") or {}
    gs = grain_suspect(df, key_cols)
    closure_evidence = _exclusive_additive_evidence_list(df, exploration)

    industry_in = exploration.get("industry")
    industry = deepcopy(industry_in) if isinstance(industry_in, dict) and industry_in else {}

    model_path = ws_root / "model.yaml"
    old_model = _read_yaml(model_path) if model_path.exists() else {}

    families_in = exploration.get("families") or {}
    families_out = {}
    for fid, fam in families_in.items():
        stamped = deepcopy(fam if isinstance(fam, dict) else {"columns": []})
        stamped["id"] = fid
        prev = (old_model.get("families") or {}).get(fid)
        families_out[fid] = _merge_preserve_confirmed(prev or {}, stamped)

    dimension_fields = exploration.get("dimensions") or {}
    dim_out = {}
    for col, meta in dimension_fields.items():
        stamped = deepcopy(meta if isinstance(meta, dict) else {})
        stamped["column"] = col
        prev = (old_model.get("dimension_fields") or {}).get(col)
        dim_out[col] = _merge_preserve_confirmed(prev or {}, stamped)

    decomp_in = exploration.get("decompositions") or []
    decomp_out = _merge_preserve_confirmed(old_model.get("decompositions"), [deepcopy(d) for d in decomp_in])

    relations_in = exploration.get("relations") or []
    rel_out = _merge_preserve_confirmed(old_model.get("relations"), [deepcopy(r) for r in relations_in])

    profile = _light_profile(df, depth)
    today = dt.date.today().isoformat()

    marker = {
        "stage": "E1",
        "depth": depth,
        "explored_at": today,
        "source_file": str(exp_path.resolve()),
        "grain_suspect": gs,
    }
    if old_model.get("exploration") and isinstance(old_model["exploration"], dict):
        marker = _merge_preserve_confirmed(old_model["exploration"], marker)

    model = dict(old_model)
    model["exploration"] = marker
    model["purpose"] = exploration.get("purpose")
    model["process"] = process
    model["must_answer"] = must_answer
    model["industry"] = _merge_preserve_confirmed(old_model.get("industry") or {}, industry)
    model["families"] = families_out
    model["profile"] = profile
    model["dimension_fields"] = dim_out
    model["relations"] = rel_out
    model["decompositions"] = decomp_out
    from .understanding import apply_relation_data_checks

    relation_evidence = apply_relation_data_checks(model, df)
    _dump(model_path, model)

    project = dict(ws.project)
    onboarding = dict(project.get("onboarding") or {})
    onboarding["E1_exploration"] = True
    onboarding["explored_at"] = today
    project["onboarding"] = onboarding
    _dump(ws_root / "project.yaml", project)

    card = render_card_yaml(model, depth=depth, lang=ws.lang)
    card_path = ws_root / "card.yaml"
    _dump(card_path, card)

    next_msg = (
        "入职 E1 已完成。向用户展示 card.yaml，收集答案后运行 confirm-card（E2）。"
        if ws.lang == "zh"
        else "Onboarding E1 done. Show the user card.yaml, then run confirm-card (E2) with their answers."
    )
    return {
        "exploration": marker,
        "industry": model["industry"],
        "families": list(families_out),
        "grain_suspect": gs,
        "exclusive_additive": closure_evidence,
        "relation_evidence": relation_evidence,
        "card": str(card_path.resolve()),
        "problems": [],
        "next": next_msg,
        "confirm_card": next_after_explore(ws.lang),
    }


def next_after_intake_confirm(lang: str) -> str:
    if lang == "zh":
        return "运行 explore --workspace <目录> --file exploration.yaml [--depth full|minimal]；再 confirm-card 完成 E2"
    return "run explore --workspace <dir> --file exploration.yaml [--depth full|minimal], then confirm-card for E2"


def next_after_explore(lang: str) -> str:
    if lang == "zh":
        return "向用户展示 card.yaml，写入 answers.yaml 后运行 confirm-card --workspace <目录> --answers answers.yaml"
    return "show the user card.yaml, then confirm-card --workspace <dir> --answers answers.yaml"