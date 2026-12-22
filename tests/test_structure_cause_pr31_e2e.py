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
    _, state_rows, texts_rows = _run_cut(ws, out["first_run"], "id_count", rows_band, tmp_path / "out_rows")
    _assert_note_once(texts_rows, present=False)
    # Non-structure first cut: keep the baseline finding. The stop/sample guard is only
    # for promoting a sibling after a structure first cut.
    assert (state_rows.get("narrative") or {}).get("main") is not None, state_rows.get("narrative")
    zh_rows = _section(texts_rows["md_zh"], "结论", "Conclusion")
    en_rows = _section(texts_rows["md_en"], "结论", "Conclusion")
    assert "过线的解释格是 **每个订单编号在lines里的行数（分档）=1) < 2**：拉动 −17。" in zh_rows, zh_rows
    assert (
        "The explanation cell that clears the gates is **Rows in lines per Order ID (bands)=1) < 2**: "
        "it moved the number by −17."
    ) in en_rows, en_rows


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


# ---------- review: mixed cuts, structure-only, note placement ----------

def _mixed_channel_orders(seed=5, start="2025-05-01", end="2026-06-28", per_day=22, web_p=0.18):
    """Multi-row orders where a late web jump is a real channel finding.

    Amount-per-row also moves, so the metric-derived band is a structure cut beside
    the rows-per-order band, channel and region. Default web share stays small so a
    current-window web group can fall under the sample threshold; raise per_day and
    web_p when the sibling must clear that threshold.
    """
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    n_orders = int(rng.poisson(per_day, len(days)).sum())
    od = np.repeat(days, rng.poisson(per_day, len(days)))[:n_orders]
    if len(od) < n_orders:
        od = np.resize(days.to_numpy(), n_orders)
    size = rng.choice([1, 2, 3, 4, 5, 6], n_orders, p=[0.25, 0.3, 0.2, 0.12, 0.08, 0.05])
    channel = rng.choice(["web", "app", "store"], n_orders, p=[web_p, 0.50, 0.50 - web_p])
    region = rng.choice(["north", "south"], n_orders, p=[0.55, 0.45])
    unit = rng.lognormal(np.log(np.where(channel == "web", 70.0, np.where(channel == "app", 110.0, 90.0))), 0.25, n_orders)
    late = pd.to_datetime(od) >= pd.Timestamp(end) - pd.Timedelta(days=13)
    unit = np.where(late & (channel == "web"), unit * 4.5, unit)
    unit = np.where(late & (channel != "web"), unit * 1.04, unit)
    size = np.where(late, np.clip(size + 1, 1, 6), size)
    keys = np.array([f"o{i}" for i in range(n_orders)])
    rep = np.repeat(np.arange(n_orders), size)
    amount = (unit[rep] * rng.uniform(0.9, 1.1, len(rep))).round(2)
    frame = pd.DataFrame({
        "order_id": keys[rep],
        "dt": pd.to_datetime(od[rep]).strftime("%Y-%m-%d"),
        "channel": channel[rep],
        "region": region[rep],
        "amount": amount,
    })
    return frame.sample(frac=1.0, random_state=3).reset_index(drop=True)


def _drill_prefix_orders(seed=19, start="2025-05-01", end="2026-06-28", per_day=22):
    """Same shape as the mixed table, tuned so a drill keeps channel as the leaf finding."""
    return _mixed_channel_orders(seed=seed, start=start, end=end, per_day=per_day)


def _section(md: str, *titles: str) -> str:
    chunks = md.split("\n## ")
    for chunk in chunks:
        head = chunk.split("\n", 1)[0].lstrip("# ").strip()
        if head in titles or any(chunk.startswith(t) for t in titles):
            return chunk
    raise AssertionError(f"missing section {titles} in:\n{md[:1500]}")


def _dim_label(ws: Workspace, dim: str, lang: str) -> str:
    from aib.workspace import label
    return label(ws.dimensions[dim].get("label", dim), lang)


def _note_lines(text: str, note: str) -> list[str]:
    return [line for line in text.splitlines() if note in line]


