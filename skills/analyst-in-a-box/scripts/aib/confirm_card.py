"""E2 confirm-card: store the user's answers in model.yaml exactly as given; never read card.yaml back.

An item is confirmed or rejected only by the structured boolean field `confirmed` (true / false). The words a person
wrote are stored as written for the reader and are never matched against any word list."""

from __future__ import annotations

import datetime as dt
from copy import deepcopy
from pathlib import Path

import yaml

from . import explore
from .workspace import Workspace, user_source

_CARD_KEY = "card"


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


_ONLY_BOOLEAN = ("only a boolean true or false in the confirmed field counts; anything else leaves the item as it "
                 "was. The reply is kept as received for the reader to interpret.")


def _word(raw) -> str | None:
    """The action name of a mapping answer, when it has one. Used only to find a structured edit; never for a verdict."""
    word = raw.get("action") if isinstance(raw, dict) else None
    return None if word is None else str(word).strip()


def _received(raw) -> tuple[bool | None, dict]:
    """Read the one structured field that confirms: "confirmed" inside a mapping answer. Returns (decision, evidence).
    The decision is True or False only for a real boolean; for anything else, or no field at all, it is None. No
    wording is ever read. The evidence says what arrived."""
    if isinstance(raw, dict) and "confirmed" in raw:
        value = raw["confirmed"]
        decision = value if isinstance(value, bool) else None
        got = {"field": "confirmed", "value": repr(value), "type": type(value).__name__}
    else:
        decision = None
        got = {"field": None, "value": repr(raw), "type": type(raw).__name__}
    # YAML reads an unquoted yes/no as a boolean, so a word may arrive as a bool: say what type every part had
    got["field_types"] = {k: type(v).__name__ for k, v in raw.items()} if isinstance(raw, dict) else None
    return decision, {"confirmed": decision, "received": got, "note": _ONLY_BOOLEAN}


def _quote_of(raw) -> str | None:
    """The user's own text only; nothing is made up when they gave none."""
    if isinstance(raw, dict):
        for k in ("quote", "text"):
            if isinstance(raw.get(k), str) and raw[k]:
                return raw[k]
        return None
    return raw if isinstance(raw, str) and raw else None


def _answer(item: dict | None, raw, today: str) -> tuple[dict, bool]:
    """Return (item with the answer stored, whether it was an edit). The original answer is always kept under `answered`.
    The status changes only when the structured `confirmed` field is a boolean."""
    out = deepcopy(item) if isinstance(item, dict) else {}
    word = _word(raw)
    edit = word is not None and word.lower() == "edit"
    if edit and isinstance(raw, dict):
        for k, v in raw.items():
            if k not in ("action", "quote", "answered"):
                out[k] = deepcopy(v)
    out["answered"] = deepcopy(raw)
    decision, _evidence = _received(raw)
    if decision is not None:
        out["status"] = "confirmed" if decision else "rejected"
        out["source"] = user_source(_quote_of(raw), today)
    return out, edit


def confirm_card(workspace: str | Path, answers: dict) -> dict:
    ws = Workspace(workspace)
    if not isinstance(answers, dict):
        raise ConfirmCardError("answers_invalid", "answers must be a mapping")

    model_path = ws.root / "model.yaml"
    model = _read_model(model_path)

    today = _today()
    edited = False
    unhandled: list[str] = []
    received = {k: _received(v)[1] for k, v in answers.items() if k != "quote"}
    card_answer = answers.get(_CARD_KEY)
    top_quote = answers.get("quote")

    # the industry answer is only recorded; no template is applied
    if "industry" in answers:
        raw = answers["industry"]
        ind = deepcopy(model.get("industry") or {})
        selected = (raw.get("select") or raw.get("value")) if isinstance(raw, dict) else raw
        if selected:
            ind["selected"] = selected
            ind["subtype"] = selected
        model["industry"], was_edit = _answer(ind, raw, today)
        edited = edited or was_edit

    for key, raw in answers.items():
        if key in (_CARD_KEY, "industry", "quote"):
            continue
        if key.startswith("must:"):
            name = key.split(":", 1)[1]
            must = model.setdefault("must_answer", {})
            must[name], was_edit = _answer(must.get(name) or {}, raw, today)
        elif key.startswith("family:"):
            fid = key.split(":", 1)[1]
            fams = model.setdefault("families", {})
            fams[fid], was_edit = _answer(fams.get(fid) or {"id": fid}, raw, today)
        elif key.startswith("relation:"):
            rid = key.split(":", 1)[1]
            rels = model.setdefault("relations", [])
            if not isinstance(rels, list):
                rels = []
                model["relations"] = rels
            found = next((i for i, rel in enumerate(rels)
                          if isinstance(rel, dict) and f"{rel.get('a')}~{rel.get('b')}" == rid), None)
            item = rels[found] if found is not None else {"a": rid.split("~")[0], "b": rid.split("~")[-1]}
            new_item, was_edit = _answer(item, raw, today)
            if found is not None:
                rels[found] = new_item
            else:
                rels.append(new_item)
        elif key.startswith("decomp:"):
            did = key.split(":", 1)[1]
            decomps = model.setdefault("decompositions", [])
            if not isinstance(decomps, list):
                decomps = []
                model["decompositions"] = decomps
            found = next((i for i, d in enumerate(decomps) if isinstance(d, dict) and d.get("id") == did), None)
            new_item, was_edit = _answer(decomps[found] if found is not None else {"id": did}, raw, today)
            if found is not None:
                decomps[found] = new_item
            else:
                decomps.append(new_item)
        elif key == "route":
            dims = model.setdefault("dimension_fields", {})
            col = raw.get("column") if isinstance(raw, dict) else "route"
            dims[col], was_edit = _answer(dims.get(col) or {"column": col}, raw, today)
        else:
            unhandled.append(key)  # the rest of the batch is still stored
            continue
        edited = edited or was_edit

    if card_answer is not None and card_answer not in ("approve_direction", {"action": "approve_direction"}) and not (
            isinstance(card_answer, dict) and card_answer.get("action") == "approve_direction"):
        # any other card-level answer is kept as received, unconfirmed; it archives no direction
        model["card_answered"] = {"answered": deepcopy(card_answer), "date": today}

    approve_direction = card_answer in ("approve_direction", {"action": "approve_direction"})
    quote = top_quote
    if isinstance(card_answer, dict):
        approve_direction = card_answer.get("action") == "approve_direction"
        quote = card_answer.get("quote") or quote
    if approve_direction:
        # pure archive: when the user confirmed the direction and what they said; it blocks nothing and rewrites nothing
        model["direction_confirmation"] = {"confirmed_at": today, "quote": quote}
        project = dict(ws.project)
        onboarding = dict(project.get("onboarding") or {})
        onboarding["E2_confirmed"] = True
        onboarding["confirmed_at"] = today
        project["onboarding"] = onboarding
        _dump(ws.root / "project.yaml", project)

    _dump(model_path, model)

    next_msg = (
        "入职 E2 完成。可以运行分析（run）；P2 会把此网络当作优先路径。"
        if ws.lang == "zh"
        else "Onboarding E2 done. You can run analysis; P2 will treat this network as the high-priority route."
    )
    return {
        "direction_confirmation": model.get("direction_confirmation"),
        "edited": edited,
        "unhandled_keys": unhandled,
        "received": received,
        "approve_direction": bool(approve_direction),
        "industry": model.get("industry"),
        "next": next_msg,
    }