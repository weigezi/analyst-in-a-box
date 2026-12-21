"""End-to-end: a dimension derived from the analysed metric is structure, not a cause.

Real path only: intake.init → intake.confirm → run → report.render / reportpage.render,
in both zh and en. Tables are invented here; column names are neutral on purpose
(orders, lines, amount, channel, region). Nothing is read from outside tmp_path.

The structure note is a product string. On a tree that does not yet mark metric-derived
dimensions, the positive cases fail because the note is absent and narrative.main still
names the derived band.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake, report, reportpage
from aib.run import run
from aib.workspace import Workspace

NOTE_ZH = "这是结构，不是原因。"
NOTE_EN = "This is structure, not a cause."


# ---------- invented tables ----------

def _multi_row_orders(seed=23, start="2025-05-01", end="2026-06-28", per_day=22):
    """One order on 1..6 rows. Late window: amount per row rises, so the amount band moves."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    n_orders = int(rng.poisson(per_day, len(days)).sum())
    od = np.repeat(days, rng.poisson(per_day, len(days)))[:n_orders]
    if len(od) < n_orders:
        od = np.resize(days.to_numpy(), n_orders)
    size = rng.choice([1, 2, 3, 4, 5, 6], n_orders, p=[0.25, 0.3, 0.2, 0.12, 0.08, 0.05])
    channel = rng.choice(["web", "app", "store"], n_orders, p=[0.5, 0.3, 0.2])
    region = rng.choice(["north", "south"], n_orders, p=[0.55, 0.45])
    unit = rng.lognormal(np.log(np.where(channel == "web", 90.0, np.where(channel == "app", 120.0, 70.0))), 0.35, n_orders)
    late = pd.to_datetime(od) >= pd.Timestamp(end) - pd.Timedelta(days=13)
    unit = np.where(late, unit * 1.65, unit)
    # rows per order also shifts late, so the rows-per-order band is a real cut, not a flat column
    size = np.where(late, np.clip(size + 1, 1, 6), size)
    keys = np.array([f"o{i}" for i in range(n_orders)])
    rep = np.repeat(np.arange(n_orders), size)
    amount = (unit[rep] * rng.uniform(0.85, 1.15, len(rep))).round(2)
    frame = pd.DataFrame({
        "order_id": keys[rep],
        "dt": pd.to_datetime(od[rep]).strftime("%Y-%m-%d"),
        "channel": channel[rep],
        "region": region[rep],
        "amount": amount,
    })
    return frame.sample(frac=1.0, random_state=3).reset_index(drop=True)


