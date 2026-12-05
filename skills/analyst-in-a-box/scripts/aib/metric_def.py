"""Metric definition confirmation on first use (analysis product card 1).

When a metric is calculated for the first time and its definition is not yet confirmed,
analysis stops and asks clearly — especially which quantity is the denominator — before
any main decomposition uses that formula. Already-confirmed definitions are reused.
A formula pack may suggest a default, but must not hide other reasonable denominators
available in the workspace.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .workspace import label


class MetricDefinitionNeeded(ValueError):
    """Run cannot proceed until the metric's formula is confirmed."""

    error_id = "metric_definition_needed"

    def __init__(self, metric: str, questions: list[dict], message: str | None = None):
        self.metric = metric
        self.questions = questions
        super().__init__(message or (
            f"error: {self.error_id}: metric {metric!r} is not confirmed yet; "
            "ask how it is defined (especially the denominator) before computing it"
        ))


def metric_status(spec: dict | None) -> str | None:
    if not isinstance(spec, dict):
        return None
    return spec.get("status")


def needs_definition_confirm(ws, metric: str) -> bool:
    """True when this metric is explicitly still proposed (unconfirmed).

    Legacy metrics with no status field stay usable. Confirmed metrics are reused.
    Approving analysis direction alone does not confirm a formula.
    """
    spec = (ws.metrics or {}).get(metric)
    if not isinstance(spec, dict):
        return False
    return metric_status(spec) == "proposed"


def count_like_candidates(ws) -> list[dict]:
    """Reasonable denominator candidates already in the workspace.

    Not a closed list of names: every confirmed or plain count / quantity-like metric
    is offered, plus any measure whose unit is count. Formula packs must not hide these.
    """
    out = []
    for name, spec in (ws.metrics or {}).items():
        if not isinstance(spec, dict):
            continue
        if spec.get("kind") == "ratio":
            continue
        unit = spec.get("unit")
        role = spec.get("role")
        if unit == "count" or role in ("quantity", "visits", "records", "id_column"):
            out.append({
                "id": name,
                "label": label(spec.get("label", name), getattr(ws, "lang", "en")),
                "unit": unit,
                "role": role,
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
        # Keep the pack's suggestion visible, but always list every other count-like option.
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
                {"value": "no", "label": "不对，先别算" if zh else "No, do not compute yet"},
            ],
            "suggested": "yes",
        })
    else:
        qs.append({
            "id": f"metric:{metric}:confirm_definition",
            "metric": metric,
            "ask": (
                f"「{mlab}」还没确认口径。现在按工作区里的定义计算吗？"
                if zh else
                f"\"{mlab}\" is not confirmed yet. Compute it with the workspace definition?"
            ),
            "options": [
                {"value": "yes", "label": "确认" if zh else "Confirm"},
                {"value": "no", "label": "先别算" if zh else "Do not compute yet"},
            ],
            "suggested": "yes",
        })
    return qs


def require_confirmed_metric(ws, metric: str) -> None:
    """Raise MetricDefinitionNeeded when the metric cannot yet drive a main decomposition."""
    if needs_definition_confirm(ws, metric):
        raise MetricDefinitionNeeded(metric, definition_questions(ws, metric))


def apply_metric_definition(ws_root: str | Path, metric: str, answers: dict,
                            quote: str, today: str | None = None) -> dict:
    """Confirm (and optionally rewrite) a metric formula from the user's answers."""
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

    den_key = f"metric:{metric}:denominator"
    if entry.get("kind") == "ratio" and den_key in answers:
        den = answers[den_key]
        if den in (None, "", "other"):
            raise ValueError("choose a concrete denominator metric id, not 'other' alone")
        if den not in metrics:
            raise KeyError(f"unknown denominator metric {den}")
        if metrics[den].get("kind") == "ratio":
            raise ValueError("denominator must be a non-ratio quantity metric")
        old_den = entry.get("denominator")
        entry["denominator"] = den
        # Keep matching identity factors in sync when present (amount = den × ratio).
        for ident in model.get("identities") or []:
            if not isinstance(ident, dict):
                continue
            factors = list(ident.get("factors") or [])
            if ident.get("left") == entry.get("numerator") and metric in factors:
                ident["factors"] = [den if f == old_den else f for f in factors]
                if den not in ident["factors"]:
                    ident["factors"] = [den, metric]
                ident["status"] = "confirmed"
                ident["source"] = dict(src)
                ident["status_reason"] = {"en": "confirmed with metric definition", "zh": "随指标口径一并确认"}

    confirm_keys = (f"metric:{metric}:confirm_formula", f"metric:{metric}:confirm_definition")
    confirmed = any(answers.get(k) == "yes" for k in confirm_keys) or answers.get("confirm") == "yes"
    if not confirmed and entry.get("kind") == "ratio" and den_key in answers and answers.get(den_key) not in (None, "other"):
        # Choosing a denominator and proceeding is confirmation of that formula.
        confirmed = True
    if not confirmed:
        raise ValueError("metric definition was not confirmed")

    entry["status"] = "confirmed"
    entry["source"] = dict(src)
    entry["status_reason"] = {"en": "confirmed by user before first use", "zh": "首次使用前经人确认"}
    entry.setdefault("history", []).append({**src, "change": "confirm_metric"})
    model_p.write_text(yaml.dump(model, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    return {"metric": metric, "status": "confirmed", "denominator": entry.get("denominator"),
            "numerator": entry.get("numerator")}


def unconfirmed_formula_notes(ws, metric: str) -> list[dict]:
    """Mark related unconfirmed formulas so a conclusion does not treat them as settled."""
    notes = []
    for name, spec in (ws.metrics or {}).items():
        if not isinstance(spec, dict):
            continue
        if metric_status(spec) != "proposed":
            continue
        if name == metric or spec.get("numerator") == metric or spec.get("denominator") == metric:
            notes.append({"metric": name, "status": "proposed",
                          "reason": (spec.get("status_reason") or {}).get("en") or "not yet confirmed"})
    return notes
