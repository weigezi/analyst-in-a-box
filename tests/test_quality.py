"""v0.2 item 1: a data-quality step runs before anything is attributed. Bad data must never read as 'explained'."""

import shutil
from pathlib import Path

import pandas as pd
import pytest

from aib.run import run
from aib.workspace import Workspace

ROOT = Path(__file__).absolute().parent.parent
DEMO = ROOT / "demo" / "store" / "workspace"
WEEK = {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}


def demo_copy(tmp: Path, name: str) -> Path:
    dst = tmp / name
    shutil.copytree(DEMO, dst, ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))
    return dst


def check(s, name):
    return next(c for c in s["quality"]["checks"] if c["check"] == name)




def test_two_missing_days_are_flagged_and_nothing_is_explained(tmp_path):
    from aib import quality
    from aib.workspace import window
    root = demo_copy(tmp_path, "missing")
    o = pd.read_csv(root / "data" / "orders.csv.gz")
    o[~o["order_date"].isin(["2026-10-24", "2026-10-25"])].to_csv(root / "data" / "orders.csv.gz", index=False)
    ws = Workspace(root)
    cur = window("2026-10-19", "2026-10-25")
    base = window("2025-10-20", "2025-10-26")
    q = quality.assess(ws, "revenue", base, cur, {}, jump_lookback_weeks=4, top_rows=3)
    c = next(x for x in q["checks"] if x["check"] == "calendar_complete")
    assert set(c["missing"]["current"]) == {"2026-10-24", "2026-10-25"}


def test_a_week_loaded_twice_is_reported(tmp_path):
    from aib import quality
    from aib.workspace import window
    root = demo_copy(tmp_path, "dup")
    o = pd.read_csv(root / "data" / "orders.csv.gz")
    pd.concat([o, o[o["order_date"] >= "2026-10-19"]]).to_csv(root / "data" / "orders.csv.gz", index=False)
    ws = Workspace(root)
    cur = window("2026-10-19", "2026-10-25")
    base = window("2025-10-20", "2025-10-26")
    q = quality.assess(ws, "revenue", base, cur, {}, jump_lookback_weeks=4, top_rows=3)
    ku = next(x for x in q["checks"] if x["check"] == "key_unique")
    dv = next(x for x in q["checks"] if x["check"] == "daily_volume_steady")
    assert ku["duplicates"][0]["duplicates"] > 0
    assert any((d.get("ratio") or 0) > 1.5 for d in dv["days"])


def test_duplicate_rows_without_a_key_still_show_as_a_volume_jump(tmp_path):
    from aib import quality
    from aib.workspace import window
    root = demo_copy(tmp_path, "dup_nokey")
    import yaml
    p = yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8"))
    p["sources"]["orders"].pop("key", None)
    (root / "project.yaml").write_text(yaml.safe_dump(p, allow_unicode=True), encoding="utf-8")
    o = pd.read_csv(root / "data" / "orders.csv.gz")
    pd.concat([o, o[o["order_date"] >= "2026-10-19"]]).to_csv(root / "data" / "orders.csv.gz", index=False)
    ws = Workspace(root)
    cur = window("2026-10-19", "2026-10-25")
    base = window("2025-10-20", "2025-10-26")
    q = quality.assess(ws, "revenue", base, cur, {}, jump_lookback_weeks=4, top_rows=3)
    dv = next(x for x in q["checks"] if x["check"] == "daily_volume_steady")
    assert any((d.get("ratio") or 0) > 1.5 for d in dv["days"])


def test_one_huge_order_is_named(tmp_path):
    from aib import quality
    from aib.workspace import window
    root = demo_copy(tmp_path, "big")
    o = pd.read_csv(root / "data" / "orders.csv.gz")
    i = o.index[o["order_date"] == "2026-10-20"][0]
    o.loc[i, "revenue"] = 150000.0
    o.to_csv(root / "data" / "orders.csv.gz", index=False)
    ws = Workspace(root)
    cur = window("2026-10-19", "2026-10-25")
    base = window("2025-10-20", "2025-10-26")
    q = quality.assess(ws, "revenue", base, cur, {}, jump_lookback_weeks=4, top_rows=3)
    c = next(x for x in q["checks"] if x["check"] == "no_single_row_dominates")
    assert c["rows"][0]["key"] == o.loc[i, "order_id"]


# ---------- two levels (maintainer, 2026-10-31) ----------





def test_quality_still_reports_counts_and_days_as_plain_numbers(tmp_path):
    """What quality still outputs after the judging thresholds are gone: counts and calendar facts, no label."""
    import datetime as dt
    from aib import quality
    root = demo_copy(tmp_path, "facts")
    w = (dt.date(2026, 10, 19), dt.date(2026, 10, 25))
    o = pd.read_csv(root / "data" / "orders.csv.gz")
    in_week = (o["order_date"] >= "2026-10-19") & (o["order_date"] <= "2026-10-25")
    rows = int(in_week.sum())
    ws = Workspace(root)
    first = ws.metric_measures("revenue")[0]
    assert quality.blank_share(ws, first, ["channel"], w) == (0, rows)
    o.loc[o.index[in_week][:3], "channel"] = None
    o.to_csv(root / "data" / "orders.csv.gz", index=False)
    assert quality.blank_share(Workspace(root), first, ["channel"], w) == (3, rows)
    assert quality.expected_days(ws, w) == [w[0] + dt.timedelta(days=i) for i in range(7)]
    assert quality.expected_months(w) == [dt.date(2026, 10, 1)]
    assert quality.whole_months((dt.date(2026, 10, 1), dt.date(2026, 10, 31)))
    assert not quality.whole_months(w)


def test_old_identity_check_is_renamed_and_a_real_reconciliation_runs(tmp_path):
    from aib import checks
    from aib.workspace import window
    ws = Workspace(demo_copy(tmp_path, "names"))
    cur = window("2026-10-19", "2026-10-25")
    base = window("2025-10-20", "2025-10-26")
    segs = ws.segments("revenue", "channel", base, cur)
    groups = [{"group_value": k, "base": b, "current": v} for k, (b, v) in segs.items()]
    res = checks.segments_add_up_to_total(
        groups=groups,
        expected_total_base=ws.total("revenue", base),
        expected_total_current=ws.total("revenue", cur),
    )
    assert res["closed"] is True


def test_rows_missing_a_dimension_value_break_the_reconciliation(tmp_path):
    from aib import checks
    from aib.workspace import window
    root = demo_copy(tmp_path, "nulls")
    o = pd.read_csv(root / "data" / "orders.csv.gz")
    o.loc[(o["order_date"] >= "2026-10-19") & (o["channel"] == "web"), "channel"] = None
    o.to_csv(root / "data" / "orders.csv.gz", index=False)
    ws = Workspace(root)
    cur = window("2026-10-19", "2026-10-25")
    base = window("2025-10-20", "2025-10-26")
    # Excluding NULL groups breaks reconciliation against total
    segs = ws.segments("revenue", "channel", base, cur)
    non_null = [{"group_value": k, "base": b, "current": v} for k, (b, v) in segs.items() if k != "NULL"]
    res = checks.segments_add_up_to_total(
        groups=non_null,
        expected_total_base=ws.total("revenue", base),
        expected_total_current=ws.total("revenue", cur),
    )
    assert res["closed"] is False and abs(res["gap_current"]) > 0
