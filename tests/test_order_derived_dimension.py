"""Order-level derived dimensions: at intake (E0) the per-unit value of each row (an amount-like column divided by a
quantity-like column, found by shape, never by name) is proposed in bands, adopted when nobody answers, registered as an
ordinary dimension, cut by run and named in the report.

Every table is invented here (seed 11); nothing is read from outside tmp_path. The column names are neutral on purpose.
"""

import json

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake, sources
from aib.run import run
from aib.workspace import Workspace


def _orders(seed=11, start="2025-05-01", end="2026-06-28", per_day=30, names=("dt", "grp_c", "qty_a", "amt_b")):
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    n_per = rng.poisson(per_day, len(days))
    d = np.repeat(days, n_per)
    n = len(d)
    grp = rng.choice(["u", "v", "w"], n, p=[0.5, 0.3, 0.2])
    qty = rng.choice([1, 2, 3, 4, 5, 6], n, p=[0.3, 0.3, 0.2, 0.1, 0.06, 0.04])
    unit = rng.lognormal(np.log(np.where(grp == "u", 80.0, np.where(grp == "v", 120.0, 60.0))), 0.45, n)
    late = d >= pd.Timestamp(end) - pd.Timedelta(days=13)
    unit = np.where(late & (unit > 150), unit * 1.6, unit)          # the expensive-per-unit rows grow at the end
    f = pd.DataFrame({names[0]: d.strftime("%Y-%m-%d"), names[1]: grp, names[2]: qty, names[3]: (unit * qty).round(2)})
    f.insert(0, "ref_k", [f"r{i}" for i in range(n)])
    return f


def _init(tmp_path, frame, name="sales.csv"):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    frame.to_csv(folder / name, index=False)
    return intake.init([folder / name], tmp_path / "ws", lang="en")


def _q(d, qid):
    return next((q for q in d["questions"] if q["id"] == qid), None)


def _unattended(d, date, dims, measures, roles, order_id="ref_k", skip=()):
    """Answers the way an unattended run gives them: every suggested answer accepted in bulk, plus the questions that
    have no suggestion (date, order id, numbers, dimensions). `skip` leaves a question out altogether."""
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] not in skip:
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(date_column=date, order_id=order_id, template="orders", measure_columns=list(measures),
               measure_roles=dict(roles), dimensions=list(dims), single_point_share=0.5)
    ans["_via"] = via
    return ans


def _confirm(tmp_path, d, **kw):
    ans = _unattended(d, "dt", ["grp_c"], ["amt_b", "qty_a"], {"amt_b": "amount", "qty_a": "quantity"}, **kw)
    return intake.confirm(tmp_path / "ws", ans), ans


def _intake_json(tmp_path):
    return json.loads((tmp_path / "ws" / "intake.json").read_text(encoding="utf-8"))


def _band_spec(tmp_path):
    proj = yaml.safe_load((tmp_path / "ws" / "project.yaml").read_text(encoding="utf-8"))
    specs = [s for src in proj["sources"].values() for s in src.get("derive_columns") or []]
    return next((s for s in specs if s.get("op") == "bands"), None), specs


# ---------- the loader ----------

def _attempt(fn):
    try:
        return fn()
    except ValueError as exc:
        return exc


def test_the_loader_divides_with_a_blank_where_the_denominator_cannot_divide_and_bands_with_literal_edges():
    f = pd.DataFrame({"a": [10.0, 30.0, 5.0, np.nan, 80.0], "b": [2, 3, 0, 1, 2]})
    out = _attempt(lambda: sources.clean(f.copy(), derive_columns=[
        {"name": "r", "op": "div", "columns": ["a", "b"]},
        {"name": "rb", "op": "bands", "columns": ["r"], "edges": [6, 20], "labels": ["lo", "mid", "hi"]}]))
    assert not isinstance(out, Exception), out
    assert out["r"].tolist()[:2] == [5.0, 10.0] and out["r"].isna().tolist() == [False, False, True, True, False]
    assert out["rb"].tolist() == ["lo", "mid", None, None, "hi"]
    bad = _attempt(lambda: sources.clean(f.copy(), derive_columns=[
        {"name": "rb", "op": "bands", "columns": ["a"], "edges": [20, 6], "labels": ["x", "y", "z"]}]))
    assert isinstance(bad, ValueError) and "increase" in str(bad)


# ---------- a) E0 proposes, with its arithmetic written down ----------