def _assert_note_only_on_named_dim(texts: dict, labels: dict):
    """The structure note may sit only on a line that names that structure dimension."""
    pairs = (
        ("md_zh", NOTE_ZH, labels["zh"], ("排除：",)),
        ("md_en", NOTE_EN, labels["en"], ("Ruled out:",)),
        ("html_zh", NOTE_ZH, labels["zh"], ("排除：",)),
        ("html_en", NOTE_EN, labels["en"], ("Ruled out:",)),
    )
    for key, note, dim_label, banned in pairs:
        text = texts[key]
        hits = _note_lines(text, note)
        assert hits, text[:2000]
        if key.startswith("md_"):
            assert text.count(note) == 1, text[:2500]
        else:
            assert text.count(note) == 1, text[:2500]
        for line in hits:
            assert dim_label in line or labels["dim"] in line, line
            for prefix in banned:
                assert prefix not in line, line
            assert "整体在通常范围内" not in line
            assert "within its usual range" not in line


def _run_dims(ws_path: Path, first_run: dict, metric: str, dimensions: list[str], out_dir: Path, **extra):
    W = Workspace(ws_path)
    cfg = {**first_run, "metric": metric, "dimensions": dimensions, **extra}
    state = run(W, cfg, out_dir=out_dir)
    assert not state.get("blocked"), state.get("errors")
    assert state.get("cuts"), state.get("cuts")
    return W, state, _render_both(W, state)


def _current_window_orders(frame: pd.DataFrame, state: dict, *, channel: str | None = None) -> int:
    start, end = str(state["current"][0]), str(state["current"][1])
    cur = frame[(frame["dt"] >= start) & (frame["dt"] <= end)]
    if channel is not None:
        cur = cur[cur["channel"] == channel]
    return int(cur["order_id"].nunique())


def _five_section_titles(lang: str) -> tuple[tuple[str, ...], ...]:
    if lang == "zh":
        return (("结论",), ("拆解",), ("为什么",), ("谁该做什么",), ("待你确认",))
    return (("Conclusion",), ("Breakdown",), ("Why",), ("Who should act",), ("Waiting for you",))


def _assert_five_sections_name_main(texts: dict, *, zh_main: str, en_main: str,
                                   zh_dim: str, en_dim: str, key: str):
    """Conclusion / Why / Who / Waiting name the same main cause; Breakdown shows that cut."""
    for lang, main, dim in (("zh", zh_main, zh_dim), ("en", en_main, en_dim)):
        md = texts[f"md_{lang}"]
        html = texts[f"html_{lang}"]
        conclusion, breakdown, why, who, confirm = (
            _section(md, *titles) for titles in _five_section_titles(lang)
        )
        for block in (conclusion, why, who, confirm):
            assert main in block, (lang, main, block[:900])
        assert dim in breakdown and key in breakdown, breakdown[:900]
        assert "样本太少，不点名" not in breakdown
        assert "too small to name" not in breakdown
        for block in (conclusion, why, who, confirm, html):
            assert main in block, (lang, main, block[:900])


def _assert_five_sections_do_not_name(texts: dict, *, banned: tuple[str, ...],
                                     stop_zh: str, stop_en: str):
    """A stopped, un-namable sibling must not be named as the cause in any of the five sections."""
    for lang, stop in (("zh", stop_zh), ("en", stop_en)):
        md = texts[f"md_{lang}"]
        html = texts[f"html_{lang}"]
        conclusion, breakdown, why, who, confirm = (
            _section(md, *titles) for titles in _five_section_titles(lang)
        )
        assert stop in breakdown, breakdown[:1200]
        for block in (conclusion, why, who, confirm):
            for token in banned:
                assert token not in block, (lang, token, block[:900])
        for token in banned:
            # HTML embeds the full report; the named-cause lines must still omit the stopped group.
            assert f"**{token}**" not in html, html[:1500]
            assert f"「{token}」" not in html or stop in html


