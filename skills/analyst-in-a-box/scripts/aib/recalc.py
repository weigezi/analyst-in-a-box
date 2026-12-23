"""New-route source labels and a second pass that drops guessed or unconfirmed slices.

Judgement uses only recorded scope status/source/quote, whether a filter was passed at
run time, whether the question text contains the dimension or value, and followup slot
conditions. Column names and question content are not special-cased.
"""

from __future__ import annotations

import copy
import json
import math
import unicodedata
from pathlib import Path

from .workspace import Workspace, is_new_route

REL_TOL = 1e-9


def _blank_item(**kwargs) -> dict:
    item = {
        "item_type": None,
        "id": None,
        "dimension": None,
        "include": None,
        "exclude": None,
        "values": None,
        "origin": None,
        "source_kind": None,
        "status": None,
        "quote": None,
        "matched_in_question": None,
        "inherited_from": None,
        "parent_origin": None,
        "from_scope": None,
        "from_run": None,
        "slot": None,
        "overridden_by_drill_down": False,
        "removed_in_recalc": False,
    }
    item.update(kwargs)
    return item


def _norm_text(value) -> str:
    return unicodedata.normalize("NFKC", str(value)).strip().casefold()


def question_text(question) -> str | None:
    if question is None:
        return None
    if isinstance(question, dict):
        parts = [str(v) for v in question.values() if v is not None and str(v).strip()]
        text = " ".join(parts).strip()
        return text or None
    text = str(question).strip()
    return text or None


def question_given(config: dict) -> bool:
    return question_text(config.get("question")) is not None


def value_set(value) -> frozenset:
    if value is None:
        return frozenset()
    if isinstance(value, (list, tuple, set)):
        return frozenset(value)
    return frozenset([value])


def values_equal(left, right) -> bool:
    return value_set(left) == value_set(right)


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def scope_is_confirmed_with_quote(scope: dict | None) -> bool:
    if not isinstance(scope, dict):
        return False
    src = scope.get("source") if isinstance(scope.get("source"), dict) else {}
    quote = src.get("quote")
    return (
        scope.get("status") == "confirmed"
        and src.get("kind") == "user"
        and isinstance(quote, str)
        and bool(quote.strip())
    )


def scope_origin(scope: dict | None) -> str:
    return "confirmed_with_quote" if scope_is_confirmed_with_quote(scope) else "guessed"


def _scope_record(ws: Workspace, scope_id: str | None) -> dict | None:
    if not scope_id:
        return None
    scopes = (ws.model.get("scopes") or {})
    item = scopes.get(scope_id)
    return item if isinstance(item, dict) else None


def _label_candidates(ws: Workspace, dim: str) -> list[str]:
    spec = (ws.dimensions or {}).get(dim) or {}
    label = spec.get("label")
    out = []
    if isinstance(label, dict):
        out.extend(str(v) for v in label.values() if v is not None)
    elif label is not None:
        out.append(str(label))
    return out


def _filter_candidates(ws: Workspace, dim: str, values) -> list[str]:
    cands = [str(dim)]
    cands.extend(_label_candidates(ws, dim))
    for val in _as_list(values):
        cands.append(str(val))
    return [c for c in cands if str(c).strip()]


def match_in_question(ws: Workspace, dim: str, values, question: str | None) -> str | None:
    if not question:
        return None
    hay = _norm_text(question)
    if not hay:
        return None
    for cand in _filter_candidates(ws, dim, values):
        needle = _norm_text(cand)
        if needle and needle in hay:
            return cand
    return None


def _parent_record(followup_from) -> dict:
    return json.loads((Path(followup_from) / "record.json").read_text(encoding="utf-8"))


def _parent_is_followup(rec: dict) -> bool:
    cfg = rec.get("config") or {}
    return cfg.get("parent_run") is not None


def _parent_filter_map(rec: dict) -> dict:
    return dict((rec.get("config") or {}).get("filters") or {})


