"""Rework 1: previous_window must not silently accept wrong configs.

New tests only. Fictional daily data. No expected.yaml.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

from aib import cli
from aib import report
from aib import run as run_mod
from aib.run import run
from aib.workspace import Workspace

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

CUR = ["2026-10-19", "2026-10-25"]
PreviousWindowError = getattr(run_mod, "PreviousWindowError", None)


def _daily_rows(*, drop_days=(), extra_end="2026-11-05"):
    rows = []
    drop = {dt.date.fromisoformat(x) if isinstance(x, str) else x for x in drop_days}
    for d in pd.date_range("2025-09-01", extra_end, freq="D"):
        day = d.date()
        if day in drop:
            continue
        if dt.date(2026, 9, 1) <= day <= dt.date(2026, 9, 7):
            continue  # keep the empty hole from the sibling test file
        for ch, rev in (("east", 10.0), ("west", 20.0)):
            rows.append({
                "order_id": f"{day}-{ch}",
                "order_date": day.isoformat(),
                "channel": ch,
                "revenue": rev,
                "region": "x",
            })
    return pd.DataFrame(rows)


def _ws(tmp_path, **kw) -> Workspace:
    return Workspace(synth.workspace(tmp_path / "ws", _daily_rows(**kw), dims=["channel"]))


def _cli(capsys, ws, cfg: dict):
    path = Path(ws.root) / "_cfg.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    rc = cli.main(["run", "--workspace", str(ws.root), "--config", str(path)])
    return rc, capsys.readouterr().err


# ---------- item 1: later-than-current must raise ----------

def test_previous_window_later_than_current_raises_typed(tmp_path):
    """A previous window entirely after current must raise PreviousWindowError (not run)."""
    assert PreviousWindowError is not None, "PreviousWindowError missing"
    ws = _ws(tmp_path)
    with pytest.raises(PreviousWindowError) as ei:
        run(ws, {
            "metric": "revenue",
            "current": CUR,
            "base": "yoy",
            "previous": True,
            "previous_window": ["2026-10-26", "2026-11-01"],  # after current
            "dimensions": ["channel"],
        }, write=False)
    msg = str(ei.value)
    assert ei.type is PreviousWindowError
    assert " / " in msg
    assert "晚于" in msg or "之后" in msg or "不早于" in msg or "必须早于" in msg
    assert "later" in msg.lower() or "after" in msg.lower() or "before" in msg.lower()


def test_previous_window_later_than_current_cli_exit2(tmp_path, capsys):
    ws = _ws(tmp_path)
    rc, err = _cli(capsys, ws, {
        "metric": "revenue",
        "current": CUR,
        "base": "yoy",
        "previous": True,
        "previous_window": ["2026-10-26", "2026-11-01"],
        "dimensions": ["channel"],
    })
    assert rc == 2
    assert "Something went wrong" not in err and "Traceback" not in err
    assert " / " in err


# ---------- item 2: missing days in previous_window must raise ----------

def test_previous_window_missing_days_raises_typed(tmp_path):
    """Hole of two calendar days inside previous_window must raise with count and dates."""
    assert PreviousWindowError is not None
    # Drop Oct 6 and Oct 7 inside SPECIFIED-like window Oct 5-11.
    ws = _ws(tmp_path, drop_days=["2026-10-06", "2026-10-07"])
    with pytest.raises(PreviousWindowError) as ei:
        run(ws, {
            "metric": "revenue",
            "current": CUR,
            "base": "yoy",
            "previous": True,
            "previous_window": ["2026-10-05", "2026-10-11"],
            "dimensions": ["channel"],
        }, write=False)
    msg = str(ei.value)
    assert ei.type is PreviousWindowError
    assert " / " in msg
    assert "2" in msg  # two missing days
    assert "2026-10-06" in msg and "2026-10-07" in msg
    assert "缺" in msg or "少" in msg or "缺失" in msg
    assert "missing" in msg.lower()
    # Never name amounts.
    assert "revenue" not in msg.lower() or "metric" in msg.lower()


def test_previous_window_missing_days_cli_exit2(tmp_path, capsys):
    ws = _ws(tmp_path, drop_days=["2026-10-06", "2026-10-07"])
    rc, err = _cli(capsys, ws, {
        "metric": "revenue",
        "current": CUR,
        "base": "yoy",
        "previous": True,
        "previous_window": ["2026-10-05", "2026-10-11"],
        "dimensions": ["channel"],
    })
    assert rc == 2
    assert "Something went wrong" not in err and "Traceback" not in err
    assert "2026-10-06" in err and "2026-10-07" in err


# ---------- item 3: previous_window without previous / with compare ----------

def test_previous_window_without_previous_raises_typed(tmp_path):
    assert PreviousWindowError is not None
    ws = _ws(tmp_path)
    with pytest.raises(PreviousWindowError) as ei:
        run(ws, {
            "metric": "revenue",
            "current": CUR,
            "base": "yoy",
            # previous omitted
            "previous_window": ["2026-10-05", "2026-10-11"],
            "dimensions": ["channel"],
        }, write=False)
    msg = str(ei.value)
    assert ei.type is PreviousWindowError
    assert " / " in msg
    assert "previous" in msg.lower()
    assert "忽略" in msg or "无效" in msg or "需要" in msg or "必须" in msg


def test_previous_window_with_compare_raises_typed(tmp_path):
    assert PreviousWindowError is not None
    ws = _ws(tmp_path)
    # comparisons entry needed for second_sides; raise must happen before that is used
    model = Path(ws.root) / "model.yaml"
    text = model.read_text(encoding="utf-8")
    if "comparisons: []" in text:
        model.write_text(text.replace(
            "comparisons: []",
            "comparisons:\n- id: sides_ab\n  dimension: channel\n  sides: [east, west]\n  segment_by: region\n",
        ), encoding="utf-8")
        ws = Workspace(ws.root)
    with pytest.raises(PreviousWindowError) as ei:
        run(ws, {
            "metric": "revenue",
            "current": CUR,
            "base": "yoy",
            "compare": "sides_ab",
            "previous_window": ["2026-10-05", "2026-10-11"],
            "dimensions": ["channel"],
        }, write=False)
    msg = str(ei.value)
    assert ei.type is PreviousWindowError
    assert " / " in msg
    assert "compare" in msg.lower()


def test_previous_window_without_previous_cli_exit2(tmp_path, capsys):
    ws = _ws(tmp_path)
    rc, err = _cli(capsys, ws, {
        "metric": "revenue",
        "current": CUR,
        "base": "yoy",
        "previous_window": ["2026-10-05", "2026-10-11"],
        "dimensions": ["channel"],
    })
    assert rc == 2
    assert "Something went wrong" not in err and "Traceback" not in err


# ---------- item 4: md report names previous period date range ----------



# ---------- item 5: HTML reproduce command includes --previous-window ----------

# ---------- (a) CLI --previous-window flag end-to-end ----------

def test_cli_previous_window_flag_uses_specified_window(tmp_path, capsys):
    """Drive aib run with --previous-window START END (not only --config)."""
    ws = _ws(tmp_path)
    rc = cli.main([
        "run", "--workspace", str(ws.root),
        "--metric", "revenue",
        "--current", *CUR,
        "--base", "yoy",
        "--previous-window", "2026-10-05", "2026-10-11",
        "--dimensions", "channel",
        "--out", str(tmp_path / "out"),
    ])
    err = capsys.readouterr().err
    assert rc in (0, 1), f"unexpected rc={rc} err={err}"  # 0 ok, 1 if blocked
    assert "Something went wrong" not in err and "Traceback" not in err
    rec = json.loads((tmp_path / "out" / "record.json").read_text(encoding="utf-8"))
    assert rec["config"].get("previous") is True
    assert [str(x) for x in rec["config"]["previous_window"]] == ["2026-10-05", "2026-10-11"]
    pw = rec["cuts"][0]["result"]["previous_window"]
    assert [str(x) for x in pw] == ["2026-10-05", "2026-10-11"]


# ---------- display rewrite: the previous period's dates reach the report ----------

def test_md_report_names_previous_period_dates(tmp_path):
    # Rewritten onto draw: the AI writes the dates into its blocks (a table row and a daily chart);
    # layout must print them in Markdown, in the page, and on the chart, in both languages.
    import reporttext_support as rs

    days = ["2026-10-05", "2026-10-06", "2026-10-07"]
    chart = {"类型": "日趋势", "标题": "Daily", "单位": "元", "说明": "previous window 2026-10-05 to 2026-10-11",
             "行": [{"日期": d, "序列": s, "数值": v} for d, vals in zip(days, ((10, 11), (12, 13), (14, 15)))
                  for s, v in zip(("当期", "基期"), vals)]}
    zh = rs.blocks("某店", [rs.section("上期", "上期是 2026-10-05 至 2026-10-11。",
                                        [rs.table(["期", "起", "止"], [["上期", "2026-10-05", "2026-10-11"]])], [chart])])
    en = rs.blocks("Shop", [rs.section("Previous period", "The previous period is 2026-10-05 to 2026-10-11.",
                                        [rs.table(["period", "from", "to"], [["previous", "2026-10-05", "2026-10-11"]])], [chart])])
    out = rs.draw(tmp_path, zh=zh, en=en)
    for lang in ("zh", "en"):
        for text in (out["md"][lang], out["html"][lang]):
            assert "2026-10-05" in text and "2026-10-11" in text
        row = "| 上期 | 2026-10-05 | 2026-10-11 |" if lang == "zh" else "| previous | 2026-10-05 | 2026-10-11 |"
        assert row in out["md"][lang].splitlines()
    svgs = [f for f in out["result"]["files"] if f.endswith(".svg") and "/zh/" in f]
    svg = Path(svgs[0]).read_text(encoding="utf-8")  # the axis shows month-day
    assert svgs and ">10-05<" in svg and ">10-07<" in svg