def test_mixed_cuts_keep_non_structure_main_and_strip_structure_prefix(tmp_path):
    # Enough current-window web orders that the channel cut may name a winner.
    frame = _mixed_channel_orders(per_day=40, web_p=0.28)
    paths = _write_tables(tmp_path / "tables", {"orders": frame})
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
    dims = [amount_band, rows_band, "channel", "region"]
    W, state, texts = _run_dims(
        ws, out["first_run"], "amount", dims, tmp_path / "out_each", mode="each")
    from aib.explanation_cells import judge_cut
    from aib.structure_cause import dimension_comes_from_metric

    assert dimension_comes_from_metric(W, "amount", amount_band)
    assert not dimension_comes_from_metric(W, "amount", rows_band)
    channel_cut = next(c for c in state["cuts"] if c["dimension"] == "channel" and not c.get("filters"))
    judged = judge_cut(channel_cut["result"], W, dimension="channel")
    assert judged["kind"] == "findings" and judged["main"]["cell"]["key"] == "web"
    assert (channel_cut.get("decision") or {}).get("then", {}).get("action") != "stop", channel_cut.get("decision")
    assert float((channel_cut.get("gate") or {}).get("top1_n") or 0) >= 30
    assert _current_window_orders(frame, state, channel="web") >= 30

    narr = state.get("narrative") or {}
    assert narr.get("general_change") is False, narr
    main = narr.get("main") or {}
    assert main.get("dimension") == "channel", main
    assert main.get("key") == "web", main
    path_dims = [d for d, _ in (main.get("path") or [])]
    assert amount_band not in path_dims, main

    for lang, general, drill_lead in (
        ("zh", "这是普遍变化", "单点集中"),
        ("en", "This is a general change", "single point"),
    ):
        md = texts[f"md_{lang}"]
        conclusion = _section(md, "结论", "Conclusion")
        assert general not in conclusion, conclusion
        assert "渠道=web" in conclusion or "Channel=web" in conclusion, conclusion
        # A single-point drill lead and a general-change lead must not both appear.
        breakdown = _section(md, "拆解", "Breakdown")
        if general in breakdown:
            assert drill_lead not in breakdown
        html = texts[f"html_{lang}"]
        assert general not in html.split("Three lines")[0] if lang == "en" else True
        assert conclusion.count(general) == 0

    _assert_five_sections_name_main(
        texts, zh_main="渠道=web", en_main="Channel=web",
        zh_dim="渠道", en_dim="Channel", key="web")
    _assert_html_top_confirm_matches_markdown(texts, named_only=True)

    # Drill path: a non-structure leaf under the structure band must not keep that prefix.
    paths2 = _write_tables(tmp_path / "tables_drill", {"orders": _drill_prefix_orders()})
    ws2 = tmp_path / "ws_drill"
    draft2 = intake.init(paths2, ws2, lang="en")
    props2 = _proposals(draft2)
    amount_band2 = props2["per_key_ratio"]["dimension"]
    rows_band2 = props2["per_key_rows"]["dimension"]
    out2, _ = _confirm(ws2, draft2, dict(
        date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    W2, state2, texts2 = _run_dims(
        ws2, out2["first_run"], "amount",
        [amount_band2, rows_band2, "channel", "region"], tmp_path / "out_drill")
    narr2 = state2.get("narrative") or {}
    main2 = narr2.get("main") or {}
    assert narr2.get("general_change") is False, narr2
    assert main2.get("dimension") == "channel", main2
    path2 = [d for d, _ in (main2.get("path") or [])]
    assert amount_band2 not in path2, main2
    zh_label = _dim_label(W2, amount_band2, "zh")
    en_label = _dim_label(W2, amount_band2, "en")
    zh_conc = _section(texts2["md_zh"], "结论", "Conclusion")
    en_conc = _section(texts2["md_en"], "结论", "Conclusion")
    assert f"{zh_label}=" not in zh_conc, zh_conc
    assert f"{en_label}=" not in en_conc, en_conc
    assert "渠道=web" in zh_conc or "Channel=web" in en_conc
    assert "这是普遍变化" not in zh_conc
    assert "This is a general change" not in en_conc


def test_mixed_cuts_small_sample_stopped_sibling_not_promoted(tmp_path):
    """A non-structure sibling that stops for a too-small sample must not become the main cause."""
    frame = _mixed_channel_orders()
    paths = _write_tables(tmp_path / "tables", {"orders": frame})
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
    W, state, texts = _run_dims(
        ws, out["first_run"], "amount",
        [amount_band, rows_band, "channel", "region"], tmp_path / "out_each", mode="each")
    from aib.explanation_cells import judge_cut

    channel_cut = next(c for c in state["cuts"] if c["dimension"] == "channel" and not c.get("filters"))
    decision = (channel_cut.get("decision") or {}).get("then") or {}
    assert decision.get("action") == "stop", decision
    assert decision.get("reason") == "top_group_too_small", decision
    assert float((channel_cut.get("gate") or {}).get("top1_n") or 0) < 30
    assert _current_window_orders(frame, state, channel="web") < 30
    judged = judge_cut(channel_cut["result"], W, dimension="channel")
    assert judged["kind"] == "findings" and judged["main"]["cell"]["key"] == "web"
    # No channel leaf: mode=each only opens a leaf when the cut drills.
    assert not any(sl.get("dimension") == "channel" and sl.get("leaf") for sl in state.get("slots") or [])

    narr = state.get("narrative") or {}
    main = narr.get("main") or {}
    assert main.get("dimension") != "channel", main
    assert main.get("key") != "web", main

    _assert_five_sections_do_not_name(
        texts,
        banned=("渠道=web", "Channel=web"),
        stop_zh="样本太少，不点名",
        stop_en="too small to name",
    )
    # Conclusion must follow Breakdown: the stopped group is not the named cause.
    zh_conc = _section(texts["md_zh"], "结论", "Conclusion")
    en_conc = _section(texts["md_en"], "结论", "Conclusion")
    assert "渠道=web" not in zh_conc, zh_conc
    assert "Channel=web" not in en_conc, en_conc
    # Remaining cause sections stay aligned with Breakdown rather than the stopped sibling.
    for lang, titles in (
        ("zh", (("为什么",), ("谁该做什么",), ("待你确认",))),
        ("en", (("Why",), ("Who should act",), ("Waiting for you",))),
    ):
        md = texts[f"md_{lang}"]
        for title in titles:
            block = _section(md, *title)
            assert "渠道=web" not in block and "Channel=web" not in block, block

    _assert_small_sample_whole_report_consistent(texts)
    _assert_html_top_confirm_matches_markdown(texts, named_only=False)


def _strip_tags(text: str) -> str:
    """Drop HTML tags. Keep a literal '>' that belongs to a band label such as '>='."""
    out = []
    i = 0
    while i < len(text):
        if text[i] == "<":
            j = text.find(">", i)
            if j < 0:
                out.append(text[i:])
                break
            i = j + 1
            continue
        out.append(text[i])
        i += 1
    return "".join(out).strip()


def _md_confirm_items(md: str, lang: str) -> list[str]:
    title = "待你确认" if lang == "zh" else "Waiting for you"
    block = _section(md, title)
    return [line[2:].strip() for line in block.splitlines() if line.startswith("- ")]


def _html_top_confirm_items(html: str, lang: str) -> list[str]:
    """Items in the HTML top summary, not the embedded Markdown full report."""
    plain = _html_unescape(html)
    cut = plain.find('id="t-full"')
    top = plain if cut < 0 else plain[:cut]
    title = "待你确认" if lang == "zh" else "To confirm"
    marker = f"<h3>{title}</h3>"
    start = top.find(marker)
    if start < 0:
        return []
    rest = top[start + len(marker):]
    nxt = rest.find("<h3>")
    block = rest if nxt < 0 else rest[:nxt]
    items = []
    pos = 0
    while True:
        a = block.find("<li>", pos)
        if a < 0:
            break
        b = block.find("</li>", a)
        if b < 0:
            break
        items.append(_strip_tags(block[a + 4:b]))
        pos = b + 5
    return items


def _assert_html_top_confirm_matches_markdown(texts: dict, *, named_only: bool):
    """HTML top summary To confirm must list the same items as Markdown Waiting for you."""
    rows_zh = "行数（分档）"
    rows_en = "Rows per Order ID (bands)"
    for lang, named, rows_token in (
        ("zh", "渠道=web", rows_zh),
        ("en", "Channel=web", rows_en),
    ):
        md_items = _md_confirm_items(texts[f"md_{lang}"], lang)
        html_items = _html_top_confirm_items(texts[f"html_{lang}"], lang)
        assert html_items == md_items, (lang, html_items, md_items)
        if named_only:
            assert md_items, md_items
            assert all(named in item for item in md_items), md_items
            assert all(named in item for item in html_items), html_items
            assert all(rows_token not in item for item in md_items + html_items), (md_items, html_items)
        else:
            assert md_items == [], md_items
            assert html_items == [], html_items


def _html_unescape(text: str) -> str:
    return (text.replace("&gt;", ">").replace("&lt;", "<")
            .replace("&amp;", "&").replace("&quot;", '"'))


def _html_section(html: str, *titles: str) -> str:
    plain = _html_unescape(html)
    for title in titles:
        for tag in ("h3", "h4", "h2"):
            marker = f"<{tag}>{title}</{tag}>"
            start = plain.find(marker)
            if start < 0:
                continue
            rest = plain[start + len(marker):]
            nxt = len(rest)
            for other in ("h2", "h3", "h4"):
                pos = rest.find(f"<{other}>")
                if 0 <= pos < nxt:
                    nxt = pos
            return rest[:nxt]
    raise AssertionError(f"missing HTML section {titles}")


def _cut_blocks(breakdown: str) -> list[str]:
    chunks = []
    current = []
    for line in breakdown.splitlines():
        if line.startswith("### ") and current:
            chunks.append("\n".join(current))
            current = [line]
        else:
            current.append(line)
    if current:
        chunks.append("\n".join(current))
    return chunks


def _assert_small_sample_whole_report_consistent(texts: dict):
    """When the structure-first fallback names no main cause, every section agrees."""
    rows_zh = "每个订单编号的行数（分档）=3) >= 3"
    rows_en = "Rows per Order ID (bands)=3) >= 3"
    for lang, general, single, rows_label in (
        ("zh", "这是普遍变化", "单点集中", rows_zh),
        ("en", "This is a general change", "Single point", rows_en),
    ):
        md = texts[f"md_{lang}"]
        html = _html_unescape(texts[f"html_{lang}"])
        conclusion = _section(md, "结论", "Conclusion")
        breakdown = _section(md, "拆解", "Breakdown")
        assert general in conclusion, conclusion
        assert "不硬造主因" in conclusion or "no main cause is invented" in conclusion, conclusion
        for block in _cut_blocks(breakdown):
            has_single = single in block
            has_general = ("普遍变化" in block) if lang == "zh" else ("general change" in block.lower())
            assert not (has_single and has_general), block
        html_conc = _html_section(texts[f"html_{lang}"], "结论", "Conclusion")
        html_break = _html_section(texts[f"html_{lang}"], "拆解", "Breakdown")
        assert general in html_conc, html_conc
        # HTML full report is converted from Markdown; the same cut must not mix both leads.
        html_plain_break = html_break
        if single in html_plain_break and (
            ("普遍变化" in html_plain_break) if lang == "zh" else ("general change" in html_plain_break.lower())
        ):
            # Allow the words to appear in different cuts, but not as a paired contradiction
            # on one cut. Split HTML breakdown on headings that start a cut.
            parts = html_plain_break.split("<h4>")
            for part in parts:
                has_single = single in part
                has_general = ("普遍变化" in part) if lang == "zh" else ("general change" in part.lower())
                assert not (has_single and has_general), part[:800]
        for title in (("为什么", "Who should act", "谁该做什么", "待你确认") if lang == "zh"
                      else ("Why", "Who should act", "Waiting for you")):
            if lang == "zh" and title == "Who should act":
                continue
            md_block = _section(md, title)
            html_block = _html_section(texts[f"html_{lang}"], title)
            for block in (md_block, html_block):
                assert "web" not in block, block
                assert rows_label not in block, block
                assert "渠道=web" not in block and "Channel=web" not in block, block


def test_structure_only_cut_complete_conclusion_and_skips_why_who(tmp_path):
    paths = _write_tables(tmp_path / "tables", {"orders": _multi_row_orders()})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en")
    props = _proposals(draft)
    amount_band = props["per_key_ratio"]["dimension"]
    out, _ = _confirm(ws, draft, dict(
        date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    W, state, texts = _run_cut(ws, out["first_run"], "amount", amount_band, tmp_path / "out")
    narr = state.get("narrative") or {}
    assert narr.get("general_change") is False, narr
    assert _main_dim(state) != amount_band

    zh_label = _dim_label(W, amount_band, "zh")
    en_label = _dim_label(W, amount_band, "en")
    zh_conc = _section(texts["md_zh"], "结论", "Conclusion")
    en_conc = _section(texts["md_en"], "结论", "Conclusion")
    assert zh_label in zh_conc, zh_conc
    assert en_label in en_conc, en_conc
    assert "自己的结构" in zh_conc, zh_conc
    assert "不是外部原因" in zh_conc or "不是原因" in zh_conc, zh_conc
    assert "own structure" in en_conc.lower(), en_conc
    assert "not an outside cause" in en_conc.lower() or "not a cause" in en_conc.lower(), en_conc
    assert "这是普遍变化" not in zh_conc
    assert "This is a general change" not in en_conc
    # Conclusion must be a finished sentence, not a leftover accounting fragment.
    assert zh_conc.strip().endswith("。") or NOTE_ZH in zh_conc
    assert "." in en_conc

    zh_why = _section(texts["md_zh"], "为什么", "Why")
    en_why = _section(texts["md_en"], "为什么", "Why")
    zh_who = _section(texts["md_zh"], "谁该做什么", "Who should act")
    en_who = _section(texts["md_en"], "谁该做什么", "Who should act")
    for block in (zh_why, zh_who):
        assert zh_label not in block, block
        assert amount_band not in block, block
    for block in (en_why, en_who):
        assert en_label not in block, block
        assert amount_band not in block, block
    # HTML full report embeds the markdown; the three-lines summary must not list the dim as a cause.
    assert zh_label not in texts["html_zh"].split("谁该做什么")[-1] or "自己的结构" in texts["html_zh"]
    _assert_note_once(texts, present=True)
    _assert_note_only_on_named_dim(texts, {"zh": zh_label, "en": en_label, "dim": amount_band})


def test_detail_positive_note_only_on_named_structure_line(tmp_path):
    orders, lines = _orders_and_lines(main_amount="amount", detail_amount=False)
    paths = _write_tables(tmp_path / "tables", {"orders": orders, "lines": lines})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en", main="orders")
    props = _proposals(draft)
    amount_band = props["detail_ratio"]["dimension"]
    out, _ = _confirm(ws, draft, dict(
        main_table="orders", date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    W, state, texts = _run_cut(ws, out["first_run"], out["first_run"]["metric"], amount_band, tmp_path / "out")
    zh_label = _dim_label(W, amount_band, "zh")
    en_label = _dim_label(W, amount_band, "en")
    _assert_note_once(texts, present=True)
    _assert_note_only_on_named_dim(texts, {"zh": zh_label, "en": en_label, "dim": amount_band})
    for md, note, ruled in (
        (texts["md_zh"], NOTE_ZH, "排除："),
        (texts["md_en"], NOTE_EN, "Ruled out:"),
    ):
        for line in md.splitlines():
            if line.startswith(ruled):
                assert note not in line, line
    for html, note, ruled in (
        (texts["html_zh"], NOTE_ZH, "排除："),
        (texts["html_en"], NOTE_EN, "Ruled out:"),
    ):
        for line in html.splitlines():
            if ruled in line:
                assert note not in line, line
    assert _main_dim(state) != amount_band

