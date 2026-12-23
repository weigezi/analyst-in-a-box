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


# ---------- b) the unattended path adopts and registers it ----------


# ---------- c) run cuts it and the report names it ----------


# ---------- d) no pair, nothing new ----------

