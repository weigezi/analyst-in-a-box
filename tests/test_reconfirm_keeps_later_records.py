"""Reconfirm rewrites only what confirm itself generates; later records stay.

Fictional tables only: orders (day, order_id, region, channel, amount) and, when a
second table is needed, regions or shipments. No demo answers are read.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import card, draft, evolve, intake, metric_def
from aib.run import run
from aib.workspace import Workspace

TODAY = dt.date(2026, 3, 1)
FILES = ("project.yaml", "model.yaml", "rules.yaml", "world.yaml")
QUOTE_SCOPE = "keep the east rows only, said after confirm"
QUOTE_METRIC = "per_id is amount divided by order count, confirmed after intake"
QUOTE_PRIORITY = "cut by channel first, then region"
QUOTE_MECH = "app orders rose because the east warehouse restocked"
QUOTE_EVENT = "a one-day channel outage on the app"
QUOTE_ACTION = "ask the east warehouse lead to check restock timing"
QUOTE_ALIAS = "the east region is also called coast"
QUOTE_DOC = "East warehouse restocked the week before the rise."
LATER_KEYS_MODEL = (
    "exploration", "purpose", "process", "must_answer", "industry", "profile",
    "dimension_fields", "relations", "decompositions", "families", "scopes",
)


def _orders_frame():
    rows = []
    start = pd.Timestamp("2025-01-06")
    for i in range(120):
        day = (start + pd.Timedelta(days=i)).date().isoformat()
        for j, (region, channel) in enumerate(
            [("east", "web"), ("west", "app"), ("east", "app"), ("west", "web")]
        ):
            rows.append({
                "day": day,
                "order_id": f"o{i:03d}{j}",
                "region": region,
                "channel": channel,
                "amount": 10 + i + j,
            })
    return pd.DataFrame(rows)


def _write_tables(folder: Path, *, with_regions=False, with_shipments=False) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    orders = folder / "orders.csv"
    _orders_frame().to_csv(orders, index=False)
    paths["orders"] = orders
    if with_regions:
        p = folder / "regions.csv"
        pd.DataFrame({"region": ["east", "west"], "zone": ["coast", "inland"]}).to_csv(p, index=False)
        paths["regions"] = p
    if with_shipments:
        rows = []
        start = pd.Timestamp("2025-01-06")
        for i in range(120):
            day = (start + pd.Timedelta(days=i)).date().isoformat()
            for j, (region, channel) in enumerate([("east", "web"), ("west", "app")]):
                rows.append({
                    "day": day,
                    "ship_id": f"s{i:03d}{j}",
                    "region": region,
                    "channel": channel,
                    "amount": 5 + i,
                })
        p = folder / "shipments.csv"
        pd.DataFrame(rows).to_csv(p, index=False)
        paths["shipments"] = p
    return paths


def _intake_answers(*, main="orders", dims=None, north="amount", share=0.5, extra=None, drop=()):
    ans = {
        "main_table": main,
        "date_column": "day",
        "measure_columns": ["amount"],
        "measure_roles": {"amount": "amount"},
        "order_id": "order_id" if main == "orders" else "ship_id",
        "template": "orders",
        "north_star": north,
        "dimensions": list(dims if dims is not None else ["region", "channel"]),
        "single_point_share": share,
        "reversal_column": "none",
        "derived_dimensions": "none",
    }
    if extra:
        ans.update(extra)
    for k in drop:
        ans.pop(k, None)
    return ans


def _old_answers(*, dims=None, north="amount", share=0.5, drop=()):
    ans = {
        "date_column": "day",
        "role:amount": "amount",
        "order_id": "order_id",
        "template": "orders",
        "north_star": north,
        "dimensions": list(dims if dims is not None else ["region", "channel"]),
        "single_point_share": share,
    }
    for k in drop:
        ans.pop(k, None)
    return ans


def _read_yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _dump_yaml(path: Path, data) -> None:
    path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")


def _problems(out) -> list[str]:
    raw = out.get("problems") if isinstance(out, dict) else None
    if not raw:
        return []
    return [str(x) for x in raw]


def _problem_text(out) -> str:
    return "\n".join(_problems(out))


def _solution_text(out) -> str:
    parts = _problems(out)
    nxt = out.get("next") if isinstance(out, dict) else None
    if nxt:
        parts.append(str(nxt))
    return "\n".join(parts)


def _workspace_digest(ws: Path) -> dict[str, str]:
    out = {}
    for path in sorted(ws.rglob("*")):
        if path.is_file():
            out[str(path.relative_to(ws))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _strip_timestamps(text: str) -> str:
    return re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", "<ts>", text)


def _setup_multi(tmp_path: Path):
    paths = _write_tables(tmp_path / "tables", with_regions=True)
    ws = tmp_path / "ws"
    intake.init([paths["orders"], paths["regions"]], ws, lang="en")
    answers = _intake_answers(extra={
        "kind:regions": "lookup",
        "link:orders.region>regions.region": "yes",
    })
    return ws, answers, intake.confirm


def _setup_single_new(tmp_path: Path):
    paths = _write_tables(tmp_path / "tables")
    ws = tmp_path / "ws"
    intake.init([paths["orders"]], ws, lang="en")
    return ws, _intake_answers(), intake.confirm


def _setup_old(tmp_path: Path):
    paths = _write_tables(tmp_path / "tables")
    ws = tmp_path / "ws"
    draft.init(paths["orders"], ws, lang="en")
    d = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    assert "kind" not in d
    return ws, _old_answers(), draft.confirm


SETUPS = {
    "multi": _setup_multi,
    "single_new": _setup_single_new,
    "old": _setup_old,
}


def _confirm(fn, ws, answers):
    return fn(ws, answers, today=TODAY)


def _record_later(ws: Path) -> dict:
    """Write the kinds of records that appear after the first confirm."""
    evolve.apply(ws, {
        "type": "add_scope",
        "quote": QUOTE_SCOPE,
        "entry": {
            "id": "east_only",
            "label": {"en": "East only", "zh": "仅东区"},
            "include": {"region": ["east"]},
            "exclude": {},
        },
    }, today=TODAY)
    evolve.apply(ws, {
        "type": "set_param",
        "quote": "raise the single-point share to 0.7 after seeing the cuts",
        "name": "single_point_min_share",
        "value": 0.7,
    }, today=TODAY)
    metric_def.apply_metric_definition(
        ws, "per_id", {"confirm": "yes"}, QUOTE_METRIC, today=TODAY.isoformat(),
    )
    evolve.apply(ws, {
        "type": "set_priority",
        "quote": QUOTE_PRIORITY,
        "metric": "amount",
        "order": ["channel", "region"],
    }, today=TODAY)
    evolve.apply(ws, {
        "type": "add_mechanism",
        "quote": QUOTE_MECH,
        "entry": {
            "id": "mech_restock",
            "claim": {"en": "east restock lifted app orders", "zh": "东区补货抬高了应用订单"},
            "entities": ["region:east", "channel:app"],
        },
    }, today=TODAY)
    evolve.apply(ws, {
        "type": "add_event",
        "quote": QUOTE_EVENT,
        "entry": {
            "id": "ev_outage",
            "kind": "internal",
            "what": {"en": "app channel outage", "zh": "应用渠道中断"},
            "start": "2025-04-30",
            "entities": ["channel:app"],
        },
    }, today=TODAY)
    evolve.apply(ws, {
        "type": "add_action",
        "quote": QUOTE_ACTION,
        "entry": {
            "id": "act_check",
            "action": {"en": "check east restock timing", "zh": "核对东区补货时间"},
            "owner": "east warehouse lead",
            "entities": ["region:east"],
        },
    }, today=TODAY)
    evolve.apply(ws, {
        "type": "add_alias",
        "quote": QUOTE_ALIAS,
        "entity": "region:east",
        "alias": "coast",
    }, today=TODAY)

    world = _read_yaml(ws / "world.yaml")
    world.setdefault("events", []).append({
        "id": "ev_from_doc",
        "kind": "internal",
        "what": {"en": "warehouse restock", "zh": "仓库补货"},
        "start": "2025-04-21",
        "entities": ["region:east"],
        "source": {"kind": "document", "ref": "notes.md", "quote": QUOTE_DOC, "date": TODAY.isoformat()},
        "status": "proposed",
        "history": [{"kind": "document", "quote": QUOTE_DOC, "change": "propose"}],
    })
    world.setdefault("mechanisms", []).append({
        "id": "mech_from_doc",
        "claim": {"en": "restock lifted east amount", "zh": "补货抬高了东区金额"},
        "entities": ["region:east"],
        "source": {"kind": "document", "ref": "notes.md", "quote": QUOTE_DOC, "date": TODAY.isoformat()},
        "status": "proposed",
        "history": [{"kind": "document", "quote": QUOTE_DOC, "change": "propose"}],
    })
    world["findings"] = [{
        "id": "find_east",
        "claim": {"en": "east carried most of the rise", "zh": "东区承担了大部分上升"},
        "source": {"kind": "user", "quote": "east carried most of the rise", "date": TODAY.isoformat()},
        "status": "confirmed",
        "history": [{"kind": "user", "quote": "east carried most of the rise", "change": "confirm"}],
    }]
    world["candidates"] = [{
        "id": "cand_weather",
        "claim": {"en": "weather is outside the tables", "zh": "天气不在这些表里"},
        "source": {"kind": "user", "quote": "weather is outside the tables", "date": TODAY.isoformat()},
        "status": "confirmed",
        "history": [{"kind": "user", "quote": "weather is outside the tables", "change": "confirm"}],
    }]
    _dump_yaml(ws / "world.yaml", world)

    model = _read_yaml(ws / "model.yaml")
    model["exploration"] = {
        "stage": "E1", "depth": "minimal", "explored_at": TODAY.isoformat(),
        "source": {"kind": "user", "quote": "explore the orders table", "date": TODAY.isoformat()},
        "status": "confirmed",
    }
    model["purpose"] = {"en": "see why amount moved", "zh": "看金额为什么动",
                        "source": {"kind": "user", "quote": "see why amount moved"}, "status": "confirmed"}
    model["process"] = {"key": ["order_id"], "why": "one row is one order",
                        "source": {"kind": "user", "quote": "one row is one order"}, "status": "confirmed"}
    model["must_answer"] = {
        "grain": {"text": "one order", "source": {"kind": "user", "quote": "one row is one order"}, "status": "confirmed"},
    }
    model["industry"] = {"selected": "retail e-commerce",
                         "source": {"kind": "user", "quote": "this is retail orders"}, "status": "confirmed"}
    model["profile"] = {"rows": 480, "note": "kept from exploration"}
    model["dimension_fields"] = {
        "region": {"column": "region", "source": {"kind": "user", "quote": "region is a cut"}, "status": "confirmed"},
        "channel": {"column": "channel", "source": {"kind": "user", "quote": "channel is a cut"}, "status": "confirmed"},
    }
    model["relations"] = [{
        "a": "region", "b": "channel",
        "source": {"kind": "user", "quote": "region and channel are both cuts"}, "status": "confirmed",
    }]
    model["decompositions"] = [{
        "id": "amount_by_orders",
        "formula": "amount",
        "source": {"kind": "user", "quote": "amount is the headline"}, "status": "confirmed",
    }]
    model["families"] = {
        "geography": {
            "id": "geography", "columns": ["region"],
            "source": {"kind": "user", "quote": "region is geography"}, "status": "confirmed",
            "history": [{"kind": "user", "quote": "region is geography", "change": "confirm"}],
        },
        "channel": {
            "id": "channel", "columns": ["channel"],
            "source": {"kind": "user", "quote": "channel is a family"}, "status": "confirmed",
        },
    }
    _dump_yaml(ws / "model.yaml", model)
    # Real approval hashes: a later run() refuses a fake card_hash once exploration is present.
    stamped = _read_yaml(ws / "model.yaml")
    fp = card.data_fingerprint(Workspace(ws))
    stamped["card_approval"] = {
        "approved_at": TODAY.isoformat(),
        "card_hash": card.card_hash(stamped),
        "columns_hash": fp.get("columns_hash"),
        "data_hash": fp.get("data_hash"),
        "row_count": fp.get("row_count"),
        "quote": "approve this direction",
    }
    _dump_yaml(ws / "model.yaml", stamped)

    project = _read_yaml(ws / "project.yaml")
    project["onboarding"] = {
        "E1_exploration": True, "E2_confirmed": True, "confirmed_at": TODAY.isoformat(),
        "source": {"kind": "user", "quote": "onboarding done"}, "status": "confirmed",
    }
    _dump_yaml(ws / "project.yaml", project)

    (ws / "new_route.json").write_text('{"route":"tables","kept":true}\n', encoding="utf-8")
    (ws / "materials.json").write_text('{"docs":["notes.md"]}\n', encoding="utf-8")
    (ws / "understanding.jsonl").write_text('{"note":"one row is one order"}\n', encoding="utf-8")
    return _snapshot_later(ws)


def _snapshot_later(ws: Path) -> dict:
    model = _read_yaml(ws / "model.yaml")
    world = _read_yaml(ws / "world.yaml")
    rules = _read_yaml(ws / "rules.yaml")
    project = _read_yaml(ws / "project.yaml")
    return {
        "scopes": model.get("scopes"),
        "threshold": rules["params"]["single_point_min_share"],
        "metric": model["metrics"]["per_id"],
        "priority": model["priorities"]["amount"],
        "mechanisms": world.get("mechanisms"),
        "events": world.get("events"),
        "actions": world.get("actions"),
        "east": next(e for e in world["entities"] if e["id"] == "region:east"),
        "findings": world.get("findings"),
        "candidates": world.get("candidates"),
        "families": model.get("families"),
        "later_model": {k: model.get(k) for k in LATER_KEYS_MODEL},
        "card_approval": model.get("card_approval"),
        "onboarding": project.get("onboarding"),
        "new_route": (ws / "new_route.json").read_bytes(),
        "materials": (ws / "materials.json").read_bytes(),
        "understanding": (ws / "understanding.jsonl").read_bytes(),
    }


def _assert_later_kept(ws: Path, before: dict, *, threshold_kept=True):
    after = _snapshot_later(ws)
    assert after["scopes"] == before["scopes"]
    assert after["scopes"]["east_only"]["source"]["quote"] == QUOTE_SCOPE
    assert after["scopes"]["east_only"]["status"] == "confirmed"
    if threshold_kept:
        assert after["threshold"] == before["threshold"]
        assert after["threshold"]["value"] == 0.7
        assert after["threshold"]["source"]["kind"] == "user"
    assert after["metric"]["status"] == "confirmed"
    assert after["metric"]["source"]["quote"] == QUOTE_METRIC
    assert after["metric"]["history"] == before["metric"]["history"]
    assert after["priority"] == before["priority"]
    assert after["priority"]["source"]["quote"] == QUOTE_PRIORITY
    assert after["priority"]["status"] == "confirmed"
    assert after["mechanisms"] == before["mechanisms"]
    assert after["events"] == before["events"]
    assert after["actions"] == before["actions"]
    assert after["east"]["aliases"] == before["east"]["aliases"]
    assert after["east"]["alias_sources"] == before["east"]["alias_sources"]
    assert after["findings"] == before["findings"]
    assert after["candidates"] == before["candidates"]
    assert after["families"] == before["families"]
    for key in LATER_KEYS_MODEL:
        assert after["later_model"][key] == before["later_model"][key], key
    assert after["onboarding"] == before["onboarding"]
    assert after["new_route"] == before["new_route"]
    assert after["materials"] == before["materials"]
    assert after["understanding"] == before["understanding"]
    mech = next(m for m in after["mechanisms"] if m["id"] == "mech_restock")
    assert mech["source"]["kind"] == "user" and mech["source"]["quote"] == QUOTE_MECH
    assert mech["status"] == "confirmed"
    doc_ev = next(e for e in after["events"] if e["id"] == "ev_from_doc")
    assert doc_ev["source"]["quote"] == QUOTE_DOC
    assert doc_ev["history"] == before["events"][-1]["history"] or doc_ev["source"]["kind"] == "document"


def _hand_totals(frame: pd.DataFrame, current, base):
    days = pd.to_datetime(frame["day"])
    cur_lo, cur_hi = pd.Timestamp(current[0]), pd.Timestamp(current[1])
    base_lo, base_hi = pd.Timestamp(base[0]), pd.Timestamp(base[1])
    cur = frame[(days >= cur_lo) & (days <= cur_hi)]["amount"].sum()
    bas = frame[(days >= base_lo) & (days <= base_hi)]["amount"].sum()
    return float(cur), float(bas)


def _run_and_check(ws: Path, first_run: dict, tmp_path: Path, frame: pd.DataFrame):
    out_dir = tmp_path / "run"
    summary = run(Workspace(ws), first_run, out_dir=out_dir)
    assert not summary.get("blocked"), [c for c in summary.get("checks") or [] if not c.get("pass")]
    w = Workspace(ws)
    current = tuple(first_run["current"])
    base_win = tuple(summary.get("base_window") or summary.get("base") or ())
    if len(base_win) != 2:
        # first_run base is a label; the run record stores the resolved window
        rec = json.loads((out_dir / "record.json").read_text(encoding="utf-8"))
        base_win = tuple(rec.get("base_window") or rec.get("base") or ())
    got_cur = float(w.total(first_run["metric"], current))
    if len(base_win) == 2:
        got_base = float(w.total(first_run["metric"], base_win))
        hand_cur, hand_base = _hand_totals(frame, current, base_win)
        assert got_cur == pytest.approx(hand_cur)
        assert got_base == pytest.approx(hand_base)
    else:
        days = pd.to_datetime(frame["day"])
        hand_cur = float(frame[(days >= pd.Timestamp(current[0]))
                               & (days <= pd.Timestamp(current[1]))]["amount"].sum())
        assert got_cur == pytest.approx(hand_cur)
    assert (out_dir / "report.en.md").exists()
    return summary


# ---------- later records survive reconfirm on each path ----------

@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_reconfirm_keeps_later_records(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    before = _record_later(ws)
    if path == "old":
        # with-record group: a successful confirm stores the input for the next comparison
        assert (ws / "confirm_input.json").is_file()
    out = _confirm(fn, ws, answers)
    _assert_later_kept(ws, before)
    _run_and_check(ws, out["first_run"], tmp_path, _orders_frame())


def test_change_main_then_confirm_keeps_later_records(tmp_path):
    paths = _write_tables(tmp_path / "tables", with_shipments=True)
    ws = tmp_path / "ws"
    d = intake.init([paths["orders"], paths["shipments"]], ws, lang="en")
    first = _intake_answers(extra={
        "kind:shipments": "ignore",
        "link:shipments.region>orders.region": "no",
        "link:shipments.channel>orders.channel": "no",
    })
    _confirm(intake.confirm, ws, first)
    before = _record_later(ws)
    second = _intake_answers(main="shipments", extra={
        "kind:orders": "ignore",
        "link:shipments.region>orders.region": "no",
        "link:shipments.channel>orders.channel": "no",
        "link:orders.region>shipments.region": "no",
        "link:orders.channel>shipments.channel": "no",
    })
    # Changing main may ask new questions; answer from the rewritten draft and confirm again.
    try:
        out = _confirm(intake.confirm, ws, second)
    except intake.NeedsAnswers:
        d2 = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
        filled = dict(second)
        for q in d2["questions"]:
            filled.setdefault(q["id"], q.get("suggested") if "suggested" in q else (
                [o["value"] if isinstance(o, dict) else o for o in (q.get("options") or [])][:1]
                if q.get("multi") else None
            ))
        if "measure_roles" not in filled:
            filled["measure_roles"] = {"amount": "amount"}
        if "measure_columns" not in filled:
            filled["measure_columns"] = ["amount"]
        out = _confirm(intake.confirm, ws, filled)
    model = _read_yaml(ws / "model.yaml")
    assert model.get("scopes") == before["scopes"]
    assert model["metrics"]["per_id"]["source"]["quote"] == QUOTE_METRIC
    world = _read_yaml(ws / "world.yaml")
    assert any(m.get("id") == "mech_restock" for m in world.get("mechanisms") or [])
    assert (ws / "new_route.json").read_bytes() == before["new_route"]
    assert out["first_run"]["metric"]


# ---------- this-time answers vs last answers vs later current values ----------

@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_different_answer_this_time_wins(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    _record_later(ws)
    changed = dict(answers)
    changed["dimensions"] = ["region"]
    changed["north_star"] = "id_count" if path == "old" else "id_count"
    if path != "old":
        # id_count is always built; north_star answer uses the metric id
        changed["north_star"] = "id_count"
    _confirm(fn, ws, changed)
    model = _read_yaml(ws / "model.yaml")
    assert list(model["dimensions"]) == ["region"]
    assert model["north_star"] == "id_count"
    # later records that do not depend on this answer stay
    assert "east_only" in (model.get("scopes") or {})
    world = _read_yaml(ws / "world.yaml")
    assert any(m.get("id") == "mech_restock" for m in world.get("mechanisms") or [])


@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_same_answer_keeps_later_threshold_and_names_it(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    before = _record_later(ws)
    out = _confirm(fn, ws, answers)
    rules = _read_yaml(ws / "rules.yaml")
    assert rules["params"]["single_point_min_share"]["value"] == 0.7
    assert rules["params"]["single_point_min_share"] == before["threshold"]
    text = _problem_text(out).lower()
    assert "0.7" in text or "single_point" in text or "threshold" in text or "现值" in _problem_text(out)


@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_unanswered_last_time_then_explicit_default_is_this_time_change(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    first = dict(answers)
    first.pop("single_point_share")
    _confirm(fn, ws, first)
    rules = _read_yaml(ws / "rules.yaml")
    rules["params"]["single_point_min_share"] = {
        "value": 0.7,
        "source": {"kind": "user", "date": TODAY.isoformat(), "quote": "use 0.7"},
        "status": "confirmed",
    }
    _dump_yaml(ws / "rules.yaml", rules)
    second = dict(answers)
    second["single_point_share"] = 0.5  # explicit default
    _confirm(fn, ws, second)
    rules = _read_yaml(ws / "rules.yaml")
    assert rules["params"]["single_point_min_share"]["value"] == 0.5


@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_answered_then_unanswered_then_same_answer_keeps_later_value(path, tmp_path):
    """Last answered 0.5, a confirm in between omitted the item, then 0.5 again: keep 0.7."""
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    rules = _read_yaml(ws / "rules.yaml")
    rules["params"]["single_point_min_share"] = {
        "value": 0.7,
        "source": {"kind": "user", "date": TODAY.isoformat(), "quote": "use 0.7 after the first confirm"},
        "status": "confirmed",
        "history": [{"kind": "user", "quote": "use 0.7 after the first confirm", "change": "set_param"}],
    }
    _dump_yaml(ws / "rules.yaml", rules)
    omitted = dict(answers)
    omitted.pop("single_point_share")
    _confirm(fn, ws, omitted)
    kept = _read_yaml(ws / "rules.yaml")["params"]["single_point_min_share"]
    assert kept["value"] == 0.7
    out = _confirm(fn, ws, answers)  # same 0.5 as the first confirm
    again = _read_yaml(ws / "rules.yaml")["params"]["single_point_min_share"]
    assert again["value"] == 0.7
    assert again["source"]["quote"] == "use 0.7 after the first confirm"
    text = _problem_text(out)
    assert "0.7" in text or "single_point" in text.lower() or "threshold" in text.lower() or "现值" in text


# ---------- old single-table: with and without confirm_input.json ----------

def test_old_path_with_saved_input_compares_against_confirm_input(tmp_path):
    ws, answers, fn = _setup_old(tmp_path)
    _confirm(fn, ws, answers)
    saved = json.loads((ws / "confirm_input.json").read_text(encoding="utf-8"))
    assert saved.get("answers", saved).get("single_point_share") == 0.5 or saved.get("single_point_share") == 0.5
    _record_later(ws)
    out = _confirm(fn, ws, answers)
    assert _read_yaml(ws / "rules.yaml")["params"]["single_point_min_share"]["value"] == 0.7
    assert _read_yaml(ws / "model.yaml")["scopes"]["east_only"]["source"]["quote"] == QUOTE_SCOPE
    assert _problems(out)


def test_old_path_without_saved_input_uses_this_input_and_keeps_the_rest(tmp_path):
    ws, answers, fn = _setup_old(tmp_path)
    _confirm(fn, ws, answers)
    _record_later(ws)
    saved = ws / "confirm_input.json"
    if saved.exists():
        saved.unlink()
    # Simulate a workspace confirmed before confirm_input.json existed.
    intake_rec = ws / "intake.json"
    if intake_rec.exists():
        intake_rec.unlink()
    out = _confirm(fn, ws, answers)
    model = _read_yaml(ws / "model.yaml")
    # scopes were not in this input: keep the current value
    assert model["scopes"]["east_only"]["source"]["quote"] == QUOTE_SCOPE
    # threshold was in this input: this time wins, and the overwrite of 0.7 is named
    assert _read_yaml(ws / "rules.yaml")["params"]["single_point_min_share"]["value"] == 0.5
    text = _problem_text(out)
    assert text
    assert "east_only" in text or "scope" in text.lower() or "范围" in text
    assert "0.7" in text or "single_point" in text.lower() or "threshold" in text.lower() or "阈值" in text


def test_old_path_failed_confirm_does_not_write_or_change_confirm_input(tmp_path):
    ws, answers, fn = _setup_old(tmp_path)
    bad = dict(answers)
    bad.pop("role:amount")
    with pytest.raises(ValueError):
        _confirm(fn, ws, bad)
    assert not (ws / "confirm_input.json").exists()
    _confirm(fn, ws, answers)
    before = (ws / "confirm_input.json").read_bytes()
    with pytest.raises(ValueError):
        _confirm(fn, ws, bad)
    assert (ws / "confirm_input.json").read_bytes() == before


# ---------- conflicts stay, and are named ----------

@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_brought_back_scope_that_names_a_dropped_dimension_is_kept_and_named(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    evolve.apply(ws, {
        "type": "add_scope",
        "quote": "keep app rows only",
        "entry": {
            "id": "app_only",
            "label": {"en": "App only", "zh": "仅应用"},
            "include": {"channel": ["app"]},
            "exclude": {},
        },
    }, today=TODAY)
    changed = dict(answers)
    changed["dimensions"] = ["region"]
    out = _confirm(fn, ws, changed)
    scopes = _read_yaml(ws / "model.yaml").get("scopes") or {}
    assert scopes["app_only"]["include"] == {"channel": ["app"]}
    assert scopes["app_only"]["source"]["quote"] == "keep app rows only"
    text = _problem_text(out)
    assert "app_only" in text or "channel" in text
    summary = run(Workspace(ws), out["first_run"], out_dir=tmp_path / "run_conflict")
    assert summary.get("blocked"), [c for c in summary.get("checks") or [] if not c.get("pass")]
    detail = " ".join(str(c.get("detail") or "") for c in summary.get("checks") or [])
    assert "channel" in detail or "app_only" in detail
    solution = _solution_text(out)
    assert "confirm" in solution.lower()
    assert "correct" in solution.lower()
    assert "retire" not in solution.lower()
    # Follow the returned solution: confirm again and select the dropped dimension.
    restored = _confirm(fn, ws, answers)
    _run_and_check(ws, restored["first_run"], tmp_path, _orders_frame())


# ---------- card_approval ----------

@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_card_approval_kept_when_approved_content_unchanged(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    before = _record_later(ws)
    _confirm(fn, ws, answers)
    model = _read_yaml(ws / "model.yaml")
    assert model.get("card_approval") == before["card_approval"]


@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_card_approval_dropped_when_approved_content_changed(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    _record_later(ws)
    changed = dict(answers)
    changed["north_star"] = "id_count"
    out = _confirm(fn, ws, changed)
    model = _read_yaml(ws / "model.yaml")
    assert "card_approval" not in model or not model.get("card_approval")
    text = _problem_text(out).lower()
    assert "card_approval" in text or "approv" in text or "批准" in _problem_text(out)


# ---------- first confirm on a workspace with no later records ----------

@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_first_confirm_without_later_records_matches_a_twin_workspace(path, tmp_path):
    ws1, answers, fn = SETUPS[path](tmp_path / "a")
    out1 = _confirm(fn, ws1, answers)
    # rebuild the same path in a second folder
    if path == "multi":
        ws2, answers2, fn2 = _setup_multi(tmp_path / "b")
    elif path == "single_new":
        ws2, answers2, fn2 = _setup_single_new(tmp_path / "b")
    else:
        ws2, answers2, fn2 = _setup_old(tmp_path / "b")
    out2 = _confirm(fn2, ws2, answers2)
    for name in ("model.yaml", "rules.yaml", "world.yaml"):
        assert (ws1 / name).read_bytes() == (ws2 / name).read_bytes()
    p1 = _read_yaml(ws1 / "project.yaml")
    p2 = _read_yaml(ws2 / "project.yaml")
    # Old single-table stores an absolute data path; the rest of project.yaml must match.
    if path == "old":
        p1["sources"]["data"]["path"] = "orders.csv"
        p2["sources"]["data"]["path"] = "orders.csv"
    assert p1 == p2
    assert out1["north_star"] == out2["north_star"]
    assert out1["dimensions"] == out2["dimensions"]
    if path == "old":
        # adding confirm_input.json is allowed; the four files stay the original shape
        assert "problems" not in out1 or out1.get("problems") in (None, [])


# ---------- rework: failed confirm leaves the workspace unchanged ----------

def _expect_confirm_failure(fn, ws, answers):
    before = _workspace_digest(ws)
    with pytest.raises(Exception) as caught:
        _confirm(fn, ws, answers)
    assert not isinstance(caught.value, intake.NeedsAnswers)
    assert _workspace_digest(ws) == before
    return caught.value


@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_failed_confirm_bad_date_column_leaves_workspace_unchanged(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    _record_later(ws)
    bad = dict(answers)
    bad["date_column"] = "no_such_date"
    _expect_confirm_failure(fn, ws, bad)
    project = _read_yaml(ws / "project.yaml")
    if path == "old":
        assert "columns" in project
    assert project.get("onboarding")


def test_old_path_bad_dimensions_leaves_workspace_unchanged(tmp_path):
    ws, answers, fn = _setup_old(tmp_path)
    _confirm(fn, ws, answers)
    _record_later(ws)
    before_project = _read_yaml(ws / "project.yaml")
    assert "columns" in before_project and before_project.get("onboarding")
    bad = dict(answers)
    bad["dimensions"] = ["no_such_col"]
    _expect_confirm_failure(fn, ws, bad)
    project = _read_yaml(ws / "project.yaml")
    assert project.get("columns") == before_project.get("columns")
    assert project.get("onboarding") == before_project.get("onboarding")


@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_missing_role_is_failure_or_needs_answers_without_rewriting_records(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    before = _workspace_digest(ws)
    bad = dict(answers)
    if path == "old":
        bad.pop("role:amount")
        with pytest.raises(ValueError):
            _confirm(fn, ws, bad)
        assert _workspace_digest(ws) == before
    else:
        bad.pop("measure_roles")
        with pytest.raises(intake.NeedsAnswers):
            _confirm(fn, ws, bad)
        after = _workspace_digest(ws)
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        assert changed in ([], ["draft.json"])


def test_needs_answers_only_changes_draft_json(tmp_path):
    paths = _write_tables(tmp_path / "tables", with_shipments=True)
    ws = tmp_path / "ws"
    intake.init([paths["orders"], paths["shipments"]], ws, lang="en")
    first = _intake_answers(extra={
        "kind:shipments": "ignore",
        "link:shipments.region>orders.region": "no",
        "link:shipments.channel>orders.channel": "no",
    })
    _confirm(intake.confirm, ws, first)
    _record_later(ws)
    before = _workspace_digest(ws)
    with pytest.raises(intake.NeedsAnswers):
        _confirm(intake.confirm, ws, {"main_table": "shipments"})
    after = _workspace_digest(ws)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    assert changed == ["draft.json"]
    assert _read_yaml(ws / "model.yaml").get("scopes")
    assert _read_yaml(ws / "project.yaml").get("onboarding")


# ---------- rework: same value, later current, never-stored item ----------

@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_same_threshold_written_as_string_keeps_later_value(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    rules = _read_yaml(ws / "rules.yaml")
    rules["params"]["single_point_min_share"] = {
        "value": 0.7,
        "source": {"kind": "user", "date": TODAY.isoformat(), "quote": "use 0.7"},
        "status": "confirmed",
    }
    _dump_yaml(ws / "rules.yaml", rules)
    again = dict(answers)
    again["single_point_share"] = "0.5"
    out = _confirm(fn, ws, again)
    kept = _read_yaml(ws / "rules.yaml")["params"]["single_point_min_share"]
    assert kept["value"] == 0.7
    assert kept["source"]["quote"] == "use 0.7"
    text = _problem_text(out)
    assert "0.7" in text or "single_point" in text.lower() or "threshold" in text.lower() or "现值" in text


@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_same_north_star_answer_keeps_later_changed_north_star(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    model = _read_yaml(ws / "model.yaml")
    assert "id_count" in (model.get("metrics") or {})
    model["north_star"] = "id_count"
    _dump_yaml(ws / "model.yaml", model)
    out = _confirm(fn, ws, answers)
    assert _read_yaml(ws / "model.yaml")["north_star"] == "id_count"
    text = _problem_text(out)
    assert "id_count" in text or "north" in text.lower() or "北极星" in text


@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_answered_omitted_then_same_string_answer_keeps_later_value(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    rules = _read_yaml(ws / "rules.yaml")
    rules["params"]["single_point_min_share"] = {
        "value": 0.7,
        "source": {"kind": "user", "date": TODAY.isoformat(), "quote": "use 0.7 after the first confirm"},
        "status": "confirmed",
    }
    _dump_yaml(ws / "rules.yaml", rules)
    omitted = dict(answers)
    omitted.pop("single_point_share")
    _confirm(fn, ws, omitted)
    assert _read_yaml(ws / "rules.yaml")["params"]["single_point_min_share"]["value"] == 0.7
    again = dict(answers)
    again["single_point_share"] = "0.5"
    out = _confirm(fn, ws, again)
    kept = _read_yaml(ws / "rules.yaml")["params"]["single_point_min_share"]
    assert kept["value"] == 0.7
    text = _problem_text(out)
    assert "0.7" in text or "single_point" in text.lower() or "threshold" in text.lower() or "现值" in text


def test_old_path_never_stored_item_then_explicit_answer_writes_this_and_names_both(tmp_path):
    ws, answers, fn = _setup_old(tmp_path)
    _confirm(fn, ws, answers)
    _record_later(ws)
    saved = ws / "confirm_input.json"
    if saved.exists():
        saved.unlink()
    omitted = dict(answers)
    omitted.pop("single_point_share")
    _confirm(fn, ws, omitted)
    assert _read_yaml(ws / "rules.yaml")["params"]["single_point_min_share"]["value"] == 0.7
    out = _confirm(fn, ws, answers)  # explicit 0.5; last record never stored this item
    assert _read_yaml(ws / "rules.yaml")["params"]["single_point_min_share"]["value"] == 0.5
    text = _problem_text(out)
    assert "0.7" in text and "0.5" in text


# ---------- rework: second confirm does not add empty findings ----------

@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_second_same_confirm_keeps_report_definitions_and_fingerprint(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    first = _confirm(fn, ws, answers)
    world_first = _read_yaml(ws / "world.yaml")
    assert "findings" not in world_first
    assert "candidates" not in world_first
    run1 = run(Workspace(ws), first["first_run"], out_dir=tmp_path / "run1")
    report_en = (tmp_path / "run1" / "report.en.md").read_text(encoding="utf-8")
    report_zh = (tmp_path / "run1" / "report.zh.md").read_text(encoding="utf-8")
    second = _confirm(fn, ws, answers)
    world_second = _read_yaml(ws / "world.yaml")
    assert "findings" not in world_second
    assert "candidates" not in world_second
    run2 = run(Workspace(ws), second["first_run"], out_dir=tmp_path / "run2")
    assert run2.get("definitions") == run1.get("definitions")
    assert run2.get("fingerprint") == run1.get("fingerprint")
    assert _strip_timestamps((tmp_path / "run2" / "report.en.md").read_text(encoding="utf-8")) == _strip_timestamps(report_en)
    assert _strip_timestamps((tmp_path / "run2" / "report.zh.md").read_text(encoding="utf-8")) == _strip_timestamps(report_zh)


# ---------- rework: conflict solution, retire is not a solution ----------

@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_conflict_solution_mentions_reapproval_when_card_approval_dropped(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    _record_later(ws)
    evolve.apply(ws, {
        "type": "add_scope",
        "quote": "keep app rows only",
        "entry": {
            "id": "app_only",
            "label": {"en": "App only", "zh": "仅应用"},
            "include": {"channel": ["app"]},
            "exclude": {},
        },
    }, today=TODAY)
    changed = dict(answers)
    changed["dimensions"] = ["region"]
    out = _confirm(fn, ws, changed)
    assert "card_approval" not in _read_yaml(ws / "model.yaml")
    solution = _solution_text(out)
    assert "confirm-card" in solution
    assert "retire" not in solution.lower()
    with pytest.raises(card.CardNotApproved):
        run(Workspace(ws), out["first_run"], out_dir=tmp_path / "run_conflict_approval")
    # Re-approve only because the confirm return already named confirm-card.
    assert "confirm-card" in solution
    from aib.confirm_card import confirm_card
    confirm_card(ws, {"card": "approve_direction", "quote": "approve the card again after the conflict"})
    summary = run(Workspace(ws), out["first_run"], out_dir=tmp_path / "run_conflict_after_approval")
    failed = [c for c in summary.get("checks") or [] if not c.get("pass")]
    assert any(c.get("check") == "workspace_valid" for c in failed), failed
    detail = " ".join(str(c.get("detail") or "") for c in failed)
    assert "app_only" in detail or "channel" in detail
    # Follow the conflict solution already written in the confirm return.
    assert "run confirm again" in solution.lower()
    restored = _confirm(fn, ws, answers)
    restored_text = _solution_text(restored)
    if "card_approval" not in _read_yaml(ws / "model.yaml"):
        assert "confirm-card" in restored_text
        confirm_card(ws, {"card": "approve_direction", "quote": "approve the card again after clearing the conflict"})
    _run_and_check(ws, restored["first_run"], tmp_path, _orders_frame())


@pytest.mark.parametrize("path", ["multi", "single_new", "old"])
def test_retiring_conflict_scope_does_not_unblock_default_question(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    evolve.apply(ws, {
        "type": "add_scope",
        "quote": "keep app rows only",
        "entry": {
            "id": "app_only",
            "label": {"en": "App only", "zh": "仅应用"},
            "include": {"channel": ["app"]},
            "exclude": {},
        },
    }, today=TODAY)
    changed = dict(answers)
    changed["dimensions"] = ["region"]
    out = _confirm(fn, ws, changed)
    assert "retire" not in _solution_text(out).lower()
    evolve.apply(ws, {
        "type": "retire",
        "quote": "retire the app-only scope",
        "bucket": "scopes",
        "id": "app_only",
    }, today=TODAY)
    summary = run(Workspace(ws), out["first_run"], out_dir=tmp_path / "run_retired")
    assert summary.get("blocked")
    detail = " ".join(str(c.get("detail") or "") for c in summary.get("checks") or [])
    assert "channel" in detail or "app_only" in detail
    scopes = _read_yaml(ws / "model.yaml").get("scopes") or {}
    assert scopes["app_only"]["include"] == {"channel": ["app"]}
    assert scopes["app_only"]["status"] == "retired"


def _intake_record(ws: Path) -> dict:
    return json.loads((ws / "intake.json").read_text(encoding="utf-8"))


def _stored_measure_roles(ws: Path) -> dict:
    rec = _intake_record(ws)
    answers = rec.get("answers") or {}
    last = rec.get("last_answers") or {}
    roles = answers.get("measure_roles")
    if not isinstance(roles, dict):
        roles = last.get("measure_roles")
    assert isinstance(roles, dict), rec
    return roles


def _orders_with_qty_frame():
    frame = _orders_frame()
    frame["qty"] = [1 + (i % 4) for i in range(len(frame))]
    return frame


def _setup_two_measures(path: str, tmp_path: Path):
    paths_dir = tmp_path / "tables"
    paths_dir.mkdir(parents=True, exist_ok=True)
    orders = paths_dir / "orders.csv"
    _orders_with_qty_frame().to_csv(orders, index=False)
    ws = tmp_path / "ws"
    extra = {
        "measure_columns": ["amount", "qty"],
        "measure_roles": {"amount": "amount", "qty": "quantity"},
    }
    if path == "multi":
        regions = paths_dir / "regions.csv"
        pd.DataFrame({"region": ["east", "west"], "zone": ["coast", "inland"]}).to_csv(regions, index=False)
        intake.init([orders, regions], ws, lang="en")
        answers = _intake_answers(extra={
            **extra,
            "kind:regions": "lookup",
            "link:orders.region>regions.region": "yes",
        })
    else:
        intake.init([orders], ws, lang="en")
        answers = _intake_answers(extra=extra)
    return ws, answers, intake.confirm


@pytest.mark.parametrize("path", ["multi", "single_new"])
def test_reconfirm_without_measure_roles_keeps_stored_roles(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    first = _confirm(fn, ws, answers)
    _record_later(ws)
    before_model = _read_yaml(ws / "model.yaml")
    omitted = dict(answers)
    omitted.pop("measure_roles")
    out = _confirm(fn, ws, omitted)
    rec = _intake_record(ws)
    assert (rec.get("answers") or {}).get("measure_roles", {}).get("amount") == "amount"
    assert _stored_measure_roles(ws).get("amount") == "amount"
    assert _read_yaml(ws / "model.yaml") == before_model
    summary = run(Workspace(ws), out["first_run"], out_dir=tmp_path / "run_keep_roles")
    assert not summary.get("blocked"), [c for c in summary.get("checks") or [] if not c.get("pass")]
    assert first["first_run"]["metric"]


@pytest.mark.parametrize("path", ["multi", "single_new"])
def test_reconfirm_explicit_measure_role_replaces_stored_role(path, tmp_path):
    ws, answers, fn = SETUPS[path](tmp_path)
    _confirm(fn, ws, answers)
    _record_later(ws)
    changed = dict(answers)
    changed["measure_roles"] = {"amount": "quantity"}
    _confirm(fn, ws, changed)
    rec = _intake_record(ws)
    assert (rec.get("answers") or {}).get("measure_roles", {}).get("amount") == "quantity"
    assert _stored_measure_roles(ws).get("amount") == "quantity"


@pytest.mark.parametrize("path", ["multi", "single_new"])
def test_reconfirm_partial_measure_roles_keeps_unanswered_and_drops_unselected(path, tmp_path):
    ws, answers, fn = _setup_two_measures(path, tmp_path)
    _confirm(fn, ws, answers)
    _record_later(ws)
    partial = dict(answers)
    partial["measure_roles"] = {"qty": "amount"}
    _confirm(fn, ws, partial)
    rec = _intake_record(ws)
    stored = (rec.get("answers") or {}).get("measure_roles")
    assert stored == {"amount": "amount", "qty": "amount"}
    assert _stored_measure_roles(ws) == {"amount": "amount", "qty": "amount"}
    dropped = dict(answers)
    dropped["measure_columns"] = ["amount"]
    dropped.pop("measure_roles")
    _confirm(fn, ws, dropped)
    rec = _intake_record(ws)
    stored = (rec.get("answers") or {}).get("measure_roles")
    assert stored == {"amount": "amount"}
    assert "qty" not in _stored_measure_roles(ws)
    assert (rec.get("last_answers") or {}).get("measure_roles") == {"amount": "amount"}