def test_intake_proposes_a_banded_per_unit_dimension_from_shape_with_numerator_denominator_and_edges(tmp_path):
    d = _init(tmp_path, _orders())
    q = _q(d, "derived_dimensions")
    assert q is not None, [x["id"] for x in d["questions"]]
    p = q["proposal"]
    assert (p["numerator"], p["denominator"]) == ("amt_b", "qty_a")
    assert q["suggested"] == "adopt" and 3 <= len(p["labels"]) <= 5 and len(p["edges"]) == len(p["labels"]) - 1
    assert p["edges"] == sorted(p["edges"]) and all(n > 0 for n in p["rows_per_band"].values())
    assert sum(p["rows_per_band"].values()) == p["rows"]
    assert p["edges_from"]["en"] and p["edges_from"]["zh"]


def test_the_proposal_follows_shape_not_names(tmp_path):
    # neutral words for the columns, and the quantity placed after the amount: still found by shape
    frame = _orders(names=("日期", "组别", "列甲", "列乙"))[["ref_k", "日期", "组别", "列乙", "列甲"]]
    d = _init(tmp_path, frame)
    q = _q(d, "derived_dimensions")
    assert q is not None
    assert (q["proposal"]["numerator"], q["proposal"]["denominator"]) == ("列乙", "列甲")


# ---------- b) the unattended path adopts and registers it ----------

@pytest.mark.parametrize("skip", [(), ("derived_dimensions",)])
def test_unattended_answers_register_the_bands_as_a_dimension_and_write_how_they_were_made(tmp_path, skip):
    d = _init(tmp_path, _orders())
    _confirm(tmp_path, d, skip=skip)
    W = Workspace(tmp_path / "ws")
    band, specs = _band_spec(tmp_path)
    assert band is not None, specs
    name = band["name"]
    assert name in W.dimensions and set(W.dimensions[name]) == {"label", "column"}
    assert name not in W.metrics and all(m.get("column") != name for m in W.measures.values())
    assert any(name in m.get("dimensions", []) for m in W.measures.values())
    assert [s["op"] for s in specs][-2:] == ["div", "bands"] and band["about"]["numerator"] == "amt_b"
    assert band["about"]["denominator"] == "qty_a" and band["about"]["edges_from"]
    rec = _intake_json(tmp_path)["confirmed"].get("derived_dimensions") or []
    assert rec and rec[0]["adopted"] and rec[0]["dimension"] == name
    assert rec[0]["via"] == ("suggested_default" if skip else "answer")
    assert rec[0]["edges"] == band["edges"] and sum(rec[0]["rows_per_band_kept"].values()) > 0
    vals = W.sources.frame("sales")[name].dropna().unique()
    assert set(vals) <= set(band["labels"]) and len(vals) == len(band["labels"])


def test_answering_none_leaves_the_derived_dimension_out(tmp_path):
    d = _init(tmp_path, _orders())
    assert _q(d, "derived_dimensions") is not None
    ans = _unattended(d, "dt", ["grp_c"], ["amt_b", "qty_a"], {"amt_b": "amount", "qty_a": "quantity"})
    ans["derived_dimensions"] = "none"
    intake.confirm(tmp_path / "ws", ans)
    assert set(Workspace(tmp_path / "ws").dimensions) == {"grp_c"}
    assert _band_spec(tmp_path)[0] is None


# ---------- c) run cuts it and the report names it ----------

def test_run_cuts_the_derived_dimension_and_the_report_names_it(tmp_path):
    d = _init(tmp_path, _orders())
    out, _ = _confirm(tmp_path, d)
    band, _ = _band_spec(tmp_path)
    assert band is not None
    name = band["name"]
    W = Workspace(tmp_path / "ws")
    assert name in W.dimensions
    import datetime as dt
    from aib.ops import additive
    from aib.workspace import window
    fr = out["first_run"]
    cur = window(*fr["current"])
    base = (cur[0] - dt.timedelta(days=364), cur[1] - dt.timedelta(days=364)) if fr["base"] == "yoy" else (cur[0] - dt.timedelta(days=(cur[1] - cur[0]).days + 1), cur[0] - dt.timedelta(days=1))
    res = additive.decompose(W.segments(fr["metric"], name, base, cur))
    assert res["closed"] is True and res["segments"]
    keys = {seg["key"] for seg in res["segments"]}
    assert any(lb in keys for lb in band["labels"]), keys
    assert W.dimensions[name]["label"]["en"]


# ---------- d) no pair, nothing new ----------

def test_a_table_without_a_quantity_and_an_amount_proposes_nothing_new(tmp_path):
    f = _orders().drop(columns=["qty_a"])
    d = _init(tmp_path, f)
    assert _q(d, "derived_dimensions") is None
    ans = _unattended(d, "dt", ["grp_c"], ["amt_b"], {"amt_b": "amount"})
    intake.confirm(tmp_path / "ws", ans)
    assert set(Workspace(tmp_path / "ws").dimensions) == {"grp_c"}
    assert _band_spec(tmp_path)[1] == []
    assert "derived_dimensions" not in _intake_json(tmp_path)["confirmed"]
