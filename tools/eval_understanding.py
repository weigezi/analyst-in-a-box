#!/usr/bin/env python3
"""Print C7 understanding metrics per frozen table (numbers only, no pass/fail gate)."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "analyst-in-a-box" / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from aib import confirm_card, draft, explore  # noqa: E402
from aib.run import run  # noqa: E402
from aib.understanding import (  # noqa: E402
    eval_windows,
    fixed_drill_dimensions,
    relation_passes,
)
from test_understanding_eval import (  # noqa: E402
    TABLES,
    UNDERSTANDING,
    _build_workspace,
    _intake_answers,
    planted_outside_entry,
    planted_share_from_scan,
)
from aib.workspace import Workspace  # noqa: E402


def _must_answer_counts(model: dict) -> tuple[int, int]:
    must = model.get("must_answer") or {}
    unknown = 0
    total = len(must)
    for item in must.values():
        if isinstance(item, dict):
            ans = item.get("answer")
            if ans in (None, "", "unknown") or (
                isinstance(ans, dict) and not (ans.get("en") or ans.get("zh"))
            ):
                unknown += 1
        elif item in (None, "unknown"):
            unknown += 1
    return total, unknown


def eval_table(table_id: str, tmp: Path) -> dict:
    fix = UNDERSTANDING / table_id
    table_tmp = tmp / table_id
    table_tmp.mkdir(parents=True, exist_ok=True)
    ws = _build_workspace(table_tmp, fix)
    confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": "direction ok"})
    expected = yaml.safe_load((fix / "expected.yaml").read_text(encoding="utf-8"))
    exploration = yaml.safe_load((fix / "exploration.yaml").read_text(encoding="utf-8"))
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    w = Workspace(ws)
    base, cur = eval_windows()
    rec = run(
        ws,
        {
            "metric": w.model["north_star"],
            "current": cur,
            "base": base,
            "dimensions": fixed_drill_dimensions(exploration, expected),
            "mode": "fixed",
        },
        write=False,
    )
    rels = model.get("relations") or []
    judged = len(rels)
    rel_ok = sum(1 for r in rels if isinstance(r, dict) and r.get("status") != "retired")
    must_total, must_unknown = _must_answer_counts(model)
    planted_col = expected["planted_outside_column"]
    entry = planted_outside_entry(rec, planted_col)
    planted_found = entry is not None
    share = None
    if planted_found:
        share = planted_share_from_scan(
            w, rec, w.model["north_star"], rec["base"], rec["current"],
            planted_col, expected["planted_top_value"],
        )
    residual = rec.get("residual") or {}
    cov = rec.get("network_coverage") or {}
    return {
        "table_id": table_id,
        "relations_judged": judged,
        "relations_active": rel_ok,
        "relations_expected_pass": relation_passes(model, expected),
        "must_answer_total": must_total,
        "must_answer_unknown": must_unknown,
        "planted_column": planted_col,
        "planted_found_in_top": planted_found,
        "planted_share_of_change": share,
        "planted_share_expected": expected.get("planted_share_of_change"),
        "residual_closure_ok": residual.get("closure_ok"),
        "residual_delta_t": residual.get("delta_t"),
        "d_standalone": residual.get("d_standalone"),
        "network_coverage": {
            "in_network_dimensions": len(cov.get("in_network_dimensions") or []),
            "outside_eligible": len(cov.get("outside_eligible") or []),
            "drilled": len(cov.get("drilled") or []),
        },
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tmpdir", type=Path, default=ROOT / ".eval_understanding_tmp")
    args = p.parse_args(argv)
    args.tmpdir.mkdir(parents=True, exist_ok=True)
    rows = [eval_table(tid, args.tmpdir) for tid in TABLES]
    totals = {
        "tables": len(rows),
        "relations_judged": sum(r["relations_judged"] for r in rows),
        "relations_active": sum(r["relations_active"] for r in rows),
        "must_answer_total": sum(r["must_answer_total"] for r in rows),
        "must_answer_unknown": sum(r["must_answer_unknown"] for r in rows),
        "planted_found": sum(1 for r in rows if r["planted_found_in_top"]),
        "residual_closure_ok": sum(1 for r in rows if r["residual_closure_ok"]),
    }
    print(json.dumps({"per_table": rows, "totals": totals, "hand_recorded": {"edit_rate": None, "wrong_lock_rate": None}},
                     indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())