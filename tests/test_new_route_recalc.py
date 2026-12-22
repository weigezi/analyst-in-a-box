"""New-route two-pass recalc: guessed scopes, unconfirmed filters, followup drill-down.

Neutral tables only: orders with day, region, channel, kind, amount.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, evolve, followup
from aib.defaults import rules as default_rules
from aib.run import run
from aib.workspace import InferredNotADefinition, Workspace

TODAY = dt.date(2026, 12, 22)
QUOTE = "keep the west region only"
CONFIRM_QUOTE = "west only, confirmed in these words"
REPO = Path(__file__).resolve().parents[1]
BASE_SHA = "1dbea6b42a5b64deeac575efac5bf2da2eb9893f"
CUR = ["2026-10-01", "2026-10-30"]
BASE = ["2026-09-01", "2026-09-30"]
CUR7 = ["2026-10-01", "2026-10-07"]
BASE7 = ["2026-09-01", "2026-09-07"]
NEW_KEYS = ("sources_used", "question_given", "recalc", "followup_origin")
ITEM_KEYS = (
    "item_type", "id", "dimension", "include", "exclude", "values", "origin",
    "source_kind", "status", "quote", "matched_in_question", "inherited_from",
    "parent_origin", "from_scope", "from_run", "slot", "overridden_by_drill_down",
    "removed_in_recalc",
)


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _invoke(capsys, *argv):
    try:
        rc = cli.main(list(argv))
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1
    cap = capsys.readouterr()
    payload = json.loads(cap.out) if cap.out.strip() else None
    return rc, payload, cap.err


def _cli_run(capsys, ws: Path, out: Path, *extra: str):
    rc, payload, err = _invoke(
        capsys, "run", "--workspace", str(ws), "--metric", "amount",
        "--current", CUR[0], CUR[1], "--base", BASE[0], BASE[1],
        "--out", str(out), *extra,
    )
    rec = json.loads((out / "record.json").read_text(encoding="utf-8")) if (out / "record.json").exists() else None
    return rc, payload, err, rec


def _cli_followup(capsys, ws: Path, parent: Path, out: Path, slot: str | None = None, dimensions: str | None = None):
    argv = ["followup", "--workspace", str(ws), "--from", str(parent), "--out", str(out)]
    if slot:
        argv.extend(["--slot", slot])
    if dimensions:
        argv.extend(["--dimensions", dimensions])
    rc, payload, err = _invoke(capsys, *argv)
    rec = json.loads((out / "record.json").read_text(encoding="utf-8")) if (out / "record.json").exists() else None
    cfg = followup.config(parent, slot, dimensions.split(",") if dimensions else None)
    return rc, payload, err, rec, cfg


def _jump_rows(*, days=30, with_kind=True, proportional=False, equal_change=False):
    rows = []
    months = (("2026-09", False), ("2026-10", True))
    for month, current in months:
        for day in range(1, days + 1):
            for region in ("east", "west"):
                channels = ("app", "web") if with_kind or True else ("app",)
                for channel in ("app", "web"):
                    kinds = ("k1", "k2") if with_kind else (None,)
                    for kind in kinds:
                        if proportional:
                            amt = (20 if region == "west" else 10) * (1.2 if current else 1.0)
                        elif equal_change:
                            amt = 10 + (2 if current else 0)
                        else:
                            amt = 10
                            if current:
                                if region == "west" and channel == "app" and (kind in (None, "k1")):
                                    amt = 50
                                elif region == "west" and channel == "app":
                                    amt = 20
                                elif region == "west":
                                    amt = 12
                                else:
                                    amt = 11
                        row = {"day": f"{month}-{day:02d}", "region": region, "channel": channel, "amount": amt}
                        if with_kind:
                            row["kind"] = kind
                        rows.append(row)
    return pd.DataFrame(rows)


def _write_ws(root: Path, *, new_route: bool, dims=("region", "channel", "kind"), days=30,
              proportional=False, equal_change=False, small=False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    with_kind = "kind" in dims
    df = _jump_rows(days=7 if small else days, with_kind=with_kind, proportional=proportional,
                    equal_change=equal_change)
    if "channel" not in dims:
        df = df.drop(columns=["channel"]).drop_duplicates()
    if "kind" not in dims and "kind" in df.columns:
        df = df.drop(columns=["kind"]).drop_duplicates()
    df.to_csv(root / "orders.csv", index=False)
    dim_spec = {}
    if "region" in dims:
        dim_spec["region"] = {"label": "Region", "column": "region"}
    if "channel" in dims:
        dim_spec["channel"] = {"label": {"en": "Channel", "zh": "渠道"}, "column": "channel"}
    if "kind" in dims:
        dim_spec["kind"] = {"label": "Kind", "column": "kind"}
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
                "dimensions": list(dims),
            },
        },
        "metrics": {"amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"}},
        "dimensions": dim_spec,
        "priorities": {},
        "comparisons": [{"id": "sides", "dimension": "region", "sides": ["east", "west"], "segment_by": "channel"}]
        if "channel" in dims else [],
        "scopes": {},
    })
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    if new_route:
        (root / "new_route.json").write_text(
            json.dumps({"route": "new", "created": TODAY.isoformat()}), encoding="utf-8"
        )
    return root


def _add_scope(root: Path, entry: dict, quote: str = QUOTE) -> dict:
    return evolve.apply(root, {"type": "add_scope", "quote": quote, "entry": entry}, today=TODAY)


def _scope(root: Path, sid: str) -> dict:
    return yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))["scopes"][sid]


def _cfg(**extra) -> dict:
    cfg = {"metric": "amount", "current": list(CUR), "base": list(BASE),
           "dimensions": ["channel", "region", "kind"]}
    cfg.update(extra)
    return cfg


def _run(root: Path, out: Path | None = None, **extra) -> dict:
    return run(root, _cfg(**extra), out_dir=out)


def _numbers(rec: dict) -> dict:
    q = rec["qualify"]
    out = {
        "total_base": q["total_base"],
        "total_cur": q["total_cur"],
        "change": q["total_cur"] - q["total_base"],
    }
    if rec.get("order") == "second_sides" and rec.get("cuts"):
        result = rec["cuts"][0].get("result") or {}
        out.update(growth_a=result.get("growth_a"), growth_b=result.get("growth_b"), gap=result.get("gap"))
    return out


def _close(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        scale = max(abs(float(a)), abs(float(b)), 1.0)
        return abs(float(a) - float(b)) <= 1e-9 * scale
    return a == b


def _assert_numbers_equal(got: dict, expected: dict) -> None:
    assert set(got) == set(expected)
    for key in expected:
        assert _close(got[key], expected[key]), (key, got[key], expected[key])


def _items(rec: dict, **match) -> list[dict]:
    found = []
    for item in rec.get("sources_used") or []:
        if all(item.get(k) == v for k, v in match.items()):
            found.append(item)
    return found


def _one(rec: dict, **match) -> dict:
    found = _items(rec, **match)
    assert len(found) == 1, (match, rec.get("sources_used"))
    return found[0]


def _assert_new_fields(rec: dict) -> None:
    for key in NEW_KEYS:
        assert key in rec, key
    for item in rec["sources_used"]:
        for key in ITEM_KEYS:
            assert key in item, key
    recalc = rec["recalc"]
    for key in ("status", "removed", "numbers_with", "numbers_without", "changed",
                "without_blocked", "with_base_empty", "without_base_empty", "error"):
        assert key in recalc, key


def _slot_id(rec: dict, dimension: str, value: str | None = None) -> str:
    for slot in rec.get("slots") or []:
        if slot.get("dimension") == dimension and (value is None or str(slot.get("value")) == str(value)):
            return slot["id"]
    raise AssertionError(f"no slot {dimension}={value} in {[s.get('id') for s in rec.get('slots') or []]}")


def _write_model_scope(root: Path, sid: str, body: dict) -> None:
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model.setdefault("scopes", {})[sid] = body
    _dump(root / "model.yaml", model)


def _record_without_created(path: Path) -> dict:
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec.pop("created_at", None)
    return rec


def _baseline_env(tmp: Path) -> dict:
    dest = tmp / "baseline_pkg"
    dest.mkdir(parents=True, exist_ok=True)
    archive = subprocess.check_output(
        ["git", "archive", BASE_SHA, "skills/analyst-in-a-box"],
        cwd=REPO,
    )
    subprocess.run(["tar", "-x", "-C", str(dest)], input=archive, check=True)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(dest / "skills/analyst-in-a-box/scripts")
    return env


def _run_baseline(env: dict, ws: Path, out: Path, config: dict) -> None:
    payload = json.dumps({"ws": str(ws), "out": str(out), "config": config})
    script = (
        "import json,sys\n"
        "from aib.run import run\n"
        "p=json.loads(sys.argv[1])\n"
        "run(p['ws'], p['config'], out_dir=p['out'])\n"
    )
    subprocess.check_call([sys.executable, "-c", script, payload], env=env, cwd=str(REPO))


def _followup_baseline(env: dict, ws: Path, parent: Path, out: Path, slot: str | None, dimensions: list | None) -> dict:
    payload = json.dumps({
        "ws": str(ws), "parent": str(parent), "out": str(out),
        "slot": slot, "dimensions": dimensions,
    })
    script = (
        "import json,sys\n"
        "from aib.followup import config\n"
        "from aib.run import run\n"
        "p=json.loads(sys.argv[1])\n"
        "cfg=config(p['parent'], p['slot'], p['dimensions'])\n"
        "run(p['ws'], cfg, out_dir=p['out'])\n"
        "print(json.dumps(cfg, default=str))\n"
    )
    raw = subprocess.check_output([sys.executable, "-c", script, payload], env=env, cwd=str(REPO))
    return json.loads(raw.decode("utf-8"))


def _strip_html_created(text: str, created: str | None) -> str:
    if created:
        return text.replace(created, "CREATED_AT")
    return text


# ---------- 1–11 ordinary recalc ----------

def test_01_guessed_scope_changes_numbers(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True, dims=("region",))
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}})
    rec = _run(root, tmp_path / "scoped", scope="west_only", dimensions=["region"], id="s1")
    plain = _run(root, tmp_path / "plain", dimensions=["region"], id="p1")
    _assert_new_fields(rec)
    item = _one(rec, item_type="scope", id="west_only")
    assert item["origin"] == "guessed"
    assert rec["recalc"]["status"] == "done"
    assert rec["recalc"]["changed"] is True
    _assert_numbers_equal(rec["recalc"]["numbers_without"], _numbers(plain))
    assert rec["recalc"]["removed"] == [{"item_type": "scope", "id": "west_only", "dimension": None}]


def test_02_guessed_scope_does_not_change_numbers(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True, dims=("region",), proportional=True)
    _add_scope(root, {"id": "all_regions", "include": {"region": ["east", "west"]}})
    rec = _run(root, tmp_path / "scoped", scope="all_regions", dimensions=["region"], id="s2")
    _assert_new_fields(rec)
    item = _one(rec, item_type="scope", id="all_regions")
    assert item["origin"] == "guessed"
    assert rec["recalc"]["status"] == "done"
    assert {"item_type": "scope", "id": "all_regions", "dimension": None} in rec["recalc"]["removed"]
    assert rec["recalc"]["changed"] is False
    _assert_numbers_equal(rec["recalc"]["numbers_with"], {
        "total_base": 900, "total_cur": 1080, "change": 180,
    })
    _assert_numbers_equal(rec["recalc"]["numbers_without"], rec["recalc"]["numbers_with"])


def test_03_confirmed_scope_with_quote_skips_recalc(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True, dims=("region",))
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    rec = _run(root, tmp_path / "out", scope="west_only", dimensions=["region"], id="s3")
    _assert_new_fields(rec)
    item = _one(rec, item_type="scope", id="west_only")
    assert item["origin"] == "confirmed_with_quote"
    assert item["quote"] == CONFIRM_QUOTE
    assert rec["recalc"]["status"] == "not_needed"
    assert rec["recalc"]["removed"] == []
    assert rec["recalc"]["numbers_without"] is None
    assert rec["recalc"]["changed"] is None


def test_04_confirmed_without_quote_still_recalcs(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True, dims=("region",))
    _write_model_scope(root, "blank_quote", {
        "include": {"region": "west"}, "exclude": {},
        "source": {"kind": "user", "date": TODAY.isoformat(), "quote": "   "},
        "status": "confirmed",
    })
    rec = _run(root, tmp_path / "blank", scope="blank_quote", dimensions=["region"], id="s4a")
    item = _one(rec, item_type="scope", id="blank_quote")
    assert item["origin"] == "guessed"
    assert rec["recalc"]["status"] == "done"

    _write_model_scope(root, "no_quote", {
        "include": {"region": "west"}, "exclude": {},
        "source": {"kind": "user", "date": TODAY.isoformat()},
        "status": "confirmed",
    })
    rec2 = _run(root, tmp_path / "none", scope="no_quote", dimensions=["region"], id="s4b")
    assert _one(rec2, item_type="scope", id="no_quote")["origin"] == "guessed"
    assert rec2["recalc"]["status"] == "done"

    _write_model_scope(root, "inferred_confirmed", {
        "include": {"region": "west"}, "exclude": {},
        "source": {"kind": "inferred", "date": TODAY.isoformat(), "quote": CONFIRM_QUOTE},
        "status": "confirmed",
    })
    rec3 = _run(root, tmp_path / "inf", scope="inferred_confirmed", dimensions=["region"], id="s4c")
    assert _one(rec3, item_type="scope", id="inferred_confirmed")["origin"] == "guessed"
    assert rec3["recalc"]["status"] == "done"


def test_05_filter_stated_in_question(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rc, _, err, rec = _cli_run(
        capsys, root, tmp_path / "west",
        "--filter", "region=west", "--question", "west 这周 amount 为什么变了",
        "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    item = _one(rec, item_type="filter", dimension="region")
    assert item["origin"] == "question_stated"
    assert item["matched_in_question"] == "west"
    assert rec["question_given"] is True
    assert rec["recalc"]["status"] == "not_needed"

    rc, _, err, rec_dim = _cli_run(
        capsys, root, tmp_path / "dim",
        "--filter", "region=west", "--question", "region 这周 amount 为什么变了",
        "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    assert _one(rec_dim, dimension="region")["origin"] == "question_stated"

    rc, _, err, rec_lab = _cli_run(
        capsys, root, tmp_path / "lab",
        "--filter", "channel=app", "--question", "Channel 这周 amount 为什么变了",
        "--dimensions", "region,kind",
    )
    assert rc in (0, 1), err
    assert _one(rec_lab, dimension="channel")["origin"] == "question_stated"


def test_06_filter_not_in_question_is_unconfirmed(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rc, _, err, rec = _cli_run(
        capsys, root, tmp_path / "filt",
        "--filter", "region=west", "--question", "amount 这周为什么变了",
        "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    item = _one(rec, dimension="region")
    assert item["origin"] == "unconfirmed"
    assert rec["recalc"]["status"] == "done"
    plain = _run(root, tmp_path / "plain", dimensions=["channel", "kind"], id="plain6")
    _assert_numbers_equal(rec["recalc"]["numbers_without"], _numbers(plain))


def test_07_filter_without_question_is_unconfirmed(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rc, _, err, rec = _cli_run(
        capsys, root, tmp_path / "nq",
        "--filter", "region=west", "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    assert rec["question_given"] is False
    assert _one(rec, dimension="region")["origin"] == "unconfirmed"
    assert rec["recalc"]["status"] == "done"


def test_08_multiple_guessed_items_removed_together(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}})
    rec = _run(
        root, tmp_path / "out", scope="west_only",
        filters={"channel": "app", "kind": "k1"},
        question="amount 这周为什么变了", id="s8",
    )
    assert rec["recalc"]["status"] == "done"
    removed = rec["recalc"]["removed"]
    assert len(removed) == 3
    kinds = {(x["item_type"], x.get("id"), x.get("dimension")) for x in removed}
    assert ("scope", "west_only", None) in kinds
    assert ("filter", None, "channel") in kinds
    assert ("filter", None, "kind") in kinds
    assert _one(rec, item_type="scope")["removed_in_recalc"] is True
    assert _one(rec, dimension="channel")["removed_in_recalc"] is True
    assert _one(rec, dimension="kind")["removed_in_recalc"] is True


def test_09_confirmed_scope_keeps_scope_drops_unconfirmed_filter(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    rec = _run(
        root, tmp_path / "out", scope="west_only",
        filters={"channel": "app"}, question="amount 这周为什么变了", id="s9",
    )
    assert _one(rec, item_type="scope")["origin"] == "confirmed_with_quote"
    assert _one(rec, item_type="scope")["removed_in_recalc"] is False
    assert _one(rec, dimension="channel")["origin"] == "unconfirmed"
    assert _one(rec, dimension="channel")["removed_in_recalc"] is True
    assert rec["recalc"]["removed"] == [{"item_type": "filter", "id": None, "dimension": "channel"}]
    kept = _run(root, tmp_path / "kept", scope="west_only", dimensions=["channel", "region", "kind"], id="kept9")
    _assert_numbers_equal(rec["recalc"]["numbers_without"], _numbers(kept))


def test_10_scope_include_overridden_by_filter(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    rec = _run(
        root, tmp_path / "conf", scope="west_only",
        filters={"region": "east"}, question="amount 这周为什么变了", id="s10a",
    )
    assert rec["filters"]["region"] in ("east", ["east"])
    assert _one(rec, item_type="scope")["removed_in_recalc"] is False
    assert _one(rec, dimension="region")["removed_in_recalc"] is True
    restored = _run(root, tmp_path / "west", scope="west_only", id="west10")
    _assert_numbers_equal(rec["recalc"]["numbers_without"], _numbers(restored))

    _add_scope(root, {"id": "west_guess", "include": {"region": "west"}})
    rec2 = _run(
        root, tmp_path / "guess", scope="west_guess",
        filters={"region": "east"}, question="amount 这周为什么变了", id="s10b",
    )
    assert _one(rec2, item_type="scope", id="west_guess")["removed_in_recalc"] is True
    assert _one(rec2, dimension="region")["removed_in_recalc"] is True
    plain = _run(root, tmp_path / "plain", id="plain10")
    _assert_numbers_equal(rec2["recalc"]["numbers_without"], _numbers(plain))


def test_11_second_pass_failure_keeps_first_pass(tmp_path, monkeypatch):
    root = _write_ws(tmp_path / "ws", new_route=True, dims=("region",))
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}})
    real_run = run

    def wrapped(ws, config, out_dir=None, write=True, **kwargs):
        if kwargs.get("_recalc_pass"):
            raise RuntimeError("second pass boom")
        return real_run(ws, config, out_dir=out_dir, write=write, **kwargs)

    monkeypatch.setattr("aib.run.run", wrapped)
    rec = real_run(root, _cfg(scope="west_only", dimensions=["region"], id="s11"), out_dir=tmp_path / "out")
    assert (tmp_path / "out" / "record.json").exists()
    assert rec["qualify"]["total_base"]
    assert rec["qualify"]["total_cur"]
    assert rec["recalc"]["status"] == "failed"
    assert rec["recalc"]["error"] == "RuntimeError"
    assert rec["recalc"]["numbers_without"] is None
    assert rec["recalc"]["changed"] is None


# ---------- 12–26 followup ----------

def test_12_followup_slot_is_drill_down_not_removed(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent = _run(root, tmp_path / "p", id="p12")
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, cfg = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    item = _one(rec, dimension="channel")
    assert item["item_type"] == "drill_down"
    assert item["origin"] == "drill_down"
    assert item["from_run"] == parent["run_id"]
    assert item["slot"] == slot
    assert item["removed_in_recalc"] is False
    assert rec["recalc"]["status"] == "not_needed"
    assert rec["followup_origin"]["parent_run"] == parent["run_id"]
    assert rec["followup_origin"]["parent_slot"] == slot
    assert "question" not in cfg


def test_13_forged_parent_keys_are_not_followup(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent = _run(root, tmp_path / "p", id="p13")
    slot = _slot_id(parent, "channel", "app")
    cfg = followup.config(tmp_path / "p", slot)
    rec = run(root, cfg, out_dir=tmp_path / "forged")
    assert rec["followup_origin"] is None
    assert all(item["origin"] != "drill_down" for item in rec["sources_used"])
    assert all(item["item_type"] != "drill_down" for item in rec["sources_used"])
    for item in rec["sources_used"]:
        if item["item_type"] == "filter":
            assert item["origin"] == "unconfirmed"
    assert rec["recalc"]["status"] == "done"

    cfg2 = dict(cfg)
    cfg2["drill_down"] = True
    cfg2["from_slot"] = slot
    rec2 = run(root, cfg2, out_dir=tmp_path / "forged2")
    assert rec2["followup_origin"] is None
    assert all(item["item_type"] != "drill_down" for item in rec2["sources_used"])


def test_14_followup_inherits_question_stated_filter(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rc, _, err, parent = _cli_run(
        capsys, root, tmp_path / "p",
        "--filter", "region=west", "--question", "west 这周 amount 为什么变了",
        "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    region = _one(rec, dimension="region")
    assert region["origin"] == "question_stated"
    assert region["inherited_from"] == parent["run_id"]
    assert region["removed_in_recalc"] is False
    assert rec["question_given"] is False
    channel = _one(rec, dimension="channel")
    assert channel["origin"] == "drill_down"


def test_15_followup_inherits_unconfirmed_filter(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rc, _, err, parent = _cli_run(
        capsys, root, tmp_path / "p",
        "--filter", "region=west", "--question", "amount 这周为什么变了",
        "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    region = _one(rec, dimension="region")
    assert region["origin"] == "unconfirmed"
    assert region["removed_in_recalc"] is True
    assert _one(rec, dimension="channel")["removed_in_recalc"] is False
    assert rec["recalc"]["status"] == "done"

    rc, _, err, parent2 = _cli_run(
        capsys, root, tmp_path / "p2",
        "--filter", "region=west", "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    slot2 = _slot_id(parent2, "channel", "app")
    rc, _, err, rec2, _ = _cli_followup(capsys, root, tmp_path / "p2", tmp_path / "c2", slot2)
    assert rc in (0, 1), err
    assert _one(rec2, dimension="region")["origin"] == "unconfirmed"


def test_16_parent_without_sources_used_never_question_stated(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent = _run(
        root, tmp_path / "p",
        filters={"region": "west"}, question="west 这周 amount 为什么变了",
        dimensions=["channel", "kind"], id="p16",
    )
    rec_path = tmp_path / "p" / "record.json"
    stored = json.loads(rec_path.read_text(encoding="utf-8"))
    stored.pop("sources_used", None)
    stored.pop("question_given", None)
    stored.pop("recalc", None)
    stored.pop("followup_origin", None)
    rec_path.write_text(json.dumps(stored, ensure_ascii=False, indent=1), encoding="utf-8")
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    region = _one(rec, dimension="region")
    assert region["origin"] == "unconfirmed"
    assert region["origin"] != "question_stated"
    assert rec["followup_origin"]["parent_has_sources"] is False


def test_17_followup_marks_drill_down_separately(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent = _run(root, tmp_path / "p", id="p17")
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    item = _one(rec, origin="drill_down")
    assert item["from_run"] == parent["run_id"]
    assert item["slot"] == slot
    assert rec["followup_origin"]["parent_run"] == parent["run_id"]
    assert rec["followup_origin"]["parent_slot"] == slot


def test_18_ordinary_run_has_no_drill_down(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rc, _, err, rec = _cli_run(
        capsys, root, tmp_path / "out",
        "--filter", "region=west", "--question", "amount 这周为什么变了",
    )
    assert rc in (0, 1), err
    assert rec["followup_origin"] is None
    assert all(item["item_type"] != "drill_down" for item in rec["sources_used"])
    assert all(item["origin"] != "drill_down" for item in rec["sources_used"])


def test_19_two_layer_followup_inherits_origins(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent_u = _run(
        root, tmp_path / "pu",
        filters={"region": "west"}, question="amount 这周为什么变了",
        dimensions=["channel", "kind"], id="p19u",
    )
    slot1 = _slot_id(parent_u, "channel", "app")
    rc, _, err, mid_u, _ = _cli_followup(capsys, root, tmp_path / "pu", tmp_path / "mu", slot1)
    assert rc in (0, 1), err
    slot2 = _slot_id(mid_u, "kind")
    rc, _, err, leaf_u, _ = _cli_followup(capsys, root, tmp_path / "mu", tmp_path / "lu", slot2)
    assert rc in (0, 1), err
    assert _one(leaf_u, dimension="channel")["origin"] == "drill_down"
    assert _one(leaf_u, dimension="region")["origin"] == "unconfirmed"

    rc, _, err, parent_q = _cli_run(
        capsys, root, tmp_path / "pq",
        "--filter", "region=west", "--question", "west 这周 amount 为什么变了",
        "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    slot_q = _slot_id(parent_q, "channel", "app")
    rc, _, err, mid_q, _ = _cli_followup(capsys, root, tmp_path / "pq", tmp_path / "mq", slot_q)
    assert rc in (0, 1), err
    slot_q2 = _slot_id(mid_q, "kind")
    rc, _, err, leaf_q, _ = _cli_followup(capsys, root, tmp_path / "mq", tmp_path / "lq", slot_q2)
    assert rc in (0, 1), err
    assert _one(leaf_q, dimension="region")["origin"] == "question_stated"
    assert _one(leaf_q, dimension="channel")["origin"] == "drill_down"


def test_20_same_dimension_slot_and_filter(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent_same = _run(
        root, tmp_path / "ps",
        filters={"channel": "app"}, question="amount 这周为什么变了",
        dimensions=["region", "kind"], id="p20s",
    )
    # Parent already filtered to channel=app, so a channel slot may be absent.
    # Build the followup config the same way followup would if the slot restated channel=app.
    rec_path = tmp_path / "ps" / "record.json"
    stored = json.loads(rec_path.read_text(encoding="utf-8"))
    stored["slots"] = [{
        "id": "channel=app", "dimension": "channel", "value": "app",
        "path": [], "filters": dict(stored.get("filters") or {"channel": "app"}),
        "cut": 0, "extra": [],
    }]
    rec_path.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "ps", tmp_path / "cs", "channel=app")
    assert rc in (0, 1), err
    channel = _one(rec, dimension="channel")
    assert channel["origin"] == "unconfirmed"
    assert channel["item_type"] != "drill_down"

    parent_diff = _run(
        root, tmp_path / "pd",
        filters={"channel": "web"}, question="amount 这周为什么变了",
        dimensions=["region", "kind"], id="p20d",
    )
    rec_path = tmp_path / "pd" / "record.json"
    stored = json.loads(rec_path.read_text(encoding="utf-8"))
    stored["slots"] = [{
        "id": "channel=app", "dimension": "channel", "value": "app",
        "path": [], "filters": dict(stored.get("filters") or {"channel": "web"}),
        "cut": 0, "extra": [],
    }]
    rec_path.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "pd", tmp_path / "cd", "channel=app")
    assert rc in (0, 1), err
    current = _one(rec, dimension="channel", origin="drill_down")
    assert current["item_type"] == "drill_down"
    overridden = [x for x in rec["sources_used"] if x.get("overridden_by_drill_down")]
    assert overridden
    assert overridden[0]["dimension"] == "channel"
    assert overridden[0]["values"] in ("web", ["web"])
    assert rec["filters"]["channel"] in ("app", ["app"])


def test_21_drill_down_overrides_scope_include(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    parent = _run(root, tmp_path / "p", scope="west_only", id="p21")
    rec_path = tmp_path / "p" / "record.json"
    stored = json.loads(rec_path.read_text(encoding="utf-8"))
    stored["slots"] = [{
        "id": "region=east", "dimension": "region", "value": "east",
        "path": [], "filters": dict(stored.get("filters") or {"region": "west"}),
        "cut": 0, "extra": [],
    }]
    rec_path.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", "region=east")
    assert rc in (0, 1), err
    region = _one(rec, dimension="region", origin="drill_down")
    assert region["item_type"] == "drill_down"
    scope = _one(rec, item_type="scope", id="west_only")
    assert scope["origin"] == "confirmed_with_quote"

    _add_scope(root, {"id": "west_guess", "include": {"region": "west"}})
    parent_g = _run(root, tmp_path / "pg", scope="west_guess", id="p21g")
    rec_path = tmp_path / "pg" / "record.json"
    stored = json.loads(rec_path.read_text(encoding="utf-8"))
    stored["slots"] = [{
        "id": "region=east", "dimension": "region", "value": "east",
        "path": [], "filters": dict(stored.get("filters") or {"region": "west"}),
        "cut": 0, "extra": [],
    }]
    rec_path.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    rc, _, err, rec_g, _ = _cli_followup(capsys, root, tmp_path / "pg", tmp_path / "cg", "region=east")
    assert rc in (0, 1), err
    assert _one(rec_g, item_type="scope", id="west_guess")["origin"] == "guessed"
    assert _one(rec_g, dimension="region", origin="drill_down")["removed_in_recalc"] is False
    assert rec_g["filters"]["region"] in ("east", ["east"])


def test_22_side_dimension_not_in_sources_used(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent = _run(root, tmp_path / "p", compare="sides", dimensions=["channel", "kind"], id="p22")
    slot = parent["slots"][0]["id"]
    rc, _, err, rec, cfg = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    assert "region" not in (cfg.get("filters") or {})
    assert all(item.get("dimension") != "region" for item in rec["sources_used"])


def test_23_top_stop_followup_has_no_drill_down(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True, small=True)
    parent = run(root, {
        "metric": "amount", "current": list(CUR7), "base": list(BASE7),
        "dimensions": ["channel"], "filters": {"region": "west"},
        "question": "amount 这周为什么变了", "id": "p23",
    }, out_dir=tmp_path / "p")
    assert not parent.get("slots")
    rc, _, err, rec, cfg = _cli_followup(
        capsys, root, tmp_path / "p", tmp_path / "c", slot=None, dimensions="region,kind",
    )
    assert rc in (0, 1), err
    assert cfg["parent_slot"] is None
    assert all(item["item_type"] != "drill_down" for item in rec["sources_used"])
    assert _one(rec, dimension="region")["origin"] == "unconfirmed"


def test_24_followup_scope_uses_current_record(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_guess", "include": {"region": "west"}})
    parent = _run(root, tmp_path / "pg", scope="west_guess", id="p24g")
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "pg", tmp_path / "cg", slot)
    assert rc in (0, 1), err
    assert _one(rec, item_type="scope", id="west_guess")["origin"] == "guessed"
    copied = _one(rec, dimension="region")
    assert copied["from_scope"] == "west_guess"
    assert copied["origin"] == "guessed"
    assert rec["recalc"]["status"] == "done"

    _add_scope(root, {"id": "west_ok", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    parent_ok = _run(root, tmp_path / "po", scope="west_ok", id="p24c")
    slot_ok = _slot_id(parent_ok, "channel", "app")
    rc, _, err, rec_ok, _ = _cli_followup(capsys, root, tmp_path / "po", tmp_path / "co", slot_ok)
    assert rc in (0, 1), err
    assert _one(rec_ok, item_type="scope", id="west_ok")["origin"] == "confirmed_with_quote"
    copied_ok = _one(rec_ok, dimension="region")
    assert copied_ok["from_scope"] == "west_ok"
    assert copied_ok["origin"] == "confirmed_with_quote"
    assert rec_ok["recalc"]["status"] == "not_needed"


def test_25_guessed_scope_confirmed_between_runs(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}})
    parent = _run(root, tmp_path / "p", scope="west_only", id="p25")
    evolve.apply(root, {
        "type": "confirm", "bucket": "scopes", "id": "west_only", "quote": CONFIRM_QUOTE,
    }, today=TODAY)
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    scope = _one(rec, item_type="scope", id="west_only")
    assert scope["origin"] == "confirmed_with_quote"
    assert scope["quote"] == CONFIRM_QUOTE
    assert scope["inherited_from"] is None
    copied = _one(rec, dimension="region")
    assert copied["from_scope"] == "west_only"
    assert copied["origin"] == "confirmed_with_quote"
    assert copied["removed_in_recalc"] is False


def test_26_confirmed_scope_rewritten_as_guessed(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    parent = _run(root, tmp_path / "p", scope="west_only", id="p26")
    _add_scope(root, {"id": "west_only", "include": {"region": "east"}})
    assert _scope(root, "west_only")["status"] == "proposed"
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, cfg = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    assert _one(rec, item_type="scope", id="west_only")["origin"] == "guessed"
    copied = _one(rec, dimension="region")
    assert copied["from_scope"] == "west_only"
    assert copied["origin"] == "unconfirmed"
    assert copied["origin"] != "confirmed_with_quote"
    assert cfg["filters"]["region"] in ("west", ["west"])
    assert rec["recalc"]["status"] == "done"


# ---------- 27–38 boundaries ----------

def test_27_old_workspace_outputs_match_baseline(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=False)
    _write_model_scope(root, "west_only", {
        "include": {"region": "west"}, "exclude": {},
        "source": {"kind": "user", "date": TODAY.isoformat(), "quote": CONFIRM_QUOTE},
        "status": "confirmed",
    })
    cfg = _cfg(scope="west_only", filters={"channel": "app"}, question="amount", id="old27")
    env = _baseline_env(tmp_path)
    base_out = tmp_path / "base"
    new_out = tmp_path / "new"
    _run_baseline(env, root, base_out, cfg)
    run(root, cfg, out_dir=new_out)
    for name in ("report.zh.md", "report.en.md"):
        assert (new_out / name).read_bytes() == (base_out / name).read_bytes(), name
    base_rec = json.loads((base_out / "record.json").read_text(encoding="utf-8"))
    new_rec = json.loads((new_out / "record.json").read_text(encoding="utf-8"))
    for name in ("report.zh.html", "report.en.html"):
        left = _strip_html_created((new_out / name).read_text(encoding="utf-8"), new_rec.get("created_at"))
        right = _strip_html_created((base_out / name).read_text(encoding="utf-8"), base_rec.get("created_at"))
        assert left == right, name
    assert _record_without_created(new_out / "record.json") == _record_without_created(base_out / "record.json")
    for key in NEW_KEYS:
        assert key not in new_rec

    parent_cfg = _cfg(scope="west_only", filters={"channel": "app"}, id="old27p")
    parent_base = tmp_path / "pbase"
    parent_new = tmp_path / "pnew"
    _run_baseline(env, root, parent_base, parent_cfg)
    parent = run(root, parent_cfg, out_dir=parent_new)
    slot = _slot_id(parent, "kind")
    base_cfg = _followup_baseline(env, root, parent_base, tmp_path / "fbase", slot, None)
    rc, payload, err, rec, cfg_now = _cli_followup(capsys, root, parent_new, tmp_path / "fnew", slot)
    assert rc in (0, 1), err
    assert cfg_now == base_cfg
    assert payload["filters"] == base_cfg["filters"]
    for name in ("report.zh.md", "report.en.md"):
        assert (tmp_path / "fnew" / name).read_bytes() == (tmp_path / "fbase" / name).read_bytes(), name
    base_f = json.loads((tmp_path / "fbase" / "record.json").read_text(encoding="utf-8"))
    new_f = json.loads((tmp_path / "fnew" / "record.json").read_text(encoding="utf-8"))
    for name in ("report.zh.html", "report.en.html"):
        left = _strip_html_created((tmp_path / "fnew" / name).read_text(encoding="utf-8"), new_f.get("created_at"))
        right = _strip_html_created((tmp_path / "fbase" / name).read_text(encoding="utf-8"), base_f.get("created_at"))
        assert left == right, name
    assert _record_without_created(tmp_path / "fnew" / "record.json") == _record_without_created(tmp_path / "fbase" / "record.json")
    for key in NEW_KEYS:
        assert key not in rec

    _write_model_scope(root, "draft", {
        "include": {"region": "west"}, "exclude": {},
        "source": {"kind": "inferred", "date": TODAY.isoformat()},
        "status": "proposed",
    })
    with pytest.raises(InferredNotADefinition):
        Workspace(root).scope("draft")


def test_28_new_route_without_scope_or_filter(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    env = _baseline_env(tmp_path)
    cfg = _cfg(id="s28")
    _run_baseline(env, root, tmp_path / "base", cfg)
    rec = run(root, cfg, out_dir=tmp_path / "new")
    _assert_new_fields(rec)
    assert rec["sources_used"] == []
    assert rec["recalc"]["status"] == "not_needed"
    for name in ("report.zh.md", "report.en.md"):
        assert (tmp_path / "new" / name).read_bytes() == (tmp_path / "base" / name).read_bytes(), name


def test_29_filter_equal_to_confirmed_scope_is_not_washed(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    rc, _, err, parent = _cli_run(
        capsys, root, tmp_path / "p",
        "--scope", "west_only", "--filter", "region=west",
        "--question", "amount", "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    assert _one(parent, dimension="region")["origin"] == "unconfirmed"
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    region = _one(rec, dimension="region")
    assert region["from_scope"] is None
    assert region["origin"] == "unconfirmed"
    assert region["origin"] != "confirmed_with_quote"
    assert region["removed_in_recalc"] is True
    assert _one(rec, item_type="scope")["origin"] == "confirmed_with_quote"


def test_30_copied_scope_include_keeps_confirmed_origin(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    parent = _run(root, tmp_path / "p", scope="west_only", dimensions=["channel", "kind"], id="p30")
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, cfg = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    region = _one(rec, dimension="region")
    assert region["from_scope"] == "west_only"
    assert region["origin"] == "confirmed_with_quote"
    assert region["removed_in_recalc"] is False
    assert rec["recalc"]["status"] == "not_needed"
    assert cfg["filters"]["region"] in ("west", ["west"])


def test_31_two_layer_keeps_from_scope_and_unconfirmed(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    rc, _, err, parent = _cli_run(
        capsys, root, tmp_path / "p29",
        "--scope", "west_only", "--filter", "region=west",
        "--question", "amount", "--dimensions", "channel,kind",
    )
    assert rc in (0, 1), err
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, mid, _ = _cli_followup(capsys, root, tmp_path / "p29", tmp_path / "m29", slot)
    assert rc in (0, 1), err
    slot2 = _slot_id(mid, "kind")
    rc, _, err, leaf, _ = _cli_followup(capsys, root, tmp_path / "m29", tmp_path / "l29", slot2)
    assert rc in (0, 1), err
    region = _one(leaf, dimension="region")
    assert region["from_scope"] is None
    assert region["origin"] == "unconfirmed"
    assert region["removed_in_recalc"] is True

    parent30 = _run(root, tmp_path / "p30", scope="west_only", dimensions=["channel", "kind"], id="p31")
    slot = _slot_id(parent30, "channel", "app")
    rc, _, err, mid30, _ = _cli_followup(capsys, root, tmp_path / "p30", tmp_path / "m30", slot)
    assert rc in (0, 1), err
    slot2 = _slot_id(mid30, "kind")
    rc, _, err, leaf30, _ = _cli_followup(capsys, root, tmp_path / "m30", tmp_path / "l30", slot2)
    assert rc in (0, 1), err
    region30 = _one(leaf30, dimension="region")
    assert region30["from_scope"] == "west_only"
    assert region30["origin"] == "confirmed_with_quote"


def test_32_two_layer_scope_content_changes(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    parent = _run(root, tmp_path / "p", scope="west_only", dimensions=["channel", "kind"], id="p32")
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, mid, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "m", slot)
    assert rc in (0, 1), err
    _add_scope(root, {"id": "west_only", "include": {"region": "east"}})
    slot2 = _slot_id(mid, "kind")
    rc, _, err, leaf, cfg = _cli_followup(capsys, root, tmp_path / "m", tmp_path / "l", slot2)
    assert rc in (0, 1), err
    assert cfg["filters"]["region"] in ("west", ["west"])
    region = _one(leaf, dimension="region")
    assert region["from_scope"] == "west_only"
    assert region["origin"] == "unconfirmed"
    assert _one(leaf, item_type="scope")["origin"] == "guessed"
    assert region["removed_in_recalc"] is True
    assert _one(leaf, item_type="scope")["removed_in_recalc"] is True


def test_33_confirmed_scope_include_changed_between_followups(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    parent = _run(root, tmp_path / "p", scope="west_only", dimensions=["channel", "kind"], id="p33")
    _add_scope(root, {
        "id": "west_only", "include": {"region": "east"}, "status": "confirmed",
    }, quote="east only now")
    assert _scope(root, "west_only")["status"] == "confirmed"
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, cfg = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    region = _one(rec, dimension="region")
    assert region["origin"] == "unconfirmed"
    assert region["origin"] != "confirmed_with_quote"
    assert region["item_type"] != "drill_down"
    assert _one(rec, item_type="scope")["origin"] == "confirmed_with_quote"
    assert region["removed_in_recalc"] is True
    restored = _run(root, tmp_path / "east", scope="west_only", dimensions=["channel", "kind"], id="east33")
    # After dropping the stale west include, the confirmed scope's current east include remains.
    assert rec["recalc"]["status"] == "done"
    _assert_numbers_equal(rec["recalc"]["numbers_without"], _numbers(
        run(root, {**cfg, "filters": {k: v for k, v in cfg["filters"].items() if k != "region"},
                   "id": "east33b"}, write=False)
    ))
    assert restored["filters"]["region"] in ("east", ["east"])


def test_34_exclude_only_scope_followup(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "no_east", "exclude": {"region": "east"}})
    parent = _run(root, tmp_path / "p", scope="no_east", id="p34")
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, cfg = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    assert "region" not in (cfg.get("filters") or {})
    assert rec["exclude_filters"]["region"] in ("east", ["east"])
    assert _one(rec, item_type="scope", id="no_east")["origin"] == "guessed"
    assert all(item.get("dimension") != "region" or item.get("from_scope") is None for item in rec["sources_used"])


def test_35_top_stop_does_not_copy_scope_include(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True, small=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    parent = run(root, {
        "metric": "amount", "current": list(CUR7), "base": list(BASE7),
        "dimensions": ["channel"], "scope": "west_only", "id": "p35",
    }, out_dir=tmp_path / "p")
    assert not parent.get("slots")
    rc, _, err, rec, cfg = _cli_followup(
        capsys, root, tmp_path / "p", tmp_path / "c", slot=None, dimensions="kind",
    )
    assert rc in (0, 1), err
    assert "region" not in (cfg.get("filters") or {})
    assert all(item.get("from_scope") is None for item in rec["sources_used"])
    assert _one(rec, item_type="scope")["origin"] == "confirmed_with_quote"


def test_36_empty_result_and_empty_base(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rec = _run(
        root, tmp_path / "empty",
        filters={"channel": "zzz"}, question="amount 这周为什么变了", id="s36",
    )
    assert rec["qualify"]["total_base"] == 0
    assert rec["qualify"]["total_cur"] == 0
    assert rec["recalc"]["status"] == "done"
    assert rec["recalc"]["changed"] is True
    _assert_numbers_equal(rec["recalc"]["numbers_with"], {
        "total_base": 0, "total_cur": 0, "change": 0,
    })
    _assert_numbers_equal(rec["recalc"]["numbers_without"], {
        "total_base": 2400, "total_cur": 4140, "change": 1740,
    })
    plain = _run(root, tmp_path / "plain", id="plain36")
    _assert_numbers_equal(rec["recalc"]["numbers_without"], _numbers(plain))

    rec_b = run(root, {
        "metric": "amount", "current": list(CUR), "base": ["2026-08-01", "2026-08-30"],
        "filters": {"channel": "app"}, "question": "amount", "id": "s36b",
        "dimensions": ["region", "kind"],
    }, out_dir=tmp_path / "baseempty")
    assert rec_b["recalc"]["with_base_empty"] is True
    assert rec_b["recalc"]["changed"] is True
    _assert_numbers_equal(rec_b["recalc"]["numbers_with"], {
        "total_base": 0, "total_cur": 2760, "change": 2760,
    })
    _assert_numbers_equal(rec_b["recalc"]["numbers_without"], {
        "total_base": 0, "total_cur": 4140, "change": 4140,
    })


def test_38_old_followup_record_and_forged_parent_run(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent = _run(root, tmp_path / "p", id="p38")
    rec_path = tmp_path / "p" / "record.json"
    stored = json.loads(rec_path.read_text(encoding="utf-8"))
    stored["config"]["parent_run"] = "older"
    stored["config"]["filters"] = {"region": "west"}
    stored.pop("sources_used", None)
    stored.pop("question_given", None)
    stored.pop("recalc", None)
    stored.pop("followup_origin", None)
    stored["slots"] = [{
        "id": "channel=app", "dimension": "channel", "value": "app",
        "path": [], "filters": {"region": "west"}, "cut": 0, "extra": [],
    }]
    rec_path.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", "channel=app")
    assert rc in (0, 1), err
    region = _one(rec, dimension="region")
    assert region["origin"] == "unconfirmed"
    assert region["item_type"] != "drill_down"
    channel = _one(rec, dimension="channel")
    assert channel["origin"] == "drill_down"

    parent2 = _run(
        root, tmp_path / "p2",
        filters={"region": "west"}, question="west 这周 amount 为什么变了",
        dimensions=["channel", "kind"], id="p38b",
    )
    rec_path = tmp_path / "p2" / "record.json"
    stored = json.loads(rec_path.read_text(encoding="utf-8"))
    stored["config"]["parent_run"] = "forged-parent"
    rec_path.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    slot = _slot_id(parent2, "channel", "app")
    rc, _, err, forged, _ = _cli_followup(capsys, root, tmp_path / "p2", tmp_path / "f", slot)
    assert rc in (0, 1), err

    parent3 = _run(
        root, tmp_path / "p3",
        filters={"region": "west"}, question="west 这周 amount 为什么变了",
        dimensions=["channel", "kind"], id="p38c",
    )
    slot3 = _slot_id(parent3, "channel", "app")
    rc, _, err, honest, _ = _cli_followup(capsys, root, tmp_path / "p3", tmp_path / "h", slot3)
    assert rc in (0, 1), err
    assert _one(forged, dimension="region")["origin"] == _one(honest, dimension="region")["origin"]
    assert _one(forged, dimension="region")["origin"] == "question_stated"


def test_followup_config_return_has_no_new_keys(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent = _run(root, tmp_path / "p", id="pcfg")
    slot = _slot_id(parent, "channel", "app")
    cfg = followup.config(tmp_path / "p", slot)
    for key in ("sources_used", "question_given", "recalc", "followup_origin", "followup_from"):
        assert key not in cfg
    assert cfg["parent_run"] == parent["run_id"]
    assert cfg["parent_slot"] == slot
