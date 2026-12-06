"""Product rules: empty results not all-green, chart matches text, single-value-in-scope.

Uses only public demo data and in-repo synthetic fixtures. Asserts structure and
accounting — no planted business story, no private data.
"""

from __future__ import annotations

import math
import re
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
import synth  # noqa: E402
from aib import narrative, reportpage, search, waterfall
from aib.run import run
from aib.workspace import Workspace

ROOT = Path(__file__).absolute().parent.parent
DEMO = ROOT / "demo" / "store"
BASE, CUR = c4.BASE, c4.CUR


def _pending(s) -> list[dict]:
    return [c for c in s.get("checks") or [] if c.get("status") == "pending"]


def _check(s, name: str) -> dict:
    return next(c for c in s["checks"] if c["check"] == name)


def _change_with_gap(tmp_path: Path, name: str):
    """Clear movement, forced drill, empty world → gap slot and no actions. Fresh workspace each call."""
    df = synth.orders(
        seed=7, per_day=50, start="2025-01-01", end="2026-10-25",
        effects=[{"where": {"channel": "a"}, "start": "2026-10-19", "end": "2026-10-25", "orders": 5.0}],
    )
    root = synth.workspace(
        tmp_path / name,
        df,
        dims=["channel", "region"],
        world={"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []},
    )
    rules = yaml.safe_load((root / "rules.yaml").read_text(encoding="utf-8"))
    rules["tables"] = [t for t in rules["tables"] if t.get("id") != "stop.cut"] + c4.DRILL
    (root / "rules.yaml").write_text(yaml.safe_dump(rules, allow_unicode=True, sort_keys=False), encoding="utf-8")
    s = run(
        root,
        {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy",
         "dimensions": ["channel"], "mode": "fixed", "id": name},
        out_dir=tmp_path / f"out_{name}",
    )
    return s, root, tmp_path / f"out_{name}"


# ---------- 2) empty results cannot be all green ----------


def test_change_with_only_gap_slots_marks_why_pending(tmp_path):
    """A run that needs explaining but only has gap/hypothesis slots must not show why as passed."""
    s, root, out = _change_with_gap(tmp_path, "gap_why")
    assert not s.get("blocked")
    assert not search.overall_quiet(Workspace(root), s, "first", 0)
    leaves = [x for x in s["slots"] if x.get("leaf", True)]
    assert leaves and all(x["status"] in ("hypothesis", "gap", "data_suspect") for x in leaves)
    why = _check(s, "every_slot_explained_or_flagged")
    assert why.get("status") == "pending" and why["pass"] is False
    assert any(c["check"] == "every_slot_explained_or_flagged" for c in _pending(s))
    md_en = (out / "report.en.md").read_text(encoding="utf-8")
    md_zh = (out / "report.zh.md").read_text(encoding="utf-8")
    nc_en = md_en.split("## What this report did not check")[-1].split("##")[0]
    nc_zh = md_zh.split("## 这份报告没有检查什么")[-1].split("##")[0]
    assert "none failed" not in nc_en.lower()
    assert "全部通过" not in nc_zh
    assert "to confirm" in nc_en.lower() or "pending" in nc_en.lower()
    assert "待确认" in nc_zh
    page = (out / "report.zh.html").read_text(encoding="utf-8")
    assert "待确认" in page
    row = re.search(
        r'<li><span class="pill [^"]+">[^<]*</span>\s*[^<]*<span class="sub">\([^)]*;\s*<code>every_slot_explained_or_flagged</code>\)</span></li>',
        page,
    )
    assert row, "why check must appear on the page"
    assert "pill ok" not in row.group(0) and "✓" not in row.group(0)


def test_change_with_empty_actions_marks_owners_pending(tmp_path):
    """When there is a change to explain and no actions/owners, mark pending — not pass."""
    s, root, out = _change_with_gap(tmp_path, "gap_own")
    assert not s.get("blocked")
    assert s.get("actions") == []
    assert not search.overall_quiet(Workspace(root), s, "first", 0)
    owners = _check(s, "actions_and_owners_recorded")
    assert owners.get("status") == "pending" and owners["pass"] is False
    assert owners["tier"] == "evidence"
    md = (out / "report.en.md").read_text(encoding="utf-8")
    nc = md.split("## What this report did not check")[-1].split("##")[0]
    assert "none failed" not in nc.lower()
    page = (out / "report.zh.html").read_text(encoding="utf-8")
    assert "待确认" in page
    assert "actions_and_owners_recorded" in page
    # Owners check is listed with evidence / why-section names.
    row = re.search(
        r'<li><span class="pill [^"]+">[^<]*</span>\s*[^<]*<span class="sub">\([^)]*;\s*<code>actions_and_owners_recorded</code>\)</span></li>',
        page,
    )
    assert row and "pill ok" not in row.group(0)


def test_quiet_week_does_not_get_pending(tmp_path):
    """A calm week with nothing to explain must not grow pending items."""
    df = synth.orders(seed=1, per_day=40, start="2025-06-01", end="2026-10-25")
    root = synth.workspace(tmp_path / "quiet", df)
    s = run(root, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy",
                   "dimensions": ["channel"], "id": "q"}, out_dir=tmp_path / "outq")
    assert not s["slots"]
    assert s["cuts"][0]["decision"]["then"]["reason"] == "whole_number_within_usual_range"
    assert _pending(s) == []
    why = _check(s, "every_slot_explained_or_flagged")
    assert why.get("status") != "pending"
    owners = _check(s, "actions_and_owners_recorded")
    assert owners.get("status") != "pending"