def previous_own_filter_dims(parent: dict) -> tuple[set[str], bool]:
    """Return (U, parent_missing_sources)."""
    filters = _parent_filter_map(parent)
    sources = parent.get("sources_used")
    missing = not isinstance(sources, list)
    if not _parent_is_followup(parent):
        return set(filters), missing
    if missing:
        return set(filters), True
    owned = set()
    for item in sources:
        if item.get("item_type") in ("filter", "drill_down") and item.get("from_scope") is None:
            if item.get("dimension"):
                owned.add(item["dimension"])
    return owned, False


def _parent_value(parent: dict, dim: str):
    sources = parent.get("sources_used")
    if isinstance(sources, list):
        for item in sources:
            if item.get("dimension") == dim and not item.get("overridden_by_drill_down"):
                if item.get("item_type") in ("filter", "drill_down"):
                    return item.get("values")
    return _parent_filter_map(parent).get(dim)


def _scope_include(scope: dict | None) -> dict:
    if not isinstance(scope, dict):
        return {}
    return dict(scope.get("include") or {})


def parent_scope_include(parent: dict) -> dict:
    """Include that was in effect on the parent run, not the model as it stands now."""
    sources = parent.get("sources_used")
    if isinstance(sources, list):
        for item in sources:
            if item.get("item_type") == "scope":
                return dict(item.get("include") or {})
    scope_id = (parent.get("config") or {}).get("scope")
    if not scope_id:
        return {}
    owned, _ = previous_own_filter_dims(parent)
    cfg_filters = _parent_filter_map(parent)
    out = {}
    for dim, val in dict(parent.get("filters") or {}).items():
        if dim not in owned and dim not in cfg_filters:
            out[dim] = val
        elif dim not in cfg_filters:
            out[dim] = val
    return out


def replay_followup_filters(parent: dict, slot_id: str | None, dimensions: list | None) -> dict:
    """Rebuild followup filters with the same steps as followup.config, without changing that return value."""
    old = parent["config"]
    if not slot_id:
        filters = dict(old.get("filters") or {})
        if old.get("compare"):
            side_dim = next((c.get("side_dimension") for c in parent.get("cuts") or [] if c.get("side_dimension")), None)
            filters.pop(side_dim, None)
        return filters
    slot = next((x for x in parent.get("slots") or [] if x.get("id") == slot_id), None)
    if slot is None:
        raise ValueError(f"slot {slot_id} missing from parent record")
    filters = dict(old.get("filters") or {})
    filters.update(slot.get("filters") or {})
    filters.update({d: v for d, v in slot.get("path") or []})
    filters[slot["dimension"]] = slot["value"]
    for d, v in slot.get("extra") or []:
        filters.setdefault(d, v)
    if old.get("compare"):
        side_dim = next((c.get("side_dimension") for c in parent.get("cuts") or [] if c.get("side_dimension")), None)
        filters.pop(side_dim, None)
    return filters


def identify_drill_dims(ws: Workspace, parent: dict, config: dict) -> set[str]:
    slot_id = config.get("parent_slot")
    replayed = replay_followup_filters(parent, slot_id, config.get("dimensions"))
    actual = dict(config.get("filters") or {})
    if {k: value_set(v) for k, v in replayed.items()} != {k: value_set(v) for k, v in actual.items()}:
        raise RuntimeError("followup filter replay does not match followup.config")
    if not slot_id:
        return set()
    owned, missing_sources = previous_own_filter_dims(parent)
    parent_include = parent_scope_include(parent)
    current_scope = _scope_record(ws, config.get("scope"))
    current_include = _scope_include(current_scope)
    candidates = set()
    for dim, val in actual.items():
        if dim not in owned:
            candidates.add(dim)
        elif not values_equal(val, _parent_value(parent, dim)):
            candidates.add(dim)
    drill = set()
    parent_cfg_filters = _parent_filter_map(parent)
    for dim in candidates:
        cur_val = actual.get(dim)
        in_parent_inc = dim in parent_include
        in_current_inc = dim in current_include
        parent_inc_val = parent_include.get(dim) if in_parent_inc else None
        unchanged_scope_copy = (
            (in_parent_inc or in_current_inc)
            and in_parent_inc
            and values_equal(cur_val, parent_inc_val)
        )
        if unchanged_scope_copy:
            continue
        if missing_sources and dim in parent_cfg_filters and values_equal(cur_val, parent_cfg_filters.get(dim)):
            continue
        drill.add(dim)
    return drill


