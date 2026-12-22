"""E1 explore (onboarding / 入职): load exploration.yaml, validate, store draft network in model.yaml, render card.yaml."""

from __future__ import annotations

import datetime as dt
import json
import math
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

FAMILY_IDS = {"time", "geography", "channel", "people", "product", "other", "data_quality"}
RELATION_KINDS = {"same", "derived", "exclusive_additive"}
MUST_ANSWER_KEYS = {"grain", "key", "time_definition", "amount_definition", "status_meaning"}
MAX_DIM_VALUES = 50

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

TEMPLATE_TO_CARD = {"retail": "retail e-commerce", "travel": "travel", "saas": "saas"}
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


def other_cap(n_eligible: int) -> int:
    return max(3, int(math.floor(0.25 * n_eligible)))


def cut_eligible(df: pd.DataFrame, key_cols: list, measure_cols: list, date_cols: list,
                 workspace=None) -> list[str]:
    """Old workspaces keep the 50-value cap. Landing workspaces drop only keys / id-like columns."""
    if workspace is not None:
        from .assemble import has_landing, cut_eligible as landing_cut
        if has_landing(workspace):
            return landing_cut(df, key_cols, measure_cols, date_cols, workspace=workspace)
    skip = set(key_cols) | set(measure_cols) | set(date_cols)
    out = []
    for c in df.columns:
        if c in skip:
            continue
        n = df[c].dropna().nunique()
        if 2 <= n <= MAX_DIM_VALUES:
            out.append(c)
    return out


def _measure_cols(df: pd.DataFrame, key_cols: list, date_cols: list) -> list[str]:
    measure_cols = [c for c in df.columns if c.lower() in {"amount", "fare", "tuition", "revenue", "spend"}]
    if not measure_cols:
        for c in df.columns:
            if c in key_cols or c in date_cols:
                continue
            if pd.api.types.is_numeric_dtype(df[c]):
                measure_cols.append(c)
                break
    return measure_cols


def _date_cols(families: dict) -> list[str]:
    date_cols = []
    time_fam = families.get("time") or {}
    if isinstance(time_fam, dict):
        date_cols.extend(time_fam.get("columns") or [])
        if time_fam.get("chosen_date"):
            date_cols.append(time_fam["chosen_date"])
    return list(dict.fromkeys(date_cols))


def _text_blob(df: pd.DataFrame, exploration: dict) -> str:
    parts = [
        str((exploration.get("process") or {}).get("why") or ""),
        json.dumps(exploration.get("must_answer") or {}, ensure_ascii=False, default=str),
        " ".join(map(str, df.columns)),
    ]
    for c in df.columns:
        parts.append(" ".join(df[c].dropna().astype(str).head(30).tolist()))
    return " ".join(parts).lower()


def score_industry_pack(pack: dict, blob: str) -> int:
    return sum(1 for sig in pack.get("signals") or [] if str(sig).lower() in blob)


def infer_industry(df: pd.DataFrame, exploration: dict | None, packs: dict[str, dict] | None = None) -> dict:
    """Mid-probe industry card field; at most one suggested option (inferred)."""
    packs = packs or load_industry_packs()
    ind = dict(exploration.get("industry") or {}) if exploration else {}
    blob = _text_blob(df, exploration or {})
    scores = {pid: score_industry_pack(packs[pid], blob) for pid in packs if pid != "generic"}
    best_id, best_score = None, 0
    for pid, sc in scores.items():
        if sc > best_score:
            best_id, best_score = pid, sc
    template = ind.get("template") or (best_id if best_score >= 2 else "generic")
    subtype = ind.get("subtype")
    confidence = ind.get("confidence")
    if confidence is None:
        if best_score >= 4:
            confidence = "high"
        elif best_score >= 2:
            confidence = "medium"
        else:
            confidence = "low"
    suggested = None
    if confidence in ("high", "medium") and subtype in INDUSTRY_CARD_OPTIONS:
        suggested = subtype
    elif confidence in ("high", "medium") and template in TEMPLATE_TO_CARD:
        suggested = TEMPLATE_TO_CARD[template]
    return {
        **ind,
        "template": template,
        "card_options": list(INDUSTRY_CARD_OPTIONS),
        "suggested": suggested,
        "status": ind.get("status") or "proposed",
        "source": ind.get("source") or {"kind": "inferred", "by": "agent"},
    }


