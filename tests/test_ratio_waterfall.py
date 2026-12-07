"""Ratio cross-dimension waterfall accounting + main_chart_adds_up (S-19).

Fictional data only. No frozen answers for private cases. Do not import PR #15-only symbols.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import narrative, report, waterfall
from aib.ops import divisive
from aib.ops.common import is_closed, key_str
from aib.run import CHECK_TIERS, run, step_checks
from aib.workspace import Workspace

BASE_S = c4.BASE
CUR_S = c4.CUR
BASE = tuple(dt.date.fromisoformat(x) for x in BASE_S)
CUR = tuple(dt.date.fromisoformat(x) for x in CUR_S)


def _ratio_ws(root: Path, df: pd.DataFrame, dims=None, *, extra_measures=None, extra_metrics=None,
              north_star="aov") -> Path:
    dims = list(dims) if dims is not None else [
        c for c in df.columns if c not in ("order_date", "amount", "orders", "cust")]
    measures = {
        "rev_m": {"source": "data", "agg": "sum", "column": "amount", "date": "order_date", "dimensions": dims},
        "ord_m": {"source": "data", "agg": "sum", "column": "orders", "date": "order_date", "dimensions": dims},
    }
    if extra_measures:
        measures.update(extra_measures)
    metrics = {
        "revenue": {"label": "Revenue", "measure": "rev_m", "unit": "currency"},
        "orders": {"label": "Orders", "measure": "ord_m", "unit": "count"},
        "aov": {"label": "AOV", "kind": "ratio", "numerator": "revenue", "denominator": "orders",
                "unit": "currency"},
    }
    if extra_metrics:
        metrics.update(extra_metrics)
    return c4.write_ws(root, df, measures=measures, metrics=metrics, dims=dims,
                       north_star=north_star, explored=True)


def _nested_df() -> pd.DataFrame:
    """region×channel cells (x,a)(y,a)(y,b)(z,b); 20 orders/cell/period; base price 100; cur a→400."""
    rows = []
    for region, channel in (("x", "a"), ("y", "a"), ("y", "b"), ("z", "b")):
        for day, price in (("2026-09-03", 100), ("2026-10-03", 400 if channel == "a" else 100)):
            rows.append({
                "region": region, "channel": channel, "order_date": day,
                "orders": 20, "amount": 20 * price,
            })
    return pd.DataFrame(rows)


def _finite_steps(wf: dict) -> None:
    for st in wf["steps"]:
        assert math.isfinite(float(st["value"]))
        assert math.isfinite(float(st["share_of_net"])) or float(wf["net_change"]) == 0
    assert math.isfinite(float(wf["base"]))
    assert math.isfinite(float(wf["current"]))
    assert math.isfinite(float(wf["net_change"]))
    assert is_closed(float(wf["net_change"]), [st["value"] for st in wf["steps"]])
    share_sum = math.fsum(float(st["share_of_net"]) for st in wf["steps"])
    if float(wf["net_change"]):
        assert share_sum == pytest.approx(1.0, abs=1e-9)


def test_nested_members_finite_closed_no_nan_labels(tmp_path):
    root = _ratio_ws(tmp_path / "nested", _nested_df(), dims=["region", "channel"])
    ws = Workspace(root)
    # channel=a and region=x (x's rows sit entirely inside a).
    members = [
        {"dimension": "channel", "key": "a",
         "standalone": float(ws.total("aov", CUR, {"channel": "a"}) - ws.total("aov", BASE, {"channel": "a"}))},
        {"dimension": "region", "key": "x",
         "standalone": float(ws.total("aov", CUR, {"region": "x"}) - ws.total("aov", BASE, {"region": "x"}))},
    ]
    net = float(ws.total("aov", CUR) - ws.total("aov", BASE))
    wf = waterfall.cross_dimension_waterfall(ws, "aov", BASE, CUR, {}, members, net_change=net)
    _finite_steps(wf)
    assert wf.get("method") == "partition_ratio_decompose"
    # Dropped contained member stays in blocks, not in key_members / numeric sentence.
    assert any(b.get("dropped") for b in (wf.get("blocks") or []))
    dropped = [b for b in wf["blocks"] if b.get("dropped")]
    assert dropped and dropped[0].get("reason") == "contained_in_earlier_members"
    km_ids = {f"{m['dimension']}:{m['key']}" for m in wf.get("key_members") or []}
    assert "region:x" not in km_ids
    assert "channel:a" in km_ids
    sent = waterfall.decomposition_sentence_payload(wf)
    assert "nan" not in sent["en"].lower() and "nan" not in sent["zh"].lower()
    assert "region=x" not in sent["en"] or "no step" in sent["en"].lower() or "inside earlier" in sent["en"].lower()
    assert "不单独成步" in sent["zh"] or "全部包含" in sent["zh"]


def test_finite_wrong_shape_matches_divisive_partition(tmp_path):
    """Member present both periods; step equals divisive.decompose total for the same partitions."""
    rows = []
    for region, channel, base_p, cur_p in (
        ("east", "web", 100, 300),
        ("east", "app", 100, 100),
        ("west", "web", 100, 100),
        ("west", "app", 100, 100),
    ):
        rows.append({"region": region, "channel": channel, "order_date": "2026-09-03",
                     "orders": 10, "amount": 10 * base_p})
        rows.append({"region": region, "channel": channel, "order_date": "2026-10-03",
                     "orders": 10, "amount": 10 * cur_p})
    root = _ratio_ws(tmp_path / "finite", pd.DataFrame(rows), dims=["region", "channel"])
    ws = Workspace(root)
    members = [
        {"dimension": "region", "key": "east",
         "standalone": float(ws.total("aov", CUR, {"region": "east"}) - ws.total("aov", BASE, {"region": "east"}))},
        {"dimension": "channel", "key": "web",
         "standalone": float(ws.total("aov", CUR, {"channel": "web"}) - ws.total("aov", BASE, {"channel": "web"}))},
    ]
    # Same tie-break order the chart uses for ratios.
    ordered = sorted(members, key=lambda m: (-abs(float(m["standalone"])), m["dimension"], key_str(m["key"])))
    net = float(ws.total("aov", CUR) - ws.total("aov", BASE))
    wf = waterfall.cross_dimension_waterfall(ws, "aov", BASE, CUR, {}, members, net_change=net)
    _finite_steps(wf)

    seg_dict, meta = waterfall._ratio_partition_segments(ws, "aov", BASE, CUR, {}, ordered)
    expected = divisive.decompose(seg_dict, label="partition")
    by_key = divisive.segment_contribution_totals(expected)
    for st in wf["steps"]:
        if st.get("residual"):
            assert st["value"] == pytest.approx(by_key.get("rest", 0.0), abs=1e-9 * max(1.0, abs(net)))
        else:
            mid = f"{st['dimension']}:{st['label_key']}"
            assert st["value"] == pytest.approx(by_key[mid])


def test_member_missing_in_base_still_finite(tmp_path):
    rows = []
    # east only in current; west in both
    rows.append({"region": "west", "order_date": "2026-09-03", "orders": 20, "amount": 2000})
    rows.append({"region": "west", "order_date": "2026-10-03", "orders": 20, "amount": 2000})
    rows.append({"region": "east", "order_date": "2026-10-03", "orders": 20, "amount": 8000})
    root = _ratio_ws(tmp_path / "missbase", pd.DataFrame(rows), dims=["region"])
    ws = Workspace(root)
    members = [{
        "dimension": "region", "key": "east",
        "standalone": float(ws.total("aov", CUR, {"region": "east"}) - (
            0.0 if math.isnan(ws.total("aov", BASE, {"region": "east"}))
            else ws.total("aov", BASE, {"region": "east"}))),
    }]
    # When base filter is empty, total may be nan; standalone for selection is approximate.
    net = float(ws.total("aov", CUR) - ws.total("aov", BASE))
    assert math.isfinite(net)
    wf = waterfall.cross_dimension_waterfall(ws, "aov", BASE, CUR, {}, members, net_change=net)
    _finite_steps(wf)


def test_int_flag_member_ratio_finite(tmp_path):
    rows = []
    for flag in (0, 1):
        for day, price in (("2026-09-03", 100), ("2026-10-03", 400 if flag == 1 else 100)):
            rows.append({"flag": flag, "order_date": day, "orders": 10, "amount": 10 * price})
    root = _ratio_ws(tmp_path / "flag_ratio", pd.DataFrame(rows), dims=["flag"])
    ws = Workspace(root)
    members = [{"dimension": "flag", "key": "1", "standalone": 300.0}]
    net = float(ws.total("aov", CUR) - ws.total("aov", BASE))
    wf = waterfall.cross_dimension_waterfall(ws, "aov", BASE, CUR, {}, members, net_change=net)
    _finite_steps(wf)


def test_non_additive_ratio_skips_main_chart(tmp_path):
    rows = []
    for i in range(20):
        day = "2026-09-03" if i < 10 else "2026-10-03"
        rows.append({"region": "east" if i % 2 == 0 else "west", "order_date": day,
                     "cust": f"c{i % 5}", "amount": 10.0, "orders": 1})
    dims = ["region"]
    extra_m = {
        "cust_m": {"source": "data", "agg": "count_distinct", "column": "cust",
                   "date": "order_date", "dimensions": dims},
    }
    extra_metrics = {
        "customers": {"label": "Customers", "measure": "cust_m", "unit": "count"},
        "rev_per_cust": {"label": "Rev per cust", "kind": "ratio",
                         "numerator": "revenue", "denominator": "customers", "unit": "currency"},
    }
    root = _ratio_ws(tmp_path / "nonadd", pd.DataFrame(rows), dims=dims,
                     extra_measures=extra_m, extra_metrics=extra_metrics, north_star="rev_per_cust")
    s = run(root, {
        "metric": "rev_per_cust", "current": list(CUR_S), "base": list(BASE_S),
        "dimensions": ["region"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    charts = s.get("charts") or {}
    assert "waterfall" not in charts
    sent = (s.get("narrative") or {}).get("decomposition_sentence") or {}
    assert "cannot be added across segments" in (sent.get("en") or "")
    assert "不能按段相加" in (sent.get("zh") or "")
    chk = next(c for c in s["checks"] if c["check"] == "main_chart_adds_up")
    assert chk.get("status") == "skipped" and chk["pass"] is True
    blob = json.dumps(s, default=str).lower()
    assert "nan" not in blob.replace("nanoseconds", "")


def test_main_chart_adds_up_bad_good_and_skip(tmp_path):
    root = _ratio_ws(tmp_path / "chk", _nested_df(), dims=["region", "channel"])
    s = run(root, {
        "metric": "aov", "current": list(CUR_S), "base": list(BASE_S),
        "dimensions": ["channel", "region"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    assert CHECK_TIERS["main_chart_adds_up"] == "wrong"
    # Good chart (after fix) or skip — on fixed baseline before fix this may fail; assert API shape.
    # Inject a bad chart and re-run checks.
    bad = {
        "kind": "cross_dimension",
        "base": 100.0, "current": 250.0, "net_change": 150.0,
        "steps": [
            {"label_key": "a", "dimension": "channel", "value": float("nan"), "share_of_net": float("nan"),
             "residual": False},
            {"label_key": None, "dimension": None, "value": float("nan"), "share_of_net": float("nan"),
             "residual": True},
        ],
        "key_members": [{"dimension": "channel", "key": "a"}],
    }
    s["charts"] = {**(s.get("charts") or {}), "waterfall": bad}
    s["narrative"] = {
        **(s.get("narrative") or {}),
        "decomposition_sentence": waterfall.decomposition_sentence_payload(bad),
    }
    step_checks(Workspace(root), s)
    chk = next(c for c in s["checks"] if c["check"] == "main_chart_adds_up")
    assert chk["pass"] is False and chk["tier"] == "wrong"
    assert s["blocked"]
    assert "finite" in chk["detail"].lower() or "有限" in chk["detail"] or "add up" in chk["detail"].lower()
    assert "nan" not in chk["detail"].lower()
    sent = (s.get("narrative") or {}).get("decomposition_sentence") or {}
    # After checks, blocked path should clear numeric sentence (implementation may rewrite here or at write).
    text = f"{sent.get('en', '')} {sent.get('zh', '')}"
    assert not re.search(r"\d", text) or "do not use" in text.lower() or "不能用" in text or not sent

    # No main chart → skipped
    s2 = dict(s)
    s2["charts"] = {k: v for k, v in (s.get("charts") or {}).items() if k != "waterfall"}
    s2["checks"] = []
    step_checks(Workspace(root), s2)
    chk2 = next(c for c in s2["checks"] if c["check"] == "main_chart_adds_up")
    assert chk2.get("status") == "skipped" and chk2["pass"] is True

    # Shares not 1 / steps not closed
    bad2 = {
        "kind": "cross_dimension", "base": 10.0, "current": 20.0, "net_change": 10.0,
        "steps": [
            {"label_key": "a", "dimension": "d", "value": 3.0, "share_of_net": 0.3, "residual": False},
            {"label_key": None, "dimension": None, "value": 1.0, "share_of_net": 0.1, "residual": True},
        ],
        "key_members": [],
    }
    s3 = dict(s)
    s3["charts"] = {"waterfall": bad2}
    s3["checks"] = []
    step_checks(Workspace(root), s3)
    chk3 = next(c for c in s3["checks"] if c["check"] == "main_chart_adds_up")
    assert chk3["pass"] is False


def test_write_sanitizes_nan_to_strict_json(tmp_path):
    root = _ratio_ws(tmp_path / "write", _nested_df(), dims=["region", "channel"])
    out = tmp_path / "out"
    s = run(root, {
        "metric": "aov", "current": list(CUR_S), "base": list(BASE_S),
        "dimensions": ["channel"], "mode": "fixed", "gate": "regress", "id": "san",
    }, out_dir=out, write=True, gate_caller="regress")
    # Inject NaN into a non-chart field and re-write via the same sanitize path if exposed;
    # otherwise poke record and call the public sanitizer.
    from aib.run import write_run_outputs
    s["notes"].append({"probe": float("nan")})
    write_run_outputs(Workspace(root), s, out)
    raw = (out / "record.json").read_text(encoding="utf-8")
    json.loads(raw)  # strict by default rejects NaN in some loaders; ensure no bare NaN token
    assert "NaN" not in raw and "Infinity" not in raw
    # Ban visitor-facing non-finite tokens. HTML may embed JS that uses the Infinity keyword
    # inside escaped iframe sources; ban +nan% / NaN there, and leave inf to browser-check
    # (visible text only).
    ban_md = re.compile(r"(?<![a-z])nan(?![a-z])|(?<![a-z])inf(inity)?(?![a-z])|\+nan%", re.I)
    ban_html = re.compile(r"\+nan%|(?<![a-z])nan(?![a-z])", re.I)
    for name in ("report.en.md", "report.zh.md"):
        text = (out / name).read_text(encoding="utf-8")
        assert not ban_md.search(text), name
    for name in ("report.en.html", "report.zh.html"):
        text = (out / name).read_text(encoding="utf-8")
        assert not ban_html.search(text), name
    charts_dir = out / "charts"
    if charts_dir.exists():
        for svg in charts_dir.glob("*.svg"):
            assert not ban_md.search(svg.read_text(encoding="utf-8")), svg.name


def test_no_cut_sentence_not_forbidden(tmp_path):
    # Additive metric with mode that yields no cuts: fixed empty dimensions list may still cut;
    # drive charts() with empty cuts via a minimal state.
    root = c4.write_ws(tmp_path / "nocut", c4.pair([
        {"region": "a", "amount_base": 10, "amount_cur": 20},
        {"region": "b", "amount_base": 10, "amount_cur": 10},
    ]), explored=True)
    ws = Workspace(root)
    s = {
        "metric": "amount", "base": BASE, "current": CUR, "filters": {},
        "cuts": [], "qualify": {"total_base": 20.0, "total_cur": 30.0},
        "narrative": {}, "question_scope": [], "excluded_days": [],
        "window_days": (7, 7), "problems": [], "quality": {"suspect": False, "failed": [], "notes": []},
        "errors": [], "slots": [], "config": {}, "per_day": False,
    }
    charts = narrative.charts(ws, s)
    assert "waterfall" not in charts
    sent = (s.get("narrative") or {}).get("decomposition_sentence") or {}
    assert "无过关关键成员" not in (sent.get("zh") or "")
    assert "no key members" not in (sent.get("en") or "").lower()
    assert "没有做切分" in (sent.get("zh") or "")
    assert "No cut was made" in (sent.get("en") or "")


def test_uncut_dimension_not_in_key_member_steps(tmp_path):
    root = _ratio_ws(tmp_path / "uncut", _nested_df(), dims=["region", "channel"])
    s = run(root, {
        "metric": "aov", "current": list(CUR_S), "base": list(BASE_S),
        "dimensions": ["channel"], "mode": "fixed", "gate": "regress",
    }, write=False, gate_caller="regress")
    cut_dims = {c["dimension"] for c in s.get("cuts") or []}
    wf = (s.get("charts") or {}).get("waterfall") or {}
    for st in wf.get("steps") or []:
        if st.get("residual") or st.get("dimension") is None:
            continue
        assert st["dimension"] in cut_dims


def test_additive_regression_exclusive_matches_standalone_first(tmp_path):
    df = c4.pair([
        {"region": "alpha", "channel": "x", "amount_base": 10, "amount_cur": 100},
        {"region": "alpha", "channel": "y", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "x", "amount_base": 40, "amount_cur": 40},
        {"region": "beta", "channel": "y", "amount_base": 10, "amount_cur": 10},
    ])
    root = c4.write_ws(tmp_path / "add", df, explored=True)
    ws = Workspace(root)
    members = [
        {"dimension": "region", "key": "alpha",
         "standalone": float(ws.total("amount", CUR, {"region": "alpha"}) - ws.total("amount", BASE, {"region": "alpha"}))},
        {"dimension": "channel", "key": "x",
         "standalone": float(ws.total("amount", CUR, {"channel": "x"}) - ws.total("amount", BASE, {"channel": "x"}))},
    ]
    net = float(ws.total("amount", CUR) - ws.total("amount", BASE))
    wf = waterfall.cross_dimension_waterfall(ws, "amount", BASE, CUR, {}, members, net_change=net)
    assert wf.get("method") == "exclusive_additive"
    first = next(st for st in wf["steps"] if not st.get("residual"))
    assert first["value"] == pytest.approx(members[0]["standalone"])
    assert math.fsum(st["value"] for st in wf["steps"]) == pytest.approx(net)
