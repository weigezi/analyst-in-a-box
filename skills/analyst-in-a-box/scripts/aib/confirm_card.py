"""E2 confirm-card: apply user answers to model.yaml; never read card.yaml back."""

from __future__ import annotations

import datetime as dt
from copy import deepcopy
from pathlib import Path

import yaml

from . import explore
from .card import card_hash, data_fingerprint
from .explore import apply_industry_pack
from .workspace import ACCEPT_ALL_CONFIRMS, Workspace, default_source, user_source

_CARD_KEY = "card"
_ACTIONS = frozenset({"confirm", "edit", "unknown"})


class ConfirmCardError(ValueError):
    def __init__(self, error_id: str, message: str):
        self.error_id = error_id
        super().__init__(message)


def _read_model(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}


def _dump(path: Path, data: dict) -> None:
    explore._dump(path, data)


def _today() -> str:
    return dt.date.today().isoformat()


def _quote_for(key: str, action: str, raw) -> str:
    if isinstance(raw, dict) and raw.get("quote"):
        return str(raw["quote"])
    if action == "edit" and isinstance(raw, dict):
        return str(raw.get("text") or raw.get("definition") or raw)
    return f"{key}: {action}"


def _apply_action(item: dict, action: str, quote: str, today: str) -> dict:
    out = deepcopy(item) if isinstance(item, dict) else {}
    if action == "unknown":
        out["source"] = default_source("not answered; default", today)
        out["status"] = "proposed"
        return out
    out["source"] = user_source(quote, today)
    out["status"] = "confirmed"
    if action == "edit" and isinstance(item, dict):
        for k, v in item.items():
            if k not in ("source", "status"):
                out[k] = v
    return out


def _promote_all_inferred(model: dict, quote: str, today: str) -> None:
    for bucket in ("families", "dimension_fields", "relations", "decompositions"):
        block = model.get(bucket)
        if isinstance(block, dict):
            for key, item in block.items():
                if isinstance(item, dict) and (item.get("source") or {}).get("kind") == "inferred":
                    block[key] = _apply_action(item, "confirm", quote, today)
        elif isinstance(block, list):
            for i, item in enumerate(block):
                if isinstance(item, dict) and (item.get("source") or {}).get("kind") == "inferred":
                    block[i] = _apply_action(item, "confirm", quote, today)