def test_blocked_run_does_not_add_pending(tmp_path, monkeypatch):
    """When the report is already blocked, do not add pending confirmation items."""
    df = c4.pair([
        {"region": "a", "amount_base": 10, "amount_cur": 50},
        {"region": "b", "amount_base": 10, "amount_cur": 10},
    ])
    root = c4.write_ws(tmp_path / "blk", df, explored=False, tables=c4.DRILL)
    import aib.run as run_mod

    monkeypatch.setattr(run_mod, "_reconcile", lambda ws, s: (False, "forced"))
    s = c4.run_at(root)
    assert s.get("blocked") is True
    assert _pending(s) == []


# ---------- 3) chart matches text ----------


def _flag_df():
    """Numeric 0/1 dimension: one flag value carries nearly all of the change."""
    return c4.pair([
        {"region": "north", "flag": 0, "amount_base": 50, "amount_cur": 50},
        {"region": "north", "flag": 1, "amount_base": 10, "amount_cur": 100},
        {"region": "south", "flag": 0, "amount_base": 40, "amount_cur": 40},
        {"region": "south", "flag": 1, "amount_base": 5, "amount_cur": 5},
    ])


def test_numeric_dim_member_is_not_swallowed_by_residual(tmp_path):
    """Stringified keys must still match a numeric column so the exclusive step is not exactly 0."""
    root = c4.write_ws(tmp_path / "num", _flag_df(), dims=["region", "flag"], explored=False)
    s = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "dimensions": ["flag", "region"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    main = (s.get("charts") or {}).get("waterfall") or {}
    steps = [st for st in main.get("steps") or [] if not st.get("residual")]
    flag_steps = [st for st in steps if st.get("dimension") == "flag"]
    assert flag_steps, "flag member should appear when it carries the move"
    # Lone key member: exclusive value must equal standalone, not 0 with residual eating the net.
    for st in flag_steps:
        assert abs(float(st.get("standalone") or 0.0)) > 1e-9, st
        assert abs(float(st.get("value") or 0.0)) > 1e-9, st
        assert float(st["value"]) == pytest.approx(float(st["standalone"]))
    residual = next(st for st in main["steps"] if st.get("residual"))
    net = float(main.get("net_change") or 0.0)
    assert abs(float(residual["value"])) < 0.5 * abs(net)


def test_string_then_int_and_int_then_string_filters_agree(tmp_path):
    """Cache keys must not collapse 0 and '0'; order of typed filters must not change the total."""
    root_a = c4.write_ws(tmp_path / "ord_a", _flag_df(), dims=["flag"], explored=False)
    root_b = c4.write_ws(tmp_path / "ord_b", _flag_df(), dims=["flag"], explored=False)
    ws_a, ws_b = Workspace(root_a), Workspace(root_b)
    w = (pd.Timestamp(CUR[0]).date(), pd.Timestamp(CUR[1]).date())
    t_str_a = ws_a.total("amount", w, {"flag": "1"})
    t_int_a = ws_a.total("amount", w, {"flag": 1})
    t_int_b = ws_b.total("amount", w, {"flag": 1})
    t_str_b = ws_b.total("amount", w, {"flag": "1"})
    assert t_str_a == pytest.approx(t_int_a)
    assert t_int_b == pytest.approx(t_str_b)
    assert t_str_a == pytest.approx(t_int_b)
    assert t_str_a > 0


def test_chart_matches_text_fails_when_absorbed_without_wording(tmp_path):
    """Overlap that zeros exclusive value without absorption language fails the new check."""
    members = [
        {"dimension": "region", "key": "alpha", "standalone": 90.0},
        {"dimension": "channel", "key": "x", "standalone": 90.0},
    ]
    steps = waterfall.allocate_exclusive_steps(
        members,
        exclusive_values={"region:alpha": 90.0, "channel:x": 0.0},
        net_change=90.0,
    )
    s = {
        "blocked": False,
        "checks": [],
        "narrative": {
            "main": {"dimension": "channel", "key": "x", "value": 90.0},
            "offsets": [],
            "decomposition_sentence": {"en": "channel=x 90", "zh": "channel=x 90"},
        },
        "charts": {"waterfall": {"steps": steps, "parts_closed": True, "net_change": 90.0}},
        "slots": [],
        "actions": [],
        "cuts": [],
        "qualify": {},
        "config": {},
        "verdict_unusual": {},
    }
    from aib import run as run_mod
    detail = run_mod._chart_matches_text_detail(s)
    assert detail, "must fail when exclusive is absorbed but text omits that wording"
    assert "absorbed" in detail.lower() or "吸收" in detail


def test_chart_matches_text_does_not_false_block_demo_or_synth(tmp_path):
    """Public demo and a fixed synth shape must not be blocked by chart_matches_text alone."""
    ws = tmp_path / "demo"
    shutil.copytree(DEMO / "workspace", ws,
                    ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))
    s_demo = run(ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy",
                      "id": "demo"}, out_dir=tmp_path / "outd")
    chart = _check(s_demo, "chart_matches_text")
    assert chart["pass"] is True, chart.get("detail")
    assert chart["tier"] == "wrong"

    df = c4.pair([
        {"region": "alpha", "channel": "x", "amount_base": 10, "amount_cur": 100},
        {"region": "alpha", "channel": "y", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "x", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "y", "amount_base": 10, "amount_cur": 10},
    ])
    root = c4.write_ws(tmp_path / "syn", df, explored=False)
    s_syn = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "dimensions": ["region", "channel"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    chart2 = _check(s_syn, "chart_matches_text")
    assert chart2["pass"] is True, chart2.get("detail")


def test_report_numbers_come_from_main_chart_standalone(tmp_path):
    """Named members in the body use the main chart step's standalone, not a separate calc."""
    root = c4.write_ws(tmp_path / "txt", _flag_df(), dims=["region", "flag"], explored=False)
    s = run(root, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "dimensions": ["flag", "region"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    main = (s.get("charts") or {}).get("waterfall") or {}
    narr = s.get("narrative") or {}
    assert narr.get("main") and main.get("steps")
    dim, key = narr["main"]["dimension"], narr["main"]["key"]
    step = next(st for st in main["steps"]
                if not st.get("residual") and st.get("dimension") == dim
                and str(st.get("label_key")) == str(key))
    assert narr["main"]["value"] == pytest.approx(float(step.get("standalone") or step["value"]))
    # Body must mention absorption when exclusive is far below standalone.
    if abs(float(step.get("value") or 0.0)) < 0.5 * abs(float(step.get("standalone") or 0.0)):
        from aib.report import render
        text = render(Workspace(root), s, "en") + render(Workspace(root), s, "zh")
        assert "absorbed" in text.lower() or "吸收" in text


# ---------- 4) single value in analysis scope ----------


def _single_in_scope_df():
    """`device` has two values in the full table, but only one inside the current+base windows."""
    rows = []
    for cell in (
        {"region": "north", "device": "phone", "amount_base": 10, "amount_cur": 80},
        {"region": "south", "device": "phone", "amount_base": 10, "amount_cur": 10},
    ):
        dims = {k: v for k, v in cell.items() if k not in ("amount_base", "amount_cur")}
        rows.append({**dims, "order_date": "2026-09-03", "amount": cell["amount_base"]})
        rows.append({**dims, "order_date": "2026-10-03", "amount": cell["amount_cur"]})
    rows.append({"region": "north", "device": "desktop", "order_date": "2025-01-15", "amount": 1})
    rows.append({"region": "south", "device": "desktop", "order_date": "2025-01-15", "amount": 1})
    return pd.DataFrame(rows)


def test_single_value_in_scope_skipped_everywhere(tmp_path):
    """Full-table nunique=2 but in-scope nunique=1: not a candidate, not an alternative, recorded."""
    families = {
        "geography": {"columns": ["region"], "use": "drill"},
        "other": {"columns": ["device"], "use": "filter_only"},
    }
    root = c4.write_ws(tmp_path / "sv", _single_in_scope_df(),
                       dims=["region", "device"], families=families, explored=True)
    rec = c4.run_at(root)
    skipped = (rec.get("outside_network") or {}).get("skipped") or []
    assert any(sk.get("dimension") == "device" and sk.get("reason") == "single_value_in_scope"
               for sk in skipped), skipped
    alt = rec.get("alternative") or {}
    assert alt.get("dimension") != "device"
    cols = [c.get("dimension") for c in (rec.get("outside_network") or {}).get("columns") or []]
    assert "device" not in cols

    # Source 2: scored candidates (no stated dimension order) — single-value-in-scope is dropped.
    root2 = c4.write_ws(tmp_path / "sv2", _single_in_scope_df(),
                        dims=["region", "device"], explored=False)
    rec2 = run(root2, {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "mode": "drill",
    }, write=False)
    notes = rec2.get("notes") or []
    assert any(n.get("skipped_dimension") == "device" and n.get("reason") == "single_value_in_scope"
               for n in notes if isinstance(n, dict)), notes
    assert all(c.get("dimension") != "device" for c in rec2.get("cuts") or [])
    for cut in rec2.get("cuts") or []:
        for cand in cut.get("candidates") or []:
            assert cand.get("dimension") != "device"

    root3 = c4.write_ws(tmp_path / "sv3", _single_in_scope_df(),
                        dims=["region", "device"], families=families, explored=True)
    rec3 = c4.run_at(root3, dimensions=["region", "device"], mode="drill")
    for cut in rec3.get("cuts") or []:
        for cand in cut.get("candidates") or []:
            assert cand.get("dimension") != "device"
    dims = narrative._dims_for_waterfall(Workspace(root3), rec3)
    assert "device" not in dims
