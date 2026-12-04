"""Small workspaces for the C4 route, outside-scan, and residual tests."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from aib.defaults import rules as default_rules

BASE = ["2026-09-01", "2026-09-07"]
CUR = ["2026-10-01", "2026-10-07"]
DRILL = [{
    "id": "stop.cut",
    "hit_policy": "FIRST",
    "inputs": {},
    "rows": [{"when": {}, "then": {"action": "drill", "target": "top1"}}],
}]


def dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def pair(cells: list[dict]) -> pd.DataFrame:
    """One base row and one current row per cell. Cells carry amount_base and amount_cur."""
    rows = []
    for cell in cells:
        dims = {k: v for k, v in cell.items() if k not in ("amount_base", "amount_cur")}
        rows.append({**dims, "order_date": "2026-09-03", "amount": cell["amount_base"]})
        rows.append({**dims, "order_date": "2026-10-03", "amount": cell["amount_cur"]})
    return pd.DataFrame(rows)


def write_ws(root: Path, df: pd.DataFrame, *, families=None, explored=False, measures=None,
             metrics=None, dims=None, dimension_fields=None, family_order=None, industry=None,
             tables=None, exploration=None, north_star="amount") -> Path:
    """Write a one-table workspace. explored=True sets an exploration marker and approves the card."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    df.to_csv(root / "data.csv", index=False)
    skip = {"order_date", "amount"}
    dims = list(dims) if dims is not None else [c for c in df.columns if c not in skip]
    measures = measures or {
        "amount_m": {"source": "data", "agg": "sum", "column": "amount", "date": "order_date", "dimensions": dims},
    }
    metrics = metrics or {
        "amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"},
    }
    model = {
        "north_star": north_star,
        "measures": measures,
        "metrics": metrics,
        "dimensions": {d: {"label": d, "column": d} for d in dims},
        "priorities": {},
        "comparisons": [],
    }
    if families:
        model["families"] = families
    if dimension_fields:
        model["dimension_fields"] = dimension_fields
    if family_order:
        model["family_order"] = family_order
    if industry:
        model["industry"] = industry
    if exploration is not None:
        model["exploration"] = exploration
    elif explored:
        model["exploration"] = {"stage": "E1"}
    rules = default_rules()
    if tables is not None:
        rules["tables"] = [t for t in rules["tables"] if t.get("id") != "stop.cut"] + list(tables)
    dump(root / "project.yaml", {
        "name": "c4",
        "language": "en",
        "sources": {"data": {"type": "csv", "path": "data.csv", "date_columns": ["order_date"]}},
    })
    dump(root / "model.yaml", model)
    dump(root / "rules.yaml", rules)
    dump(root / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    if explored:
        from aib import confirm_card
        confirm_card.confirm_card(root, {"card": "approve_direction", "quote": "direction ok"})
    return root


def run_at(root: Path, **extra) -> dict:
    from aib.run import run
    config = {"metric": "amount", "current": list(CUR), "base": list(BASE)}
    config.update(extra)
    return run(root, config, write=False)


def first_cut(rec: dict) -> dict:
    return next(n["first_cut"] for n in rec["notes"] if "first_cut" in n)


def section(text: str, heading: str) -> str:
    """Body of one H2, from the heading line through the line before the next H2."""
    lines, on, out = text.splitlines(), False, []
    for line in lines:
        if line.startswith("## ") and heading in line:
            on = True
            continue
        if on and line.startswith("## "):
            break
        if on:
            out.append(line)
    return "\n".join(out)