def apply_industry_pack(
    selected: str | None,
    exploration: dict,
    packs: dict[str, dict] | None = None,
    families_catalog: dict | None = None,
) -> dict:
    """Apply pack only after user select on confirm-card (E2). Unset / none = no pack."""
    packs = packs or load_industry_packs()
    families_catalog = families_catalog or load_families_catalog()
    exp = deepcopy(exploration)
    if not selected or selected in ("none / not sure", "", "generic", "unset"):
        exp.setdefault("probe_order", list((packs.get("generic") or {}).get("family_order") or []))
        return exp
    pack_id = PACK_SELECT_TO_ID.get(selected, selected)
    pack = packs.get(pack_id) or packs.get("generic") or {}
    exp["probe_order"] = list(pack.get("family_order") or packs["generic"]["family_order"])
    slots = pack.get("candidate_slots") or {}
    families = exp.get("families") or {}
    for fid, fam in list(families.items()):
        if not isinstance(fam, dict):
            continue
        promote = list((slots.get(fid) or {}).get("promote") or [])
        if not promote:
            continue
        cols = list(fam.get("columns") or [])
        front = [c for c in promote if c in cols]
        rest = [c for c in cols if c not in front]
        fam["columns"] = front + rest
        fam["pack_promoted"] = front
        families[fid] = fam
    exp["families"] = families
    # six-question families remain: pack never drops a family from the catalog order
    exp["family_catalog"] = {fid: families_catalog[fid] for fid in families_catalog if fid in FAMILY_IDS}
    return exp


def default_probe_order(packs: dict[str, dict] | None = None) -> list[str]:
    packs = packs or load_industry_packs()
    return list((packs.get("generic") or {}).get("family_order") or list(FAMILY_IDS))


def validate_exploration(df: pd.DataFrame, exploration: dict, workspace=None) -> list[str]:
    """Return problem strings; empty means ok. Pass workspace so landing drops the 50-value cap."""
    problems = []
    if not isinstance(exploration, dict):
        return ["exploration must be a mapping"]

    for req in ("process", "must_answer", "premortem"):
        if req not in exploration:
            problems.append(f"missing required field {req}")

    process = exploration.get("process") or {}
    key_cols = list(process.get("key") or [])
    must = exploration.get("must_answer") or {}
    if isinstance(must, dict) and not MUST_ANSWER_KEYS.issubset(set(must)):
        problems.append(f"must_answer missing keys {sorted(MUST_ANSWER_KEYS - set(must))}")

    families = exploration.get("families") or {}
    for fid, fam in families.items():
        if fid not in FAMILY_IDS and not (isinstance(fam, dict) and fam.get("custom") is True):
            problems.append(f"unknown family id {fid} without custom: true")
        if not isinstance(fam, dict):
            problems.append(f"family {fid} must be a mapping")
            continue
        if fid not in FAMILY_IDS and fam.get("custom") is True:
            if not fam.get("label") or not fam.get("six_q"):
                problems.append(f"custom family {fid} needs label and six_q")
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

    date_cols = _date_cols(families)
    measure_cols = _measure_cols(df, key_cols, date_cols)
    eligible = cut_eligible(df, key_cols, measure_cols, date_cols, workspace=workspace)
    cap = other_cap(len(eligible))
    other = families.get("other") or {}
    other_cols = [c for c in (other.get("columns") or []) if c in eligible]
    if len(other_cols) > cap:
        problems.append(f"other_too_large: {other_cols} (cap={cap}, N={len(eligible)})")

    for rel in exploration.get("relations") or []:
        problems.extend(_relation_problems(df, rel, prefix="top-level"))

    return problems


def _relation_problems(df: pd.DataFrame, rel: dict | None, prefix: str) -> list[str]:
    out = []
    if not isinstance(rel, dict):
        return [f"{prefix}: relation must be a mapping"]
    kind = rel.get("kind")
    if kind not in RELATION_KINDS:
        out.append(f"{prefix}: relation kind {kind!r} not in {sorted(RELATION_KINDS)}")
        return out
    for side in ("a", "b"):
        col = rel.get(side)
        if col and col not in df.columns:
            out.append(f"{prefix}: relation references missing column {col}")
    if kind == "exclusive_additive":
        whole = rel.get("whole")
        parts = list(rel.get("parts") or [])
        if whole and whole in df.columns and parts:
            if not all(p in df.columns for p in parts):
                out.append(f"{prefix}: exclusive_additive parts must exist on table")
            else:
                lhs = pd.to_numeric(df[whole], errors="coerce")
                rhs = sum(pd.to_numeric(df[p], errors="coerce").fillna(0) for p in parts)
                gap = float((lhs - rhs).abs().max())
                scale = max(1.0, float(lhs.abs().max()), float(rhs.abs().max()))
                if gap > REL_TOL * scale:
                    out.append(f"{prefix}: exclusive_additive closure gap {gap} exceeds tolerance")
    return out


def grain_suspect(df: pd.DataFrame, key_cols: list, must_answer: dict) -> bool:
    """Key declared unique in must_answer but duplicates exist in data."""
    key_item = must_answer.get("key") or {}
    key_ans = key_item.get("evidence") or ""
    key_label = key_item.get("answer")
    if isinstance(key_label, dict):
        key_label = " ".join(str(key_label.get(k) or "") for k in ("en", "zh"))
    claim = f"{key_ans} {key_label}"
    if "unique" not in str(claim).lower():
        return False
    for c in key_cols:
        if c in df.columns and df[c].notna().any() and not df[c].is_unique:
            return True
    return False