def confirm_card(workspace: str | Path, answers: dict) -> dict:
    ws = Workspace(workspace)
    if not isinstance(answers, dict):
        raise ConfirmCardError("answers_invalid", "answers must be a mapping")

    model_path = ws.root / "model.yaml"
    model = _read_model(model_path)
    if not model.get("exploration"):
        raise ConfirmCardError("not_explored", "run explore (E1) before confirm-card")

    today = _today()
    edited = False
    card_answer = answers.get(_CARD_KEY)
    top_quote = answers.get("quote")

    # industry select applies pack only when set
    if "industry" in answers:
        raw = answers["industry"]
        if isinstance(raw, dict):
            selected = raw.get("select") or raw.get("value")
            action = raw.get("action") or "confirm"
        elif isinstance(raw, str) and raw in _ACTIONS:
            selected, action = None, raw
        else:
            selected, action = raw, "confirm"
        if action not in _ACTIONS:
            raise ConfirmCardError("invalid_action", f"industry action must be one of {sorted(_ACTIONS)}")
        ind = deepcopy(model.get("industry") or {})
        if selected and action != "unknown":
            ind["selected"] = selected
            ind["subtype"] = selected
        quote = _quote_for("industry", action, raw if isinstance(raw, dict) else {"value": raw})
        model["industry"] = _apply_action(ind, action, quote, today)
        if action == "edit":
            edited = True
        if selected and action in ("confirm", "edit"):
            exp_stub = {"families": model.get("families"), "industry": model["industry"]}
            packed = apply_industry_pack(selected, exp_stub)
            model["families"] = packed.get("families") or model.get("families")
            if packed.get("probe_order"):
                model.setdefault("exploration", {})["probe_order"] = packed["probe_order"]

    for key, raw in answers.items():
        if key in (_CARD_KEY, "industry", "quote"):
            continue
        if key.startswith("must:"):
            name = key.split(":", 1)[1]
            action = raw if isinstance(raw, str) else (raw.get("action") if isinstance(raw, dict) else "confirm")
            if action not in _ACTIONS:
                raise ConfirmCardError("invalid_action", f"{key} action invalid")
            must = model.setdefault("must_answer", {})
            item = must.get(name) or {}
            if action == "edit" and isinstance(raw, dict):
                item = {**item, **{k: v for k, v in raw.items() if k != "action"}}
                edited = True
            quote = _quote_for(key, action, raw)
            must[name] = _apply_action(item, action, quote, today)
            if action == "edit":
                edited = True
            continue

        if key.startswith("family:"):
            fid = key.split(":", 1)[1]
            action = raw if isinstance(raw, str) else (raw.get("action") if isinstance(raw, dict) else "confirm")
            if action not in _ACTIONS:
                raise ConfirmCardError("invalid_action", f"{key} action invalid")
            fams = model.setdefault("families", {})
            item = fams.get(fid) or {"id": fid}
            if action == "edit" and isinstance(raw, dict):
                item = {**item, **{k: v for k, v in raw.items() if k != "action"}}
                edited = True
            quote = _quote_for(key, action, raw)
            fams[fid] = _apply_action(item, action, quote, today)
            if action == "edit":
                edited = True
            continue

        if key.startswith("relation:"):
            rid = key.split(":", 1)[1]
            action = raw if isinstance(raw, str) else (raw.get("action") if isinstance(raw, dict) else "confirm")
            if action not in _ACTIONS:
                raise ConfirmCardError("invalid_action", f"{key} action invalid")
            rels = model.setdefault("relations", [])
            if not isinstance(rels, list):
                rels = []
                model["relations"] = rels
            found = None
            for i, rel in enumerate(rels):
                if isinstance(rel, dict) and f"{rel.get('a')}~{rel.get('b')}" == rid:
                    found = i
                    break
            item = rels[found] if found is not None else {"a": rid.split("~")[0], "b": rid.split("~")[1]}
            if action == "edit" and isinstance(raw, dict):
                item = {**item, **{k: v for k, v in raw.items() if k != "action"}}
                edited = True
            quote = _quote_for(key, action, raw)
            new_item = _apply_action(item, action, quote, today)
            if found is not None:
                rels[found] = new_item
            else:
                rels.append(new_item)
            if action == "edit":
                edited = True
            continue

        if key.startswith("decomp:"):
            did = key.split(":", 1)[1]
            action = raw if isinstance(raw, str) else (raw.get("action") if isinstance(raw, dict) else "confirm")
            if action not in _ACTIONS:
                raise ConfirmCardError("invalid_action", f"{key} action invalid")
            decomps = model.setdefault("decompositions", [])
            if not isinstance(decomps, list):
                decomps = []
                model["decompositions"] = decomps
            found = next((i for i, d in enumerate(decomps) if isinstance(d, dict) and d.get("id") == did), None)
            item = decomps[found] if found is not None else {"id": did}
            if action == "edit" and isinstance(raw, dict):
                item = {**item, **{k: v for k, v in raw.items() if k != "action"}}
                edited = True
            quote = _quote_for(key, action, raw)
            new_item = _apply_action(item, action, quote, today)
            if found is not None:
                decomps[found] = new_item
            else:
                decomps.append(new_item)
            if action == "edit":
                edited = True
            continue

        if key == "route":
            action = raw if isinstance(raw, str) else (raw.get("action") if isinstance(raw, dict) else "confirm")
            if action not in _ACTIONS:
                raise ConfirmCardError("invalid_action", "route action invalid")
            dims = model.setdefault("dimension_fields", {})
            col = raw.get("column") if isinstance(raw, dict) else "route"
            item = dims.get(col) or {"column": col}
            if action == "edit" and isinstance(raw, dict):
                item = {**item, **{k: v for k, v in raw.items() if k != "action"}}
                edited = True
            quote = _quote_for("route", action, raw)
            dims[col] = _apply_action(item, action, quote, today)
            if action == "edit":
                edited = True
            continue

        if key.startswith("candidate:"):
            cid = key.split(":", 1)[1]
            action = raw if isinstance(raw, str) else (raw.get("action") if isinstance(raw, dict) else "confirm")
            if action not in _ACTIONS:
                raise ConfirmCardError("invalid_action", f"{key} action invalid")
            world_path = ws.root / "world.yaml"
            world = _read_model(world_path) if world_path.exists() else {}
            cands = world.setdefault("candidates", [])
            if not isinstance(cands, list):
                cands = []
                world["candidates"] = cands
            found = next((i for i, c in enumerate(cands) if isinstance(c, dict) and c.get("id") == cid), None)
            item = cands[found] if found is not None else {"id": cid}
            if action == "edit" and isinstance(raw, dict):
                item = {**item, **{k: v for k, v in raw.items() if k != "action"}}
                edited = True
            quote = _quote_for(key, action, raw)
            new_item = _apply_action(item, action, quote, today)
            if found is not None:
                cands[found] = new_item
            else:
                cands.append(new_item)
            _dump(world_path, world)
            if action == "edit":
                edited = True
            continue

        raise ConfirmCardError("unknown_key", f"unrecognised answer key {key!r}")

    approve_direction = card_answer in ("approve_direction", {"action": "approve_direction"})
    quote = top_quote
    if isinstance(card_answer, dict):
        approve_direction = card_answer.get("action") == "approve_direction"
        quote = card_answer.get("quote") or quote
    if card_answer == "not_yet":
        model.pop("card_approval", None)
    elif approve_direction:
        if ACCEPT_ALL_CONFIRMS:
            _promote_all_inferred(model, quote or "approve direction (all confirms)", today)
        fp = data_fingerprint(ws)
        model["card_approval"] = {
            "approved_at": today,
            "card_hash": card_hash(model),
            "columns_hash": fp.get("columns_hash"),
            "data_hash": fp.get("data_hash"),
            "row_count": fp.get("row_count"),
            "quote": quote or "approve direction",
        }
        project = dict(ws.project)
        onboarding = dict(project.get("onboarding") or {})
        onboarding["E2_confirmed"] = True
        onboarding["confirmed_at"] = today
        project["onboarding"] = onboarding
        _dump(ws.root / "project.yaml", project)
    elif edited:
        model.pop("card_approval", None)

    _dump(model_path, model)

    next_msg = (
        "入职 E2 完成。可以运行分析（run）；P2 会把此网络当作优先路径。"
        if ws.lang == "zh"
        else "Onboarding E2 done. You can run analysis; P2 will treat this network as the high-priority route."
    )
    return {
        "card_approval": model.get("card_approval"),
        "edited": edited,
        "approve_direction": bool(approve_direction),
        "industry": model.get("industry"),
        "next": next_msg,
    }