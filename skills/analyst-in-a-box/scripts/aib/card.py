"""E2 hypothesis card: definition hash, data fingerprint, and run gate (onboarding / 入职)."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pandas as pd

from .workspace import Workspace

_CARD_STRIP_KEYS = frozenset({"source", "status", "approved_at", "pack_promoted"})


class CardNotApproved(ValueError):
    error_id = "card_not_approved"

    def __init__(self, reasons: list[str], *, message: str | None = None):
        self.reasons = list(reasons)
        super().__init__(message or f"error: {self.error_id}: {', '.join(self.reasons)}")


def _strip_for_definition(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_for_definition(v) for k, v in sorted(obj.items()) if k not in _CARD_STRIP_KEYS}
    if isinstance(obj, list):
        out = []
        for x in obj:
            if isinstance(x, dict) and x.get("id"):
                out.append(_strip_for_definition(x))
            else:
                out.append(_strip_for_definition(x))
        return out
    return obj


def card_definition_payload(model: dict) -> dict:
    """Canonical definition content for card_hash (never read card.yaml)."""
    must = model.get("must_answer") or {}

    def _conf_rank(item) -> int:
        if not isinstance(item, dict):
            return 1
        conf = str(item.get("confidence") or "medium").lower()
        return {"low": 0, "medium": 1, "high": 2}.get(conf, 1)

    ranked_must = {k: must[k] for k in sorted(must, key=lambda k: (_conf_rank(must[k]), k))}
    industry = model.get("industry") or {}
    ind_prior = {
        "options": list(industry.get("card_options") or []),
        "suggested": industry.get("suggested"),
        "template": industry.get("template"),
    }
    route_col = None
    for col, meta in (model.get("dimension_fields") or {}).items():
        if col == "route" or (isinstance(meta, dict) and meta.get("route_hint")):
            route_col = col
            break
    if route_col is None:
        geo = (model.get("families") or {}).get("geography") or {}
        cols = geo.get("columns") or []
        if cols:
            route_col = cols[0]
    payload = {
        "purpose": _strip_for_definition(model.get("purpose")),
        "process": _strip_for_definition(model.get("process")),
        "must_answer": _strip_for_definition(ranked_must),
        "industry_prior": ind_prior,
        "families": _strip_for_definition(model.get("families")),
        "decompositions": _strip_for_definition(model.get("decompositions")),
        "route": route_col,
        "most_uncertain": most_uncertain_items(model, limit=3),
        "premortem": _strip_for_definition(model.get("premortem")),
        "relations": _strip_for_definition(model.get("relations")),
    }
    return payload


def _canonical_hash(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def card_hash(model: dict) -> str:
    return _canonical_hash(card_definition_payload(model))


def most_uncertain_items(model: dict, *, limit: int = 3) -> list[dict]:
    scored: list[tuple[int, str, dict]] = []
    rank = {"low": 0, "medium": 1, "high": 2}

    def add(kind: str, iid: str, item: dict):
        if not isinstance(item, dict):
            return
        conf = str(item.get("confidence") or "medium").lower()
        scored.append((rank.get(conf, 1), f"{kind}:{iid}", item))

    for key, item in (model.get("must_answer") or {}).items():
        add("must", key, item)
    for fid, fam in (model.get("families") or {}).items():
        if isinstance(fam, dict):
            add("family", fid, fam)
    for rel in model.get("relations") or []:
        if isinstance(rel, dict):
            rid = f"{rel.get('a')}~{rel.get('b')}"
            add("relation", rid, rel)
    scored.sort(key=lambda x: (x[0], x[1]))
    out = []
    for _, iid, item in scored[:limit]:
        out.append({"id": iid, "confidence": item.get("confidence"), "label": item.get("definition") or item.get("answer")})
    return out


def _main_source_name(ws: Workspace) -> str | None:
    specs = ws.project.get("sources") or {}
    return next(iter(specs), None) if specs else None


def data_fingerprint(ws: Workspace) -> dict:
    name = _main_source_name(ws)
    if not name:
        return {"columns_hash": None, "data_hash": None, "row_count": 0}
    spec = ws.project["sources"][name]
    path = ws.root / spec.get("path", "")
    df = ws.sources.frame(name)
    cols = [{"name": str(c), "dtype": str(df[c].dtype)} for c in df.columns]
    col_payload = json.dumps(cols, ensure_ascii=False, sort_keys=True)
    columns_hash = hashlib.sha256(col_payload.encode("utf-8")).hexdigest()[:12]
    data_hash = hashlib.sha256(path.read_bytes()).hexdigest()[:12] if path.is_file() else None
    return {"columns_hash": columns_hash, "data_hash": data_hash, "row_count": int(len(df))}


def workspace_explored(ws: Workspace) -> bool:
    if isinstance(ws.model.get("exploration"), dict):
        return True
    onboard = (ws.project.get("onboarding") or {})
    return bool(onboard.get("E1_exploration"))


def check_card_gate(
    ws: Workspace,
    config: dict,
    *,
    gate_caller: str | None = None,
) -> dict:
    """Return card block for record.json; raise CardNotApproved when the gate blocks."""
    if not workspace_explored(ws):
        return {
            "state": "absent",
            "reason": "no exploration",
            "approved_at": None,
            "card_hash": None,
            "data_changed_since_approval": False,
            "exempt_reason": None,
        }

    if config.get("gate") == "regress":
        if gate_caller != "regress":
            raise CardNotApproved(
                ["regress_gate_requires_regress_command"],
                message="error: card_not_approved: gate=regress is only allowed from evolve.regress",
            )
        fp = data_fingerprint(ws)
        approval = ws.model.get("card_approval") or {}
        return {
            "state": "exempt",
            "approved_at": approval.get("approved_at"),
            "card_hash": approval.get("card_hash"),
            "data_changed_since_approval": bool(
                approval and fp.get("data_hash") and approval.get("data_hash") != fp["data_hash"]
            ),
            "exempt_reason": "regress",
        }

    fp = data_fingerprint(ws)
    cur_hash = card_hash(ws.model)
    approval = ws.model.get("card_approval")
    reasons: list[str] = []
    if not approval or not approval.get("approved_at"):
        reasons.append("not_approved")
    else:
        if approval.get("card_hash") != cur_hash:
            reasons.append("definitions_changed")
        if approval.get("columns_hash") != fp.get("columns_hash"):
            reasons.append("columns_changed")

    data_changed = False
    if approval and fp.get("data_hash") and approval.get("data_hash") != fp["data_hash"]:
        data_changed = True

    if reasons:
        raise CardNotApproved(reasons)

    return {
        "state": "approved",
        "approved_at": approval.get("approved_at"),
        "card_hash": cur_hash,
        "data_changed_since_approval": data_changed,
        "exempt_reason": None,
    }


def card_footer_line(card: dict, lang: str) -> str | None:
    if not card:
        return None
    state = card.get("state")
    if state == "absent":
        return (
            "假设卡：未经过入职探查，分析没有经过「确认建网」的方向把关。"
            if lang == "zh"
            else "Hypothesis card: no onboarding exploration; the analysis skipped the direction check in Confirm the map."
        )
    if state == "exempt":
        return (
            "假设卡：回归重放免去「确认建网」的把关。"
            if lang == "zh"
            else "Hypothesis card: regression replay is exempt from the Confirm the map check."
        )
    if state == "approved":
        flag = "（数据自确认后有变）" if card.get("data_changed_since_approval") else ""
        flag_en = " (data changed since approval)" if card.get("data_changed_since_approval") else ""
        return (
            f"假设卡：方向已确认（{card.get('approved_at')}）{flag}"
            if lang == "zh"
            else f"Hypothesis card: direction approved ({card.get('approved_at')}){flag_en}"
        )
    return None


def append_card_footer(lines: list[str], card: dict | None, lang: str) -> None:
    line = card_footer_line(card or {}, lang)
    if line:
        lines.append(line)


def suggestion_match_footer_line(ws: Workspace | Path | str | None, lang: str) -> str | None:
    """Report footer: matches suggestion N / chosen by hand M, from intake answers vs draft suggestions."""
    if ws is None:
        return None
    root = Path(ws.root if isinstance(ws, Workspace) else ws)
    intake_path = root / "intake.json"
    draft_path = root / "draft.json"
    if not intake_path.exists() or not draft_path.exists():
        return None
    try:
        intake = json.loads(intake_path.read_text(encoding="utf-8"))
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    answers = intake.get("answers") if isinstance(intake, dict) else None
    questions = draft.get("questions") if isinstance(draft, dict) else None
    if not isinstance(answers, dict) or not isinstance(questions, list):
        return None
    if not any(isinstance(q, dict) and q.get("suggested") is not None for q in questions):
        return None
    from .workspace import suggestion_match_counts, suggestion_match_line
    n, m = suggestion_match_counts(questions, answers)
    return suggestion_match_line(n, m, lang)


def append_suggestion_match_footer(lines: list[str], ws: Workspace | Path | str | None, lang: str) -> None:
    line = suggestion_match_footer_line(ws, lang)
    if line:
        lines.append(line)


def card_not_approved_message(reasons: list[str], lang: str) -> str:
    zh = lang == "zh"
    reason_text = ", ".join(reasons)
    if zh:
        return f"假设卡尚未通过 E2 方向确认（{reason_text}）。请先运行 confirm-card，再执行 run。"
    return f"The hypothesis card is not approved for E2 direction ({reason_text}). Run confirm-card before run."