def _inferred_source() -> dict:
    return {"kind": "inferred", "by": "agent"}


def _stamp_item(item: dict) -> dict:
    out = deepcopy(item)
    out.setdefault("source", _inferred_source())
    out.setdefault("status", "proposed")
    return out


def _merge_preserve_confirmed(old: dict | list | None, new: dict | list | None):
    """Re-run explore: confirmed dict entries and list items are not overwritten."""
    if isinstance(old, dict) and isinstance(new, dict):
        if old.get("status") == "confirmed":
            return deepcopy(old)
        out = {}
        for k, v in new.items():
            prev = old.get(k)
            if isinstance(prev, dict) and prev.get("status") == "confirmed":
                out[k] = prev
            elif isinstance(v, dict):
                out[k] = _merge_preserve_confirmed(prev if isinstance(prev, dict) else {}, v)
            else:
                out[k] = v
        for k, v in old.items():
            if k not in out and isinstance(v, dict) and v.get("status") == "confirmed":
                out[k] = v
        return out
    if isinstance(old, list) and isinstance(new, list):
        by_id = {x.get("id"): x for x in old if isinstance(x, dict) and x.get("id") and x.get("status") == "confirmed"}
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
                out.append(_stamp_item(item))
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
                 "note": {"en": "Pack applies only after you select an option on confirm-card.",
                          "zh": "仅当你在 confirm-card 里选中行业选项后才套用行业包。"},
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
                 "en": "Run confirm-card --workspace <dir> --answers answers.yaml (card: approve_direction or not_yet; per-item confirm|edit|unknown).",
                 "zh": "运行 confirm-card --workspace <目录> --answers answers.yaml（card: approve_direction 或 not_yet；条目 confirm|edit|unknown）。",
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
    problems = validate_exploration(df, exploration, workspace=ws_root)
    if problems:
        err_id = "other_too_large" if any("other_too_large" in p for p in problems) else "exploration_invalid"
        raise ExploreError(err_id, "; ".join(problems), details=problems)

    process = exploration.get("process") or {}
    key_cols = list(process.get("key") or [])
    must_answer = exploration.get("must_answer") or {}
    gs = grain_suspect(df, key_cols, must_answer)

    industry = infer_industry(df, exploration)
    exploration = {**exploration, "industry": industry}
    exploration["probe_order"] = default_probe_order()

    model_path = ws_root / "model.yaml"
    old_model = _read_yaml(model_path) if model_path.exists() else {}

    families_in = exploration.get("families") or {}
    families_out = {}
    for fid, fam in families_in.items():
        stamped = _stamp_item(fam if isinstance(fam, dict) else {"columns": []})
        stamped["id"] = fid
        prev = (old_model.get("families") or {}).get(fid)
        families_out[fid] = _merge_preserve_confirmed(prev or {}, stamped)

    dimension_fields = exploration.get("dimensions") or {}
    dim_out = {}
    for col, meta in dimension_fields.items():
        stamped = _stamp_item(meta if isinstance(meta, dict) else {})
        stamped["column"] = col
        prev = (old_model.get("dimension_fields") or {}).get(col)
        dim_out[col] = _merge_preserve_confirmed(prev or {}, stamped)

    decomp_in = exploration.get("decompositions") or []
    decomp_out = _merge_preserve_confirmed(old_model.get("decompositions"), [_stamp_item(d) for d in decomp_in])

    relations_in = exploration.get("relations") or []
    rel_out = _merge_preserve_confirmed(old_model.get("relations"), [_stamp_item(r) for r in relations_in])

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

    apply_relation_data_checks(model, df)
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
        "card": str(card_path.resolve()),
        "problems": [],
        "next": next_msg,
        "confirm_card": next_after_explore(ws.lang),
    }


def next_after_intake_confirm(lang: str, workspace=None) -> str:
    from .workspace import is_new_route
    if workspace is not None and is_new_route(workspace):
        if lang == "zh":
            return "可以自由学习这些表，或直接答题。"
        return "You can learn the tables freely, or answer a question directly."
    if lang == "zh":
        return "运行 explore --workspace <目录> --file exploration.yaml [--depth full|minimal]；再 confirm-card 完成 E2"
    return "run explore --workspace <dir> --file exploration.yaml [--depth full|minimal], then confirm-card for E2"


def next_after_explore(lang: str) -> str:
    if lang == "zh":
        return "向用户展示 card.yaml，写入 answers.yaml 后运行 confirm-card --workspace <目录> --answers answers.yaml"
    return "show the user card.yaml, then confirm-card --workspace <dir> --answers answers.yaml"