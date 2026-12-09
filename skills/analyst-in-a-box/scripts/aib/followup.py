"""A follow-up question on one answer: "and inside that, what?".

It reads the earlier run's record, takes one of its causes (a slot), and builds the next run's config:
same metric, periods and base rule, the earlier filters plus the slot's whole path, and the dimensions to cut
next (or the earlier order without the ones already used). The new run records which run it followed.

When the parent stopped at the top with an allow-listed (reason, order) and the caller names --dimensions
(with no slot), it may continue from that stopped parent without inventing a slot.
"""

from __future__ import annotations

import json
from pathlib import Path

# Top-level stop pairs that may continue without a slot when --dimensions is given.
# Pair on record order (s["order"]) and cuts[0].decision.then.reason together — never reason alone.
ALLOWED_TOP_STOPS = frozenset({
    ("whole_number_within_usual_range", "first"),
    ("spread_or_noise", "first"),
    ("top_group_too_small", "first"),
    ("spread_or_noise", "second_sides"),
})


def load(run_dir) -> dict:
    return json.loads((Path(run_dir) / "record.json").read_text(encoding="utf-8"))


class NoSlotError(ValueError):
    """followup asked for a slot that this run does not have (often because it stopped with no drill-down)."""


def _empty_slots_message() -> str:
    return (
        "这次运行没有可往下钻的槽（在顶层就停了）。请用 `run --dimensions …` 指定要再切的维度。"
        " / This run has no drill-down slots (it stopped at the top). "
        "Use `run --dimensions …` to cut again on the dimensions you want.")


def _top_stop_pair(rec: dict) -> tuple[str, str] | None:
    cuts = rec.get("cuts") or []
    if not cuts:
        return None
    reason = ((cuts[0].get("decision") or {}).get("then") or {}).get("reason")
    order = rec.get("order")
    if not isinstance(reason, str) or not isinstance(order, str):
        return None
    return reason, order


def _config_from_top_stop(rec: dict, dimensions: list, pair: tuple[str, str]) -> dict:
    old = rec["config"]
    filters = dict(old.get("filters") or {})
    if old.get("compare"):
        side_dim = next((c.get("side_dimension") for c in rec["cuts"] if c.get("side_dimension")), None)
        filters.pop(side_dim, None)
    cfg = {k: v for k, v in old.items()
           if k not in ("id", "question", "filters", "dimensions", "parent_run", "parent_slot", "parent_stop")}
    cfg["filters"] = filters
    cfg["dimensions"] = list(dimensions)
    cfg["parent_run"] = rec.get("run_id")
    cfg["parent_slot"] = None
    cfg["parent_stop"] = {"reason": pair[0], "order": pair[1]}
    cfg["id"] = f"{rec.get('run_id')}~top"
    return cfg


def config(run_dir, slot_id: str | None = None, dimensions: list | None = None) -> dict:
    rec = load(run_dir)
    if rec.get("blocked"):
        # Decision: do not follow up on a blocked run; its numbers failed a pre-delivery check.
        failed = [c["check"] for c in (rec.get("checks") or [])
                  if not c.get("pass") and c.get("tier") == "wrong"]
        why = ", ".join(failed) if failed else "pre-delivery check"
        raise NoSlotError(
            f"运行 {rec.get('run_id')} 被拦住了（未通过：{why}）。不能在拦住的运行上往下钻；"
            f"先处理好没通过的自检再问。"
            f" / Run {rec.get('run_id')} is blocked (failed: {why}). "
            "Do not follow up on a blocked run; fix the failed check first.")
    dims = [d for d in (dimensions or []) if d]
    if not slot_id:
        pair = _top_stop_pair(rec)
        if dims and not rec.get("slots") and pair in ALLOWED_TOP_STOPS:
            return _config_from_top_stop(rec, dims, pair)
        if not rec.get("slots"):
            raise NoSlotError(_empty_slots_message())
        known = ", ".join(x["id"] for x in rec["slots"])
        raise NoSlotError(
            f"请选一个槽再往下钻（现有槽：{known}），或对允许的顶层停用 `followup --dimensions …`。"
            f" / Pick a slot id (its slots: {known}), or for an allow-listed top stop use "
            "`followup --dimensions …` without --slot.")
    slot = next((x for x in rec["slots"] if x["id"] == slot_id), None)
    if slot is None:
        if not rec.get("slots"):
            # Decision: do not invent a followup on a stopped cut; tell the caller how to cut again.
            raise NoSlotError(_empty_slots_message())
        known = ", ".join(x["id"] for x in rec["slots"])
        raise NoSlotError(
            f"槽 '{slot_id}' 不在运行 {rec.get('run_id')} 里（现有槽：{known}）。"
            f"请选其中一个槽，或再用 `run --dimensions …`。"
            f" / Slot '{slot_id}' is not in run {rec.get('run_id')} (its slots: {known}). "
            "Pick one of those slot ids, or run again with `--dimensions …`.")
    old = rec["config"]
    filters = dict(old.get("filters") or {})
    filters.update(slot.get("filters") or {})
    filters.update({d: v for d, v in slot["path"]})
    filters[slot["dimension"]] = slot["value"]
    for d, v in slot.get("extra") or []:
        filters.setdefault(d, v)
    if old.get("compare"):
        # the sides being compared stay sides, not a filter
        side_dim = next((c.get("side_dimension") for c in rec["cuts"] if c.get("side_dimension")), None)
        filters.pop(side_dim, None)
    cfg = {k: v for k, v in old.items()
           if k not in ("id", "question", "filters", "dimensions", "parent_run", "parent_slot", "parent_stop")}
    cfg["filters"] = filters
    if dimensions:
        cfg["dimensions"] = list(dimensions)
    elif old.get("dimensions"):
        rest = [d for d in old["dimensions"] if d not in filters]
        if rest:
            cfg["dimensions"] = rest
    cfg["parent_run"] = rec.get("run_id")
    cfg["parent_slot"] = slot_id
    cfg["id"] = f"{rec.get('run_id')}~{slot_id.replace('/', '_').replace('=', '-')}"
    return cfg