def _find_parent_source(parent: dict, dim: str, values) -> dict | None:
    sources = parent.get("sources_used")
    if not isinstance(sources, list):
        return None
    for item in sources:
        if item.get("dimension") != dim:
            continue
        if item.get("from_scope") is not None:
            continue
        if item.get("overridden_by_drill_down"):
            continue
        if item.get("item_type") not in ("filter", "drill_down"):
            continue
        if values_equal(item.get("values"), values):
            return item
    return None


def _scope_item(ws: Workspace, scope_id: str) -> dict:
    rec = _scope_record(ws, scope_id) or {}
    src = rec.get("source") if isinstance(rec.get("source"), dict) else {}
    origin = scope_origin(rec)
    quote = src.get("quote") if origin == "confirmed_with_quote" else None
    return _blank_item(
        item_type="scope",
        id=scope_id,
        include=dict(rec.get("include") or {}),
        exclude=dict(rec.get("exclude") or {}),
        origin=origin,
        source_kind=src.get("kind"),
        status=rec.get("status"),
        quote=quote if isinstance(quote, str) else None,
    )


def classify_sources(ws: Workspace, s: dict, followup_from=None) -> tuple[list[dict], dict | None]:
    config = s.get("config") or {}
    items: list[dict] = []
    followup_origin = None
    scope_id = config.get("scope")
    scope_rec = _scope_record(ws, scope_id) if scope_id else None
    if scope_id:
        items.append(_scope_item(ws, scope_id))

    filters = dict(config.get("filters") or {})
    parent = None
    drill_dims: set[str] = set()
    owned: set[str] = set()
    missing_sources = False
    parent_include = {}
    if followup_from:
        parent = _parent_record(followup_from)
        drill_dims = identify_drill_dims(ws, parent, config)
        owned, missing_sources = previous_own_filter_dims(parent)
        parent_include = parent_scope_include(parent)
        followup_origin = {
            "parent_run": parent.get("run_id") or (parent.get("config") or {}).get("id"),
            "parent_slot": config.get("parent_slot"),
            "parent_has_sources": isinstance(parent.get("sources_used"), list),
        }

    qtext = question_text(config.get("question"))
    current_include = _scope_include(scope_rec)
    overridden: list[dict] = []

    for dim, values in filters.items():
        if followup_from and dim in drill_dims:
            parent_val = _parent_value(parent, dim) if parent else None
            replaced_filter = dim in owned and parent_val is not None and not values_equal(values, parent_val)
            replaced_scope = (
                (dim in parent_include and not values_equal(values, parent_include.get(dim)))
                or (dim in current_include and not values_equal(values, current_include.get(dim)))
            )
            slot_id = config.get("parent_slot")
            items.append(_blank_item(
                item_type="drill_down",
                dimension=dim,
                values=values,
                origin="drill_down",
                from_run=(parent or {}).get("run_id"),
                slot=slot_id,
            ))
            if replaced_filter:
                inherited = _find_parent_source(parent, dim, parent_val) if parent else None
                overridden.append(_blank_item(
                    item_type="filter",
                    dimension=dim,
                    values=parent_val,
                    origin=(inherited or {}).get("origin") or "unconfirmed",
                    inherited_from=(parent or {}).get("run_id"),
                    parent_origin=(inherited or {}).get("origin"),
                    overridden_by_drill_down=True,
                ))
            elif replaced_scope and scope_id:
                overridden.append(_blank_item(
                    item_type="filter",
                    dimension=dim,
                    values=parent_include.get(dim, current_include.get(dim)),
                    origin=scope_origin(scope_rec),
                    from_scope=scope_id,
                    overridden_by_drill_down=True,
                ))
            continue

        if followup_from and dim in owned and values_equal(values, _parent_value(parent, dim)):
            inherited = None if missing_sources else _find_parent_source(parent, dim, values)
            if missing_sources or inherited is None:
                origin = "unconfirmed"
                parent_origin = None
                item_type = "filter"
                from_run = None
                slot = None
            else:
                origin = inherited.get("origin") or "unconfirmed"
                parent_origin = inherited.get("origin")
                item_type = "drill_down" if origin == "drill_down" or inherited.get("item_type") == "drill_down" else "filter"
                from_run = inherited.get("from_run")
                slot = inherited.get("slot")
            items.append(_blank_item(
                item_type=item_type,
                dimension=dim,
                values=values,
                origin=origin,
                inherited_from=parent.get("run_id"),
                parent_origin=parent_origin,
                from_run=from_run,
                slot=slot,
            ))
            continue

        if followup_from and dim not in owned and (dim in parent_include or dim in current_include):
            if scope_id and dim in current_include and values_equal(values, current_include.get(dim)):
                origin = scope_origin(scope_rec)
                items.append(_blank_item(
                    item_type="filter",
                    dimension=dim,
                    values=values,
                    origin=origin,
                    from_scope=scope_id,
                    source_kind=((scope_rec or {}).get("source") or {}).get("kind") if isinstance((scope_rec or {}).get("source"), dict) else None,
                    status=(scope_rec or {}).get("status"),
                    quote=((scope_rec or {}).get("source") or {}).get("quote") if origin == "confirmed_with_quote" else None,
                ))
            elif scope_id:
                items.append(_blank_item(
                    item_type="filter",
                    dimension=dim,
                    values=values,
                    origin="unconfirmed",
                    from_scope=scope_id,
                ))
            else:
                items.append(_blank_item(
                    item_type="filter",
                    dimension=dim,
                    values=values,
                    origin="unconfirmed",
                ))
            continue

        if followup_from:
            items.append(_blank_item(
                item_type="filter",
                dimension=dim,
                values=values,
                origin="unconfirmed",
            ))
            continue

        matched = match_in_question(ws, dim, values, qtext)
        origin = "question_stated" if matched else "unconfirmed"
        items.append(_blank_item(
            item_type="filter",
            dimension=dim,
            values=values,
            origin=origin,
            matched_in_question=matched,
        ))

    items.extend(overridden)
    return items, followup_origin


