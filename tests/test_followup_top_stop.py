"""Part A: allow-listed top-level stops may continue via followup without --slot when --dimensions is set.

Also covers parent_stop on that path, fingerprint inclusion, and refusals outside the allow-list.
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli
from aib.followup import NoSlotError, config as followup_config
from aib.run import fingerprint, run

sys.path.insert(0, str(Path(__file__).absolute().parent))
import synth  # noqa: E402

ROOT = Path(__file__).absolute().parent.parent
DEMO = ROOT / "demo" / "store" / "workspace"
WEEK = ["2026-10-19", "2026-10-25"]
EMPTY_SLOTS_ZH = "没有可往下钻的槽"
EMPTY_SLOTS_EN = "no drill-down slots"


def _cli(capsys, argv):
    try:
        rc = cli.main(list(argv))
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 2
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def _top_pair(s):
    cut = s["cuts"][0]
    reason = cut["decision"]["then"]["reason"]
    order = s["order"]
    print(f"PAIR reason={reason!r} order={order!r}", flush=True)
    return reason, order


def _parent_quiet(tmp_path, seed, run_id):
    df = synth.orders(seed=seed, per_day=40, start="2025-06-01", end="2026-10-25")
    ws = synth.workspace(tmp_path / f"ws_{run_id}", df)
    out = tmp_path / f"out_{run_id}"
    s = run(ws, {"metric": "revenue", "current": WEEK, "base": "yoy", "dimensions": ["channel"], "id": run_id},
            out_dir=out)
    return s, ws, out


def _parent_top_group_too_small(tmp_path, run_id="p8"):
    df = synth.orders(seed=3, per_day=40,
                      effects=[{"where": {"channel": "c"}, "start": WEEK[0], "end": WEEK[1], "orders": 0.3}])
    df["line_no"] = 1
    extra = []
    for k in range(2, 4):
        c = df[df["channel"] == "c"].copy()
        c["line_no"] = k
        extra.append(c)
    df = pd.concat([df, *extra], ignore_index=True)
    df["revenue"] = df["revenue"] / df.groupby("order_id")["line_no"].transform("count")
    ws = synth.workspace(tmp_path / f"ws_{run_id}", df, key=["order_id", "line_no"])
    out = tmp_path / f"out_{run_id}"
    s = run(ws, {"metric": "revenue", "current": WEEK, "base": "yoy", "dimensions": ["channel"],
                 "drill_when_usual": True, "id": run_id}, out_dir=out)
    return s, ws, out


def _parent_second_sides(tmp_path, seed, run_id):
    df = synth.orders(seed=seed, per_day=40, start="2025-06-01", end="2026-10-25")
    ws = synth.workspace(tmp_path / f"ws_{run_id}", df)
    m = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    sides = sorted(df["channel"].unique().tolist())[:2]
    m["comparisons"] = [{"id": "ab", "dimension": "channel", "sides": sides, "segment_by": "region"}]
    (ws / "model.yaml").write_text(yaml.safe_dump(m), encoding="utf-8")
    out = tmp_path / f"out_{run_id}"
    s = run(ws, {"metric": "revenue", "current": WEEK, "base": "yoy", "compare": "ab",
                 "dimensions": ["region"], "id": run_id}, out_dir=out)
    return s, ws, out


def _parent_second_time(tmp_path, seed, run_id):
    df = synth.orders(seed=seed, per_day=40, start="2025-06-01", end="2026-10-25")
    ws = synth.workspace(tmp_path / f"ws_{run_id}", df)
    out = tmp_path / f"out_{run_id}"
    s = run(ws, {"metric": "revenue", "current": WEEK, "base": "yoy", "previous": True,
                 "dimensions": ["channel"], "id": run_id}, out_dir=out)
    return s, ws, out


def _parent_no_table(tmp_path, run_id="p9"):
    df = synth.orders(seed=1, per_day=40, start="2025-06-01", end="2026-10-25")
    ws = synth.workspace(tmp_path / f"ws_{run_id}", df)
    rules = yaml.safe_load((ws / "rules.yaml").read_text(encoding="utf-8"))
    rules["tables"] = [t for t in rules.get("tables") or [] if t.get("id") != "stop.cut"]
    (ws / "rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    out = tmp_path / f"out_{run_id}"
    s = run(ws, {"metric": "revenue", "current": WEEK, "base": "yoy", "dimensions": ["channel"], "id": run_id},
            out_dir=out)
    return s, ws, out


def _assert_top_child(child_dir, parent_run_id, dimensions, reason, order):
    rec = json.loads((Path(child_dir) / "record.json").read_text(encoding="utf-8"))
    cfg = rec["config"]
    assert cfg["parent_run"] == parent_run_id
    assert cfg["dimensions"] == list(dimensions)
    assert cfg["parent_stop"] == {"reason": reason, "order": order}
    assert "parent_slot" not in cfg or cfg.get("parent_slot") is None
    return rec


# ---------- red: allow-listed top stops continue with --dimensions and no --slot ----------

def test_followup_continues_from_whole_number_first_with_dimensions(tmp_path, capsys):
    s, ws, parent = _parent_quiet(tmp_path, seed=1, run_id="p6")
    reason, order = _top_pair(s)
    assert (reason, order) == ("whole_number_within_usual_range", "first")
    assert s["slots"] == [] and not s["blocked"]
    child = tmp_path / "child6"
    rc, out, err = _cli(capsys, ["followup", "--workspace", str(ws), "--from", str(parent),
                                 "--dimensions", "region", "--out", str(child)])
    assert rc in (0, 1), f"expected continue, got rc={rc} err={err!r} out={out!r}"
    _assert_top_child(child, "p6", ["region"], reason, order)


def test_followup_continues_from_spread_or_noise_first_with_dimensions(tmp_path, capsys):
    s, ws, parent = _parent_quiet(tmp_path, seed=14, run_id="p7")
    reason, order = _top_pair(s)
    assert (reason, order) == ("spread_or_noise", "first")
    assert s["slots"] == [] and not s["blocked"]
    child = tmp_path / "child7"
    rc, out, err = _cli(capsys, ["followup", "--workspace", str(ws), "--from", str(parent),
                                 "--dimensions", "region", "--out", str(child)])
    assert rc in (0, 1), f"expected continue, got rc={rc} err={err!r} out={out!r}"
    _assert_top_child(child, "p7", ["region"], reason, order)


def test_followup_continues_from_top_group_too_small_first_with_dimensions(tmp_path, capsys):
    s, ws, parent = _parent_top_group_too_small(tmp_path)
    reason, order = _top_pair(s)
    assert (reason, order) == ("top_group_too_small", "first")
    assert s["slots"] == [] and not s["blocked"]
    child = tmp_path / "child8"
    rc, out, err = _cli(capsys, ["followup", "--workspace", str(ws), "--from", str(parent),
                                 "--dimensions", "region", "--out", str(child)])
    assert rc in (0, 1), f"expected continue, got rc={rc} err={err!r} out={out!r}"
    _assert_top_child(child, "p8", ["region"], reason, order)


def test_followup_continues_from_spread_or_noise_second_sides_with_dimensions(tmp_path, capsys):
    s, ws, parent = _parent_second_sides(tmp_path, seed=1, run_id="p10")
    reason, order = _top_pair(s)
    assert (reason, order) == ("spread_or_noise", "second_sides")
    assert s["slots"] == [] and not s["blocked"]
    child = tmp_path / "child10"
    rc, out, err = _cli(capsys, ["followup", "--workspace", str(ws), "--from", str(parent),
                                 "--dimensions", "customer_type", "--out", str(child)])
    assert rc in (0, 1), f"expected continue, got rc={rc} err={err!r} out={out!r}"
    _assert_top_child(child, "p10", ["customer_type"], reason, order)


def test_parent_stop_changes_child_fingerprint(tmp_path, capsys):
    """config flows into record.json; fingerprint hashes the record including config, so parent_stop matters."""
    s6, ws6, p6 = _parent_quiet(tmp_path, seed=1, run_id="fp6")
    s7, ws7, p7 = _parent_quiet(tmp_path, seed=14, run_id="fp7")
    r6, o6 = _top_pair(s6)
    r7, o7 = _top_pair(s7)
    assert (r6, o6) == ("whole_number_within_usual_range", "first")
    assert (r7, o7) == ("spread_or_noise", "first")
    assert r6 != r7
    c6, c7 = tmp_path / "cfp6", tmp_path / "cfp7"
    rc6, _, err6 = _cli(capsys, ["followup", "--workspace", str(ws6), "--from", str(p6),
                                 "--dimensions", "region", "--out", str(c6)])
    rc7, _, err7 = _cli(capsys, ["followup", "--workspace", str(ws7), "--from", str(p7),
                                 "--dimensions", "region", "--out", str(c7)])
    assert rc6 in (0, 1) and rc7 in (0, 1), (err6, err7)
    rec6 = _assert_top_child(c6, "fp6", ["region"], r6, o6)
    rec7 = _assert_top_child(c7, "fp7", ["region"], r7, o7)
    assert rec6["fingerprint"] != rec7["fingerprint"]
    # Isolate the field: same record body with only parent_stop swapped must change the fingerprint helper.
    alt = copy.deepcopy(rec6)
    alt["config"]["parent_stop"] = dict(rec7["config"]["parent_stop"])
    assert fingerprint(alt) != rec6["fingerprint"]


# ---------- C1 red via CLI: outside allow-list, no --slot, still the empty-slots refusal ----------

def test_outside_allow_list_without_slot_still_refuses_like_empty_slots(tmp_path, capsys):
    """--slot is still effectively required outside the four pairs: same empty-slots message and exit 2.

    On old code this is RED: argparse still requires --slot, so the empty-slots message never appears.
    """
    s, ws, parent = _parent_second_time(tmp_path, seed=1, run_id="c1_wrong")
    reason, order = _top_pair(s)
    assert (reason, order) == ("spread_or_noise", "second_time")
    assert s["slots"] == []
    rc, out, err = _cli(capsys, ["followup", "--workspace", str(ws), "--from", str(parent),
                                 "--dimensions", "region"])
    assert rc == 2
    assert "Traceback" not in err
    assert EMPTY_SLOTS_ZH in err and EMPTY_SLOTS_EN in err


# ---------- green on old commit ----------

@pytest.mark.parametrize("builder,run_id", [
    (lambda p: _parent_quiet(p, 1, "g6"), "g6"),
    (lambda p: _parent_quiet(p, 14, "g7"), "g7"),
    (lambda p: _parent_top_group_too_small(p, "g8"), "g8"),
    (lambda p: _parent_second_sides(p, 1, "g10"), "g10"),
], ids=["#6", "#7", "#8", "#10"])
def test_followup_top_stop_without_dimensions_or_slot_still_refuses(tmp_path, capsys, builder, run_id):
    """Green-on-old: today argparse requires --slot (SystemExit 2). After the change, still refuse with rc 2."""
    s, ws, parent = builder(tmp_path)
    assert s["slots"] == []
    rc, out, err = _cli(capsys, ["followup", "--workspace", str(ws), "--from", str(parent)])
    assert rc == 2


def test_followup_no_table_with_dimensions_still_refuses(tmp_path, capsys):
    s, ws, parent = _parent_no_table(tmp_path)
    reason, order = _top_pair(s)
    assert (reason, order) == ("no_table", "first")
    assert s["slots"] == []
    rc, out, err = _cli(capsys, ["followup", "--workspace", str(ws), "--from", str(parent),
                                 "--slot", "channel=nowhere", "--dimensions", "region"])
    assert rc == 2
    assert "Traceback" not in err
    assert EMPTY_SLOTS_ZH in err and EMPTY_SLOTS_EN in err
    # No child config is produced; parent_stop must not appear via a side path.
    with pytest.raises(NoSlotError):
        followup_config(parent, "channel=nowhere", ["region"])


def test_followup_blocked_parent_with_dimensions_still_refuses(tmp_path, capsys):
    run_dir = tmp_path / "blocked"
    run_dir.mkdir()
    (run_dir / "record.json").write_text(json.dumps({
        "run_id": "blk",
        "blocked": True,
        "slots": [{"id": "channel=marketplace", "dimension": "channel", "value": "marketplace",
                   "path": [], "filters": {}, "extra": []}],
        "config": {"metric": "revenue", "filters": {}},
        "cuts": [{"decision": {"then": {"action": "stop", "reason": "spread_or_noise"}}}],
        "checks": [{"check": "segments_add_up_to_total", "pass": False, "detail": "x", "tier": "wrong"}],
        "order": "first",
    }), encoding="utf-8")
    rc, out, err = _cli(capsys, ["followup", "--workspace", str(tmp_path), "--from", str(run_dir),
                                 "--slot", "channel=marketplace", "--dimensions", "region"])
    assert rc == 2
    assert "Traceback" not in err
    assert "blk" in err and "segments_add_up_to_total" in err
    with pytest.raises(NoSlotError) as excinfo:
        followup_config(run_dir, "channel=marketplace", ["region"])
    assert "parent_stop" not in str(excinfo.value)


def test_followup_with_slot_still_builds_child_without_parent_stop(tmp_path, capsys):
    ws = tmp_path / "ws"
    shutil.copytree(DEMO, ws, ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))
    first = run(ws, {"metric": "revenue", "current": WEEK, "base": "yoy", "filters": {"region": "east"},
                     "id": "first"}, out_dir=tmp_path / "first")
    assert first["slots"] and not first["blocked"]
    slot = first["slots"][-1]["id"]
    parent_dir = tmp_path / "first"
    child = tmp_path / "second"
    rc, out, err = _cli(capsys, ["followup", "--workspace", str(ws), "--from", str(parent_dir),
                                 "--slot", slot, "--dimensions", "channel", "--out", str(child)])
    assert rc in (0, 1)
    rec = json.loads((child / "record.json").read_text(encoding="utf-8"))
    assert rec["config"]["parent_run"] == "first"
    assert rec["config"]["parent_slot"] == slot
    assert "parent_stop" not in rec["config"]
    cfg = followup_config(parent_dir, slot, ["channel"])
    assert "parent_stop" not in cfg


@pytest.mark.parametrize("with_dimensions", [False, True], ids=["no_dimensions", "with_dimensions"])
def test_omitting_slot_when_parent_has_slots_does_not_mention_dimensions(tmp_path, capsys, with_dimensions):
    """Parent has slots and --slot is omitted: refuse naming the slots; never suggest --dimensions."""
    run_dir = tmp_path / "has_slots"
    run_dir.mkdir()
    slots = [
        {"id": "channel=marketplace", "dimension": "channel", "value": "marketplace",
         "path": [], "filters": {}, "extra": []},
        {"id": "channel=direct", "dimension": "channel", "value": "direct",
         "path": [], "filters": {}, "extra": []},
    ]
    (run_dir / "record.json").write_text(json.dumps({
        "run_id": "with-slots",
        "blocked": False,
        "slots": slots,
        "config": {"metric": "revenue", "filters": {}},
        "cuts": [{"decision": {"then": {"action": "drill", "reason": "single_point"}}}],
        "order": "first",
    }), encoding="utf-8")
    argv = ["followup", "--workspace", str(tmp_path), "--from", str(run_dir)]
    if with_dimensions:
        argv.extend(["--dimensions", "region"])
    rc, out, err = _cli(capsys, argv)
    assert rc == 2
    assert "Traceback" not in err
    assert "channel=marketplace" in err and "channel=direct" in err
    assert "请选一个槽" in err and "Pick a slot id" in err
    combined = f"{out}\n{err}"
    assert "--dimensions" not in combined
    assert "dimensions" not in combined.lower()


def test_allowlisted_top_stop_with_slots_omitting_slot_does_not_write_parent_stop(tmp_path, capsys):
    """Slots present + allow-listed (reason, order) + --dimensions but no --slot: refuse; never write parent_stop.

    Guards the `not rec.get("slots")` conjunct on the continue path: without it, this case would continue.
    """
    run_dir = tmp_path / "allow_with_slots"
    run_dir.mkdir()
    (run_dir / "record.json").write_text(json.dumps({
        "run_id": "quiet-but-slotted",
        "blocked": False,
        "slots": [{
            "id": "channel=marketplace", "dimension": "channel", "value": "marketplace",
            "path": [], "filters": {}, "extra": [],
        }],
        "config": {"metric": "revenue", "filters": {}, "current": WEEK, "base": "yoy"},
        "cuts": [{"decision": {"then": {"action": "stop", "reason": "whole_number_within_usual_range"}}}],
        "order": "first",
    }), encoding="utf-8")
    with pytest.raises(NoSlotError) as excinfo:
        followup_config(run_dir, None, ["region"])
    assert "parent_stop" not in str(excinfo.value)
    assert "请选一个槽" in str(excinfo.value) or "Pick a slot id" in str(excinfo.value)

    rc, out, err = _cli(capsys, ["followup", "--workspace", str(tmp_path), "--from", str(run_dir),
                                 "--dimensions", "region"])
    assert rc == 2
    assert "Traceback" not in err
    assert "channel=marketplace" in err
    assert "parent_stop" not in err and "parent_stop" not in out
