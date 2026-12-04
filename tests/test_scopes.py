"""C5: named scopes with include/exclude on model.yaml scopes."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest
import yaml

import c4support as c4  # noqa: E402
from aib import evolve, run as run_mod
from aib.workspace import InferredNotADefinition, Workspace, resolve_run_slice

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws


def _scopes_model(root: Path, scopes: dict) -> None:
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["scopes"] = scopes
    (root / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _totals(ws: Workspace, metric: str, include: dict, exclude: dict) -> tuple[float, float]:
    ws.run_exclude = dict(exclude)
    cur = ws.total(metric, tuple(CUR), include)
    base = ws.total(metric, tuple(BASE), include)
    return cur, base


def test_scope_include_matches_equality_filter(tmp_path):
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 10},
        {"region": "west", "amount_base": 0, "amount_cur": 90},
    ])
    root = write_ws(tmp_path / "inc", df, explored=True)
    _scopes_model(root, {
        "west_only": {
            "label": {"en": "West only", "zh": "仅西区"},
            "include": {"region": ["west"]},
            "exclude": {},
            "source": {"kind": "user", "date": "2026-10-01", "quote": "west only"},
            "status": "confirmed",
        },
    })
    ws = Workspace(root)
    via_scope = resolve_run_slice(ws, {"scope": "west_only"})
    assert via_scope == ({"region": ["west"]}, {})
    assert _totals(ws, "amount", *via_scope) == _totals(ws, "amount", {"region": "west"}, {})


def test_scope_exclude_removes_rows(tmp_path):
    df = pair([
        {"region": "east", "amount_base": 50, "amount_cur": 5},
        {"region": "west", "amount_base": 50, "amount_cur": 95},
    ])
    root = write_ws(tmp_path / "exc", df, explored=True)
    _scopes_model(root, {
        "no_east": {
            "label": {"en": "Not east", "zh": "不含东区"},
            "include": {},
            "exclude": {"region": ["east"]},
            "source": {"kind": "user", "date": "2026-10-01", "quote": "drop east"},
            "status": "confirmed",
        },
    })
    ws = Workspace(root)
    cur, base = _totals(ws, "amount", *resolve_run_slice(ws, {"scope": "no_east"}))
    assert cur == 95.0 and base == 50.0


def test_inferred_unconfirmed_scope_refused(tmp_path):
    df = pair([{"region": "west", "amount_base": 1, "amount_cur": 2}])
    root = write_ws(tmp_path / "inf", df, explored=True)
    _scopes_model(root, {
        "draft": {
            "label": {"en": "Draft", "zh": "草稿"},
            "include": {"region": ["west"]},
            "exclude": {},
            "source": {"kind": "inferred", "date": "2026-10-01", "note": "guessed"},
            "status": "proposed",
        },
    })
    ws = Workspace(root)
    with pytest.raises(InferredNotADefinition) as ei:
        ws.scope("draft")
    assert ei.value.error_id == "inferred_not_a_definition"


def test_run_with_scope_config(tmp_path):
    df = pair([
        {"region": "east", "amount_base": 100, "amount_cur": 0},
        {"region": "west", "amount_base": 0, "amount_cur": 100},
    ])
    root = write_ws(tmp_path / "run", df, explored=True)
    _scopes_model(root, {
        "west_only": {
            "label": {"en": "West", "zh": "西"},
            "include": {"region": ["west"]},
            "exclude": {},
            "source": {"kind": "user", "date": "2026-10-01", "quote": "west"},
            "status": "confirmed",
        },
    })
    scoped = run_mod.run(root, {
        "metric": "amount",
        "current": list(CUR),
        "base": list(BASE),
        "scope": "west_only",
        "gate": "regress",
    }, write=False, gate_caller="regress")
    manual = run_mod.run(root, {
        "metric": "amount",
        "current": list(CUR),
        "base": list(BASE),
        "filters": {"region": "west"},
        "gate": "regress",
    }, write=False, gate_caller="regress")
    assert scoped["filters"] == {"region": ["west"]}
    assert scoped.get("exclude_filters") == {}
    ws = Workspace(root)
    for rec, excl in ((scoped, scoped.get("exclude_filters") or {}), (manual, {})):
        ws.run_exclude = dict(excl)
        cur = ws.total(rec["metric"], rec["current"], rec["filters"])
        assert cur == 100.0


def test_add_scope_correction_and_regression(tmp_path):
    df = pair([
        {"region": "east", "amount_base": 40, "amount_cur": 4},
        {"region": "west", "amount_base": 60, "amount_cur": 96},
    ])
    root = write_ws(tmp_path / "corr", df, explored=True)
    run_cfg = {"metric": "amount", "current": list(CUR), "base": list(BASE)}
    evolve.apply(root, {
        "type": "add_scope",
        "quote": "west only, not east",
        "entry": {
            "id": "west_not_east",
            "label": {"en": "West slice", "zh": "西区"},
            "include": {"region": ["west"]},
            "exclude": {"region": ["east"]},
        },
        "run": run_cfg,
    })
    ws = Workspace(root)
    assert "west_not_east" in ws.model["scopes"]
    rows = evolve.regress(root)
    scope_rows = [r for r in rows if "scope_resolves_to_same_rows" in str(r.get("expect"))]
    assert scope_rows and all(r["pass"] for r in scope_rows)