def _numbers_from_state(s: dict) -> dict:
    q = s.get("qualify") or {}
    base, cur = q.get("total_base"), q.get("total_cur")
    change = None if base is None or cur is None else cur - base
    out = {"total_base": base, "total_cur": cur, "change": change}
    if s.get("order") == "second_sides":
        cuts = s.get("cuts") or []
        result = (cuts[0].get("result") or {}) if cuts else {}
        out.update(growth_a=result.get("growth_a"), growth_b=result.get("growth_b"), gap=result.get("gap"))
    return out


def _num_differs(a, b) -> bool:
    if a is None or b is None:
        return a is not b and not (a is None and b is None)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if math.isnan(a) or math.isnan(b):
            return not (math.isnan(a) and math.isnan(b))
        scale = max(abs(float(a)), abs(float(b)), 1.0)
        return abs(float(a) - float(b)) > REL_TOL * scale
    return a != b


def numbers_changed(left: dict, right: dict) -> bool:
    keys = set(left) | set(right)
    return any(_num_differs(left.get(k), right.get(k)) for k in keys)


def _base_empty(s: dict) -> bool:
    for check in s.get("checks") or []:
        if check.get("check") == "base_has_data":
            return not bool(check.get("pass"))
    q = s.get("qualify") or {}
    return q.get("total_base") in (0, 0.0, None)


