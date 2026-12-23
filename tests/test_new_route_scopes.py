"""New-route guessed scopes keep a source trail; old workspaces stay as they are.

Neutral tables only: orders with day, region, amount.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import evolve
from aib.run import run
from aib.workspace import InferredNotADefinition, Workspace

TODAY = dt.date(2026, 12, 22)
QUOTE = "keep the west region only"
OTHER_QUOTE = "west only, still the same slice"


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _orders_frame() -> pd.DataFrame:
    rows = []
    amounts = [10, 20, 15, 25]
    i = 0
    for month in ("2026-09", "2026-10"):
        for day in range(1, 8):
            for region in ("east", "west"):
                rows.append({"day": f"{month}-{day:02d}", "region": region, "amount": amounts[i % 4]})
                i += 1
    return pd.DataFrame(rows)


def _write_ws(root: Path, *, new_route: bool) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _orders_frame().to_csv(root / "orders.csv", index=False)
    _dump(root / "project.yaml", {
        "name": "neutral-orders",
        "language": "en",
        "sources": {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["day"]}},
    })
    _dump(root / "model.yaml", {
        "north_star": "amount",
        "measures": {
            "amount_m": {
                "source": "orders", "agg": "sum", "column": "amount", "date": "day",
                "dimensions": ["region"],
            },
        },
        "metrics": {"amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"}},
        "dimensions": {"region": {"label": "Region", "column": "region"}},
        "priorities": {},
        "comparisons": [],
        "scopes": {},
    })
    _dump(root / "rules.yaml", {"params": {}, "tables": []})
    _dump(root / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    if new_route:
        (root / "new_route.json").write_text(
            json.dumps({"route": "new", "created": TODAY.isoformat()}), encoding="utf-8"
        )
    return root


def _scope(root: Path, sid: str) -> dict:
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    return model["scopes"][sid]


def _add_scope(root: Path, entry: dict, quote: str = QUOTE) -> dict:
    return evolve.apply(root, {"type": "add_scope", "quote": quote, "entry": entry}, today=TODAY)


def test_new_route_add_scope_without_status_is_guessed(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": ["west"]}})
    sc = _scope(root, "west_only")
    assert sc["status"] == "proposed"
    assert sc["source"]["kind"] == "inferred"


def test_new_route_add_scope_with_quote_and_confirmed_stores_user_quote(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west"]},
        "status": "confirmed",
        "source": {"kind": "user", "quote": ""},
    })
    sc = _scope(root, "west_only")
    assert sc["status"] == "confirmed"
    assert sc["source"]["kind"] == "user"
    assert sc["source"]["quote"] == QUOTE
    reread = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))["scopes"]["west_only"]
    assert reread["source"]["quote"] == QUOTE


def test_new_route_confirmed_scope_run_is_not_treated_as_guessed(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west"]},
        "status": "confirmed",
    })
    ws = Workspace(root)
    sc = ws.scope("west_only")
    assert sc["status"] == "confirmed"
    assert sc["source"]["kind"] == "user"
    rec = run(root, {
        "metric": "amount",
        "current": ["2026-10-01", "2026-10-07"],
        "base": ["2026-09-01", "2026-09-07"],
        "scope": "west_only",
    }, write=False)
    assert rec["blocked"] is False
    assert rec.get("filters") == {"region": ["west"]}


def test_new_route_confirm_upgrade_of_scope_stores_top_level_quote(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["scopes"]["west_only"] = {
        "include": {"region": ["west"]},
        "exclude": {},
        "source": {"kind": "inferred", "date": TODAY.isoformat()},
        "status": "proposed",
    }
    _dump(root / "model.yaml", model)
    evolve.apply(root, {
        "type": "confirm",
        "bucket": "scopes",
        "id": "west_only",
        "quote": QUOTE,
    }, today=TODAY)
    sc = _scope(root, "west_only")
    assert sc["status"] == "confirmed"
    assert sc["source"]["kind"] == "user"
    assert sc["source"]["quote"] == QUOTE


def test_new_route_same_id_rerecord_with_quote_and_confirmed(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west"]},
        "status": "confirmed",
    }, quote=QUOTE)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": "west"},
        "status": "confirmed",
        "label": "West slice",
    }, quote=OTHER_QUOTE)
    sc = _scope(root, "west_only")
    assert sc["status"] == "confirmed"
    assert sc["source"]["kind"] == "user"
    assert sc["source"]["quote"] == OTHER_QUOTE


def test_new_route_new_id_without_status_stays_guessed_even_with_top_quote(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west"]},
        "source": {"kind": "user", "quote": "caller claimed this"},
    })
    sc = _scope(root, "west_only")
    assert sc["status"] == "proposed"
    assert sc["source"]["kind"] == "inferred"


def test_new_route_same_id_unchanged_content_keeps_confirmed_and_original_quote(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west", "east"]},
        "exclude": {"region": []},
        "status": "confirmed",
        "label": "West and east",
        "note": "first note",
    }, quote=QUOTE)
    # same content: value order swapped, single value as one-element list vs scalar elsewhere,
    # omitted exclude vs empty, only name/note changed, no explicit confirmed/proposed/inferred
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["east", "west"]},
        "label": "renamed slice",
        "note": "second note",
    }, quote=OTHER_QUOTE)
    sc = _scope(root, "west_only")
    assert sc["status"] == "confirmed"
    assert sc["source"]["kind"] == "user"
    assert sc["source"]["quote"] == QUOTE


def test_new_route_same_id_changed_content_becomes_guessed_and_keeps_history(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west"]},
        "status": "confirmed",
    }, quote=QUOTE)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["east"]},
    }, quote=OTHER_QUOTE)
    sc = _scope(root, "west_only")
    assert sc["status"] == "proposed"
    assert sc["source"]["kind"] == "inferred"
    assert sc.get("source", {}).get("quote") != QUOTE
    assert QUOTE not in json.dumps(sc.get("source") or {}, ensure_ascii=False)
    history = sc.get("history") or []
    assert history, "old confirmed record must stay in history"
    blob = json.dumps(history, ensure_ascii=False)
    assert QUOTE in blob
    assert "west" in blob


def test_new_route_same_id_explicit_proposed_demotes_and_keeps_history(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west"]},
        "status": "confirmed",
    }, quote=QUOTE)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west"]},
        "status": "proposed",
    }, quote=OTHER_QUOTE)
    sc = _scope(root, "west_only")
    assert sc["status"] == "proposed"
    assert sc["source"]["kind"] == "inferred"
    history = sc.get("history") or []
    assert history
    assert QUOTE in json.dumps(history, ensure_ascii=False)


def test_new_route_same_id_explicit_inferred_source_demotes_and_keeps_history(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west"]},
        "status": "confirmed",
    }, quote=QUOTE)
    _add_scope(root, {
        "id": "west_only",
        "include": {"region": ["west"]},
        "source": {"kind": "inferred"},
    }, quote=OTHER_QUOTE)
    sc = _scope(root, "west_only")
    assert sc["status"] == "proposed"
    assert sc["source"]["kind"] == "inferred"
    history = sc.get("history") or []
    assert history
    assert QUOTE in json.dumps(history, ensure_ascii=False)


def test_new_route_allows_using_an_inferred_scope(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": ["west"]}})
    ws = Workspace(root)
    sc = ws.scope("west_only")
    assert sc["source"]["kind"] == "inferred"
    rec = run(root, {
        "metric": "amount",
        "current": ["2026-10-01", "2026-10-07"],
        "base": ["2026-09-01", "2026-09-07"],
        "scope": "west_only",
    }, write=False)
    assert rec["blocked"] is False


def test_old_workspace_still_refuses_inferred_unconfirmed_scope(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=False)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["scopes"]["draft"] = {
        "include": {"region": ["west"]},
        "exclude": {},
        "source": {"kind": "inferred", "date": TODAY.isoformat()},
        "status": "proposed",
    }
    _dump(root / "model.yaml", model)
    with pytest.raises(InferredNotADefinition) as ei:
        Workspace(root).scope("draft")
    assert ei.value.error_id == "inferred_not_a_definition"


def test_old_workspace_add_scope_without_status_stays_confirmed(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=False)
    _add_scope(root, {"id": "west_only", "include": {"region": ["west"]}})
    sc = _scope(root, "west_only")
    assert sc["status"] == "confirmed"
    assert sc["source"]["kind"] == "user"
    assert sc["source"]["quote"] == QUOTE


def test_old_correct_still_refuses_blank_quote_on_new_route(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    with pytest.raises(evolve.QuoteRequired) as ei:
        evolve.apply(root, {
            "type": "add_scope",
            "quote": "   ",
            "entry": {"id": "west_only", "include": {"region": ["west"]}},
        }, today=TODAY)
    assert ei.value.error_id == "quote_required"
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    assert not (model.get("scopes") or {})