def _orders_and_lines(seed=41, start="2025-03-01", end="2026-02-26", per_day=14,
                      main_amount="amount", detail_amount=False):
    """orders: one row per order. lines: 1..5 rows per order. Late window lifts the order amount."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    keys = np.array([f"o{i:05d}" for i in range(n)])
    n_lines = rng.choice([1, 2, 3, 4, 5], n, p=[0.28, 0.3, 0.2, 0.14, 0.08])
    channel = rng.choice(["web", "app"], n, p=[0.6, 0.4])
    region = rng.choice(["north", "south"], n)
    amount = (rng.lognormal(np.log(280.0), 0.45, n) + 12 * n_lines).round(2)
    late = pd.to_datetime(od) >= pd.Timestamp(end) - pd.Timedelta(days=13)
    amount = np.where(late, amount * 1.45, amount).round(2)
    n_lines = np.where(late, np.clip(n_lines + 1, 1, 5), n_lines)
    orders = pd.DataFrame({
        "order_id": keys,
        "dt": pd.to_datetime(od).strftime("%Y-%m-%d"),
        "channel": channel,
        "region": region,
        main_amount: amount,
    })
    rep = np.repeat(np.arange(n), n_lines)
    lines = pd.DataFrame({
        "line_id": [f"l{j}" for j in range(len(rep))],
        "order_id": keys[rep],
        "dt": orders["dt"].to_numpy()[rep],
        "region": region[rep],
    })
    if detail_amount:
        piece = (amount[rep] / n_lines[rep] * rng.uniform(0.9, 1.1, len(rep))).round(2)
        piece = np.where(late[rep], piece * 1.35, piece).round(2)
        lines["amount"] = piece
    return orders, lines.sample(frac=1.0, random_state=2).reset_index(drop=True)


# ---------- intake / confirm / run ----------

def _write_tables(folder: Path, frames: dict) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, frame in frames.items():
        path = folder / f"{name}.csv"
        frame.to_csv(path, index=False)
        paths.append(path)
    return paths


def _confirm(ws: Path, draft: dict, extra: dict, follow=None):
    ans, via = {}, {}
    for q in draft["questions"]:
        if q.get("suggested") is not None:
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(extra)
    ans["_via"] = via
    follow = follow or {}
    last = None
    for _ in range(8):
        try:
            return intake.confirm(ws, ans), ans
        except intake.NeedsAnswers as exc:
            last = exc
            for q in exc.questions:
                if q["id"] in ans:
                    continue
                if q["id"] in follow:
                    ans[q["id"]] = follow[q["id"]]
                elif q["id"].startswith("role:"):
                    ans[q["id"]] = follow.get(q["id"], "skip")
                elif q.get("suggested") is not None:
                    ans[q["id"]] = q["suggested"]
                else:
                    ans[q["id"]] = "skip"
    raise last


def _proposals(draft: dict) -> dict:
    q = next((x for x in draft["questions"] if x["id"] == "derived_dimensions"), None)
    assert q is not None, [x["id"] for x in draft["questions"]]
    props = q.get("proposals") or [q["proposal"]]
    return {p.get("kind"): p for p in props}


def _specs(ws: Path) -> list[dict]:
    proj = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8"))
    return [s for src in (proj.get("sources") or {}).values() for s in (src.get("derive_columns") or [])]


def _ops(specs: list[dict]) -> set[tuple]:
    return {(s.get("op"), s.get("agg")) for s in specs}


def _render_both(ws: Workspace, state: dict) -> dict:
    out = {}
    for lang in ("zh", "en"):
        out[f"md_{lang}"] = report.render(ws, state, lang)
        out[f"html_{lang}"] = reportpage.render(ws, state, lang)
    return out


def _assert_note_once(texts: dict, *, present: bool):
    md_zh, md_en = texts["md_zh"], texts["md_en"]
    html_zh, html_en = texts["html_zh"], texts["html_en"]
    if present:
        assert md_zh.count(NOTE_ZH) == 1, md_zh[:2500]
        assert md_en.count(NOTE_EN) == 1, md_en[:2500]
        assert NOTE_ZH in html_zh, html_zh[:1500]
        assert NOTE_EN in html_en, html_en[:1500]
        assert "。。" not in md_zh
        assert "。这是结构" in md_zh or md_zh.strip().endswith(NOTE_ZH) or NOTE_ZH in md_zh
        assert f" {NOTE_EN}" in md_en
        assert f".{NOTE_EN}" not in md_en.replace(". ", " ")
        assert "This is structure, not a cause. This is structure" not in md_en
    else:
        assert NOTE_ZH not in md_zh, md_zh[:2500]
        assert NOTE_EN not in md_en, md_en[:2500]
        assert NOTE_ZH not in html_zh
        assert NOTE_EN not in html_en


def _main_dim(state: dict):
    main = (state.get("narrative") or {}).get("main") or {}
    return main.get("dimension")


def _run_cut(ws_path: Path, first_run: dict, metric: str, dimension: str, out_dir: Path):
    W = Workspace(ws_path)
    state = run(W, {**first_run, "metric": metric, "dimensions": [dimension]}, out_dir=out_dir)
    assert not state.get("blocked"), state.get("errors")
    assert state.get("cuts"), state.get("cuts")
    assert state["cuts"][0]["dimension"] == dimension
    return W, state, _render_both(W, state)


# ---------- Positive 1: one-order-multi-row, by_key + div + bands ----------

def test_positive_multi_row_amount_band_is_structure_not_a_cause(tmp_path):
    tables = tmp_path / "tables"
    paths = _write_tables(tables, {"orders": _multi_row_orders()})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en")
    props = _proposals(draft)
    assert "per_key_ratio" in props and "per_key_rows" in props
    amount_band = props["per_key_ratio"]["dimension"]
    out, _ = _confirm(ws, draft, dict(
        date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    specs = _specs(ws)
    assert ("by_key", "sum") in _ops(specs) or ("by_key", "first") in _ops(specs)
    assert ("by_key", "count") in _ops(specs)
    assert ("div", None) in _ops(specs) and ("bands", None) in _ops(specs)
    metric = out["first_run"]["metric"]
    assert metric == "amount"
    W, state, texts = _run_cut(ws, out["first_run"], metric, amount_band, tmp_path / "out")
    _assert_note_once(texts, present=True)
    assert _main_dim(state) != amount_band
    assert amount_band in W.dimensions


# ---------- Positive 2: main + detail, from_detail metric band ----------

def test_positive_detail_metric_band_is_structure_not_a_cause(tmp_path):
    orders, lines = _orders_and_lines(main_amount="amount", detail_amount=False)
    paths = _write_tables(tmp_path / "tables", {"orders": orders, "lines": lines})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en", main="orders")
    assert draft["main"] == "orders"
    props = _proposals(draft)
    assert "detail_ratio" in props and "detail_rows" in props
    amount_band = props["detail_ratio"]["dimension"]
    out, _ = _confirm(ws, draft, dict(
        main_table="orders", date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    specs = _specs(ws)
    assert ("from_detail", "count") in _ops(specs)
    assert ("div", None) in _ops(specs) and ("bands", None) in _ops(specs)
    count = next(s for s in specs if s.get("op") == "from_detail")
    assert count["columns"] == ["order_id"] and count.get("source") == "lines"
    metric = out["first_run"]["metric"]
    W, state, texts = _run_cut(ws, out["first_run"], metric, amount_band, tmp_path / "out")
    _assert_note_once(texts, present=True)
    assert _main_dim(state) != amount_band
    measure = W.measures[W.metrics[metric]["measure"]]
    assert (measure["source"], measure["column"]) == ("orders", "amount")


# ---------- Negative 1: rows-per-order band is not the metric ----------

def test_negative_rows_per_order_band_is_not_structure(tmp_path):
    tables = tmp_path / "tables"
    paths = _write_tables(tables, {"orders": _multi_row_orders()})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en")
    props = _proposals(draft)
    rows_band = props["per_key_rows"]["dimension"]
    out, _ = _confirm(ws, draft, dict(
        date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    specs = _specs(ws)
    rows_specs = [s for s in specs if s.get("name") in {rows_band, props["per_key_rows"]["ratio_column"]}]
    assert any(s.get("op") == "by_key" and s.get("agg") == "count" for s in specs)
    assert any(s.get("op") == "bands" and s.get("name") == rows_band for s in specs)
    W, state, texts = _run_cut(ws, out["first_run"], out["first_run"]["metric"], rows_band, tmp_path / "out")
    _assert_note_once(texts, present=False)
    # Allowed in narrative.main: the rows band is a cut of the amount, not a restatement of it.
    main = _main_dim(state)
    assert main in (None, rows_band)
    if not (state.get("narrative") or {}).get("general_change"):
        assert main == rows_band
    assert rows_specs or rows_band in W.dimensions


def test_negative_detail_rows_band_is_not_structure(tmp_path):
    orders, lines = _orders_and_lines()
    paths = _write_tables(tmp_path / "tables", {"orders": orders, "lines": lines})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en", main="orders")
    props = _proposals(draft)
    rows_band = props["detail_rows"]["dimension"]
    out, _ = _confirm(ws, draft, dict(
        main_table="orders", date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    specs = _specs(ws)
    count = next(s for s in specs if s.get("op") == "from_detail" and s.get("agg") == "count")
    assert count["columns"] == ["order_id"]
    W, state, texts = _run_cut(ws, out["first_run"], out["first_run"]["metric"], rows_band, tmp_path / "out")
    _assert_note_once(texts, present=False)
    main = _main_dim(state)
    assert main in (None, rows_band)
    if not (state.get("narrative") or {}).get("general_change"):
        assert main == rows_band
    assert rows_band in W.dimensions


# ---------- Negative 2: native channel / region ----------

@pytest.mark.parametrize("native", ["channel", "region"])
def test_negative_native_dimension_is_not_structure(tmp_path, native):
    paths = _write_tables(tmp_path / "tables", {"orders": _multi_row_orders()})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en")
    out, _ = _confirm(ws, draft, dict(
        date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    W, state, texts = _run_cut(ws, out["first_run"], out["first_run"]["metric"], native, tmp_path / "out")
    _assert_note_once(texts, present=False)
    assert native in W.dimensions
    assert W.dimensions[native]["column"] == native


# ---------- Negative 3: order count must not pick up an amount-only band ----------

def test_negative_order_count_does_not_flag_amount_band_or_count_key(tmp_path):
    paths = _write_tables(tmp_path / "tables", {"orders": _multi_row_orders()})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en")
    props = _proposals(draft)
    amount_band = props["per_key_ratio"]["dimension"]
    rows_band = props["per_key_rows"]["dimension"]
    out, _ = _confirm(ws, draft, dict(
        date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    assert "id_count" in out["metrics"]
    W = Workspace(ws)
    count_measure = W.measures[W.metrics["id_count"]["measure"]]
    assert count_measure.get("column") == "order_id"
    # Amount band: analysing order count must not treat the amount chain as coming from the key.
    _, state_amt, texts_amt = _run_cut(ws, out["first_run"], "id_count", amount_band, tmp_path / "out_amt")
    _assert_note_once(texts_amt, present=False)
    # Rows band: by_key count / from_detail count must not treat columns[0] as a value column.
    _, state_rows, texts_rows = _run_cut(ws, out["first_run"], "id_count", rows_band, tmp_path / "out_rows")
    _assert_note_once(texts_rows, present=False)
    assert _main_dim(state_amt) in (None, amount_band)
    assert _main_dim(state_rows) in (None, rows_band)


def test_negative_order_count_detail_from_detail_count_skips_key(tmp_path):
    orders, lines = _orders_and_lines()
    paths = _write_tables(tmp_path / "tables", {"orders": orders, "lines": lines})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en", main="orders")
    props = _proposals(draft)
    amount_band = props["detail_ratio"]["dimension"]
    rows_band = props["detail_rows"]["dimension"]
    out, _ = _confirm(ws, draft, dict(
        main_table="orders", date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    count = next(s for s in _specs(ws) if s.get("op") == "from_detail" and s.get("agg") == "count")
    assert count["columns"][0] == "order_id" and len(count["columns"]) == 1
    _, _, texts_amt = _run_cut(ws, out["first_run"], "id_count", amount_band, tmp_path / "out_amt")
    _assert_note_once(texts_amt, present=False)
    _, _, texts_rows = _run_cut(ws, out["first_run"], "id_count", rows_band, tmp_path / "out_rows")
    _assert_note_once(texts_rows, present=False)


# ---------- Negative 4: same column name on main and detail ----------

def _declare_from_detail_amount_band(ws: Path, *, band="detail_amount_band"):
    """Intake auto-derives from_detail *count*, never from_detail *sum* of the detail amount.

    After a real confirm, declare that sum-and-band on the confirmed workspace so the
    report path can be exercised without changing intake or sources.
    """
    proj = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8"))
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    orders_spec = proj["sources"]["orders"]
    derive = list(orders_spec.get("derive_columns") or [])
    derive.extend([
        {"name": "detail_amount_sum", "op": "from_detail", "agg": "sum",
         "columns": ["order_id", "amount"], "source": "lines", "detail_key": "order_id"},
        {"name": band, "op": "bands", "columns": ["detail_amount_sum"],
         "edges": [40.0, 120.0, 250.0], "labels": ["lo", "mid", "hi", "top"]},
    ])
    orders_spec["derive_columns"] = derive
    # The detail metric is computed on the lines table. Put the same band on that table
    # by grouping the detail amount (by_key), so a lines-amount run can cut it. The
    # orders-side declaration stays the from_detail chain the boundary is about.
    lines_spec = proj["sources"]["lines"]
    lines_derive = list(lines_spec.get("derive_columns") or [])
    lines_derive.extend([
        {"name": "detail_amount_sum", "op": "by_key", "agg": "sum", "columns": ["order_id", "amount"]},
        {"name": band, "op": "bands", "columns": ["detail_amount_sum"],
         "edges": [40.0, 120.0, 250.0], "labels": ["lo", "mid", "hi", "top"]},
    ])
    lines_spec["derive_columns"] = lines_derive
    (ws / "project.yaml").write_text(yaml.safe_dump(proj, allow_unicode=True, sort_keys=False), encoding="utf-8")
    model["dimensions"][band] = {
        "label": {"en": "Detail amount (bands)", "zh": "明细金额（分档）"},
        "column": band,
    }
    for measure in model["measures"].values():
        dims = list(measure.get("dimensions") or [])
        if band not in dims:
            dims.append(band)
            measure["dimensions"] = dims
    (ws / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return band


def test_negative_same_amount_name_from_detail_sum_is_source_aware(tmp_path):
    orders, lines = _orders_and_lines(main_amount="amount", detail_amount=True)
    paths = _write_tables(tmp_path / "tables", {"orders": orders, "lines": lines})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en", main="orders")
    out, _ = _confirm(
        ws, draft,
        dict(main_table="orders", date_column="dt", order_id="order_id", template="orders",
             measure_columns=["amount"], measure_roles={"amount": "amount"},
             dimensions=["channel", "region"], single_point_share=0.5,
             north_star="orders__amount"),
        follow={"role:lines.amount": "amount"},
    )
    assert "orders__amount" in out["metrics"] and "lines__amount" in out["metrics"]
    W = Workspace(ws)
    main_m = W.measures[W.metrics["orders__amount"]["measure"]]
    detail_m = W.measures[W.metrics["lines__amount"]["measure"]]
    assert (main_m["source"], main_m["column"]) == ("orders", "amount")
    assert (detail_m["source"], detail_m["column"]) == ("lines", "amount")

    band = _declare_from_detail_amount_band(ws)
    specs = _specs(ws)
    summed = next(s for s in specs if s.get("op") == "from_detail" and s.get("agg") == "sum")
    assert summed["columns"] == ["order_id", "amount"] and summed["source"] == "lines"

    # Main amount must not treat detail.amount as its own column just because the names match.
    _, state_main, texts_main = _run_cut(
        ws, out["first_run"], "orders__amount", band, tmp_path / "out_main")
    _assert_note_once(texts_main, present=False)
    assert _main_dim(state_main) in (None, band)

    # The same band, analysed as the detail amount, does come from (lines, amount).
    _, state_detail, texts_detail = _run_cut(
        ws, out["first_run"], "lines__amount", band, tmp_path / "out_detail")
    _assert_note_once(texts_detail, present=True)
    assert _main_dim(state_detail) != band