def mark_removed(items: list[dict]) -> list[dict]:
    scope_item = next((x for x in items if x["item_type"] == "scope"), None)
    scope_guessed = bool(scope_item and scope_item["origin"] == "guessed")
    scope_kept = bool(scope_item and not scope_guessed)
    current_include = dict((scope_item or {}).get("include") or {})
    drill_dims = {x["dimension"] for x in items if x["origin"] == "drill_down" and not x.get("overridden_by_drill_down")}

    for item in items:
        item["removed_in_recalc"] = False
        if item.get("overridden_by_drill_down"):
            continue
        if item["item_type"] == "scope" and item["origin"] == "guessed":
            item["removed_in_recalc"] = True
            continue
        if item["origin"] in ("drill_down", "confirmed_with_quote", "question_stated"):
            continue
        if item.get("from_scope"):
            dim = item["dimension"]
            stale = dim in current_include and not values_equal(item.get("values"), current_include.get(dim))
            if scope_guessed:
                item["removed_in_recalc"] = True
            elif stale:
                item["removed_in_recalc"] = True
            elif item["origin"] == "unconfirmed":
                item["removed_in_recalc"] = True
            continue
        if item["origin"] in ("guessed", "unconfirmed"):
            if item.get("dimension") in drill_dims:
                continue
            item["removed_in_recalc"] = True
    return items


def build_second_config(config: dict, items: list[dict], per_day: bool) -> dict:
    cfg = copy.deepcopy(config)
    scope_item = next((x for x in items if x["item_type"] == "scope"), None)
    if scope_item and scope_item.get("removed_in_recalc"):
        cfg.pop("scope", None)
    filters = dict(cfg.get("filters") or {})
    drop = {
        x["dimension"]
        for x in items
        if x.get("removed_in_recalc") and x.get("dimension") and not x.get("overridden_by_drill_down")
    }
    keep_drill = {
        x["dimension"]: x.get("values")
        for x in items
        if x.get("origin") == "drill_down" and not x.get("overridden_by_drill_down")
    }
    for dim in list(filters):
        if dim in drop and dim not in keep_drill:
            filters.pop(dim, None)
        elif dim in keep_drill:
            filters[dim] = keep_drill[dim]
    cfg["filters"] = filters
    cfg["per_day"] = bool(per_day)
    return cfg


def apply_new_route_recalc(ws: Workspace, s: dict, followup_from=None) -> None:
    if not is_new_route(ws.root):
        return
    items, followup_origin = classify_sources(ws, s, followup_from=followup_from)
    mark_removed(items)
    s["sources_used"] = items
    s["question_given"] = False if followup_from else question_given(s.get("config") or {})
    s["followup_origin"] = followup_origin if followup_from else None
    numbers_with = _numbers_from_state(s)
    removed = [
        {"item_type": x["item_type"], "id": x.get("id"), "dimension": x.get("dimension")}
        for x in items if x.get("removed_in_recalc")
    ]
    recalc = {
        "status": "not_needed",
        "removed": [],
        "numbers_with": numbers_with,
        "numbers_without": None,
        "changed": None,
        "without_blocked": None,
        "with_base_empty": _base_empty(s),
        "without_base_empty": None,
        "error": None,
    }
    if not removed:
        s["recalc"] = recalc
        return
    recalc["removed"] = removed
    from .run import run

    cfg2 = build_second_config(s.get("config") or {}, items, bool(s.get("per_day")))
    try:
        second = run(ws, cfg2, write=False, _recalc_pass=True)
    except Exception as exc:
        recalc["status"] = "failed"
        recalc["error"] = type(exc).__name__
        s["recalc"] = recalc
        return
    numbers_without = _numbers_from_state(second)
    recalc.update(
        status="done",
        numbers_without=numbers_without,
        changed=numbers_changed(numbers_with, numbers_without),
        without_blocked=bool(second.get("blocked")),
        without_base_empty=_base_empty(second),
    )
    s["recalc"] = recalc
