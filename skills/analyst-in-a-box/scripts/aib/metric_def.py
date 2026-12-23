"""Metric definitions as a tool: list the metrics in the workspace with their plain facts, build the questions
a person can answer about a formula, and save the definition that was given. Nothing here stops a calculation or
rules on an answer. A formula pack may suggest a default, but every other metric in the workspace stays listed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .workspace import label


def metric_status(spec: dict | None) -> str | None:
    if not isinstance(spec, dict):
        return None
    return spec.get("status")


def count_like_candidates(ws) -> list[dict]:
    """Every metric in the workspace with its plain facts (id, label, kind, unit, role), for the reader to choose
    a denominator from. Nothing is filtered out by unit, role or kind: the choice is the reader's."""
    out = []
    for name, spec in (ws.metrics or {}).items():
        if not isinstance(spec, dict):
            continue
        out.append({
            "id": name,
            "label": label(spec.get("label", name), getattr(ws, "lang", "en")),
            "kind": spec.get("kind"),
            "unit": spec.get("unit"),
            "role": spec.get("role"),
        })
    return out


def definition_questions(ws, metric: str) -> list[dict]:
    """Multiple-choice questions to confirm a metric before it is used in decomposition."""
    spec = ws.metrics[metric]
    lang = getattr(ws, "lang", "en")
    zh = lang == "zh"
    mlab = label(spec.get("label", metric), lang)
    qs: list[dict] = []
    if spec.get("kind") == "ratio":
        dens = count_like_candidates(ws)
        current = spec.get("denominator")
        # Keep the pack's suggestion visible, and list every other metric in the workspace after it.
        options = []
        seen = set()
        if current:
            options.append({"value": current, "label": (
                f"{current} ({'公式包建议' if zh else 'formula-pack suggestion'})"
            )})
            seen.add(current)
        for c in dens:
            if c["id"] in seen:
                continue
            options.append({"value": c["id"], "label": f"{c['label']} ({c['id']})"})
            seen.add(c["id"])
        options.append({
            "value": "other",
            "label": "其他数量单位（先说明是什么）" if zh else "Another quantity unit (say which)",
        })
        qs.append({
            "id": f"metric:{metric}:denominator",
            "metric": metric,
            "ask": (
                f"「{mlab}」还没确认口径。分母按什么数量单位算？"
                if zh else
                f"\"{mlab}\" is not confirmed yet. What quantity unit is the denominator?"
            ),
            "options": options,
            "suggested": current,
            "why": (
                "表的粒度只说明怎么计数，不决定分母；订单、商品数、人数、间夜等只是例子。"
                if zh else
                "Table grain says how to count, not which denominator. Orders, items, people, "
                "room-nights are examples, not a closed list."
            ),
        })
        num = spec.get("numerator")
        qs.append({
            "id": f"metric:{metric}:confirm_formula",
            "metric": metric,
            "ask": (
                f"确认「{mlab}」= {num} ÷ （你选的分母）吗？"
                if zh else
                f"Confirm \"{mlab}\" = {num} ÷ (the denominator you chose)?"
            ),
            "options": [
                {"value": "yes", "label": "确认，按这个公式用" if zh else "Yes, use this formula"},
                {"value": "no", "label": "不对，不是这个公式" if zh else "No, this is not the formula"},
            ],
            "suggested": "yes",
        })
    else:
        qs.append({
            "id": f"metric:{metric}:confirm_definition",
            "metric": metric,
            "ask": (
                f"「{mlab}」还没确认口径。确认按工作区里的定义吗？"
                if zh else
                f"\"{mlab}\" is not confirmed yet. Confirm the workspace definition?"
            ),
            "options": [
                {"value": "yes", "label": "确认" if zh else "Confirm"},
                {"value": "no", "label": "不确认" if zh else "Do not confirm"},
            ],
            "suggested": "yes",
        })
    return qs


def apply_metric_definition(ws_root: str | Path, metric: str, answers: dict,
                            quote: str, today: str | None = None) -> dict:
    """Store exactly what was answered. A denominator answer is stored as given; a confirm answer sets the status
    as given: "yes" is confirmed, "no" is rejected, any other word is stored as that word. No answer to the confirm
    question means the status is left as it was (no default is filled in): choosing a denominator is not a
    confirmation. Nothing is filtered and no stored identity is touched; the result lists, as evidence, the
    identities that still use the old denominator. Only a metric or denominator that is not in the workspace is
    refused, and the error names it."""
    import datetime as dt

    from .workspace import user_source

    root = Path(ws_root)
    model_p = root / "model.yaml"
    model = yaml.safe_load(model_p.read_text(encoding="utf-8")) or {}
    metrics = model.setdefault("metrics", {})
    if metric not in metrics:
        raise KeyError(f"unknown metric {metric}")
    entry = metrics[metric]
    today = today or dt.date.today().isoformat()
    src = user_source(quote, today)

    confirm_keys = (f"metric:{metric}:confirm_formula", f"metric:{metric}:confirm_definition", "confirm")
    given = next((answers[k] for k in confirm_keys if k in answers), None)
    status = None if given is None else {"yes": "confirmed", "no": "rejected"}.get(given, given)

    old_users: list[dict] = []
    den_key = f"metric:{metric}:denominator"
    if entry.get("kind") == "ratio" and den_key in answers:
        den = answers[den_key]
        if den not in metrics:
            raise KeyError(f"unknown denominator metric {den}")
        old_den = entry.get("denominator")
        entry["denominator"] = den
        # Stored identities are never rewritten here. Evidence only: which of them still list the old denominator.
        if old_den is not None and old_den != den:
            for ident in model.get("identities") or []:
                if isinstance(ident, dict) and old_den in (ident.get("factors") or []) and \
                        ident.get("left") == entry.get("numerator") and metric in (ident.get("factors") or []):
                    old_users.append({"id": ident.get("id"), "uses": old_den, "denominator_now": den})

    if status is not None:
        entry["status"] = status
        entry["answered"] = given
        if status == "confirmed":
            entry["status_reason"] = {"en": "confirmed by user before first use", "zh": "首次使用前经人确认"}
    entry["source"] = dict(src)
    entry.setdefault("history", []).append({**src, "change": "confirm_metric", "answers": dict(answers)})
    model_p.write_text(yaml.dump(model, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    return {"metric": metric, "status": entry.get("status"), "denominator": entry.get("denominator"),
            "numerator": entry.get("numerator"), "identities_with_old_denominator": old_users}


def unconfirmed_formula_notes(ws, metric: str) -> list[dict]:
    """Related formulas (the metric itself, and ratios built on it) whose stored status is anything other than
    "confirmed", with that status as stored. Evidence for the report; nothing is stopped. A metric with no status
    written down is a plain definition and is not listed."""
    notes = []
    for name, spec in (ws.metrics or {}).items():
        if not isinstance(spec, dict):
            continue
        status = metric_status(spec)
        if status is None or status == "confirmed":
            continue
        if name == metric or spec.get("numerator") == metric or spec.get("denominator") == metric:
            notes.append({"metric": name, "status": status,
                          "reason": (spec.get("status_reason") or {}).get("en") or f"status is {status!r}"})
    return notes
