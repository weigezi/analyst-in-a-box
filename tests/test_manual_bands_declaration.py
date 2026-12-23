"""A hand-written bands declaration in project.yaml (derive_columns, op bands) works on any numeric column: one E0 never
proposed, and the analysed measure's own column ("band by a metric, then decompose that same metric").

Every table is invented here (seed 41); nothing is read from outside tmp_path.
"""

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake, sources
from aib.run import run
from aib.validate import all_problems
from aib.workspace import Workspace

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

CUR, BASE = ["2026-03-18", "2026-03-31"], "pop"
UNITS = {"name": "units_band", "op": "bands", "columns": ["units_n"], "edges": [2, 4], "labels": ["few", "some", "many"]}
MONEY = {"name": "revenue_band", "op": "bands", "columns": ["revenue"], "edges": [60, 100, 150],
         "labels": ["1) < 60", "2) 60 - 100", "3) 100 - 150", "4) >= 150"]}


def _orders():
    df = synth.orders(seed=41, start="2026-01-01", end="2026-03-31", per_day=60,
                      effects=[{"where": {"channel": "a"}, "start": "2026-03-18", "price": 1.8}])
    df["units_n"] = np.random.default_rng(2).integers(1, 6, len(df)).astype(float)
    return df


def _declare(root, specs):
    """What a person does by hand: the declaration in project.yaml, the dimension in model.yaml and in each measure."""
    proj = yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8"))
    proj["sources"]["orders"]["derive_columns"] = [dict(s) for s in specs]
    (root / "project.yaml").write_text(yaml.safe_dump(proj, allow_unicode=True, sort_keys=False), encoding="utf-8")
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    for s in specs:
        model["dimensions"][s["name"]] = {"label": s["name"], "column": s["name"]}
        for m in model["measures"].values():
            m["dimensions"].append(s["name"])
    (root / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")


@pytest.fixture()
def hand(tmp_path):
    root = synth.workspace(tmp_path / "ws", _orders())
    _declare(root, [UNITS, MONEY])
    return root


# ---------- 1) a column E0 never proposed ----------



# ---------- 2) the measure's own column, end to end ----------





# ---------- 3) the declaration stays a plain declaration, and its columns trace back ----------

def _trace(specs, name, raw):
    """The raw columns a derived column comes from, following the columns of each declaration."""
    by = {s["name"]: s for s in specs}
    return {name} if name in raw else set().union(*[_trace(specs, c, raw) for c in by[name]["columns"]])


def test_the_declaration_keeps_name_op_columns_and_the_columns_trace_back_to_the_original(hand):
    chain = [{"name": "price_per_unit", "op": "div", "columns": ["revenue", "units_n"]},
             {"name": "price_band", "op": "bands", "columns": ["price_per_unit"], "edges": [20, 40, 80], "labels": ["w", "x", "y", "z"]}]
    _declare(hand, [UNITS, MONEY, *chain])
    proj = yaml.safe_load((hand / "project.yaml").read_text(encoding="utf-8"))
    specs = proj["sources"]["orders"]["derive_columns"]
    raw = set(pd.read_csv(hand / "data" / "orders.csv", nrows=1).columns)
    got = {s["name"]: s for s in specs}
    assert all({"name", "op", "columns"} <= set(s) for s in specs)
    assert got["revenue_band"] == {**MONEY} and got["revenue_band"]["columns"] == ["revenue"]
    assert "revenue" in raw and "units_n" in raw
    assert _trace(specs, "revenue_band", raw) == {"revenue"} and _trace(specs, "units_band", raw) == {"units_n"}
    assert _trace(specs, "price_band", raw) == {"revenue", "units_n"}
    W = Workspace(hand)
    f = W.sources.frame("orders")
    assert {"revenue_band", "units_band", "price_per_unit", "price_band"} <= set(f.columns)
    assert f.loc[f.revenue < 60, "revenue_band"].eq("1) < 60").all()
    assert all_problems(W) == []


# ---------- 4) bad declarations still stop with a message ----------

def _frame():
    return pd.DataFrame({"a": [1.0, 5.0, 9.0], "t": ["x", "y", "z"]})


@pytest.mark.parametrize("spec,word", [
    ({"name": "b", "op": "bands", "columns": ["t"], "edges": [2, 4], "labels": ["p", "q", "r"]}, "not a number"),
    ({"name": "b", "op": "bands", "columns": ["a"], "edges": [4, 2], "labels": ["p", "q", "r"]}, "increase"),
    ({"name": "b", "op": "bands", "columns": ["a"], "edges": [2, 4], "labels": ["p", "q"]}, "labels"),
    ({"name": "b", "op": "bands", "columns": ["a"], "edges": [2, 4], "labels": ["p", "p", "r"]}, "labels"),
    ({"name": "b", "op": "bands", "columns": ["nope"], "edges": [2, 4], "labels": ["p", "q", "r"]}, "nope"),
    ({"name": "a", "op": "bands", "columns": ["a"], "edges": [2, 4], "labels": ["p", "q", "r"]}, "already"),
    ({"name": "b", "op": "bands", "columns": ["a"], "edges": ["1e3", 4], "labels": ["p", "q", "r"]}, "1000"),
    ({"name": "b", "op": "bands", "columns": ["a"], "edges": [], "labels": ["p"]}, "edges"),
    ({"name": "b", "op": "bands", "columns": ["a", "a"], "edges": [2], "labels": ["p", "q"]}, "one column"),
])
def test_a_bad_declaration_stops_with_a_message(spec, word):
    with pytest.raises(ValueError, match=word):
        sources.clean(_frame(), derive_columns=[spec])


def test_a_bad_declaration_in_project_yaml_stops_the_load_not_the_run_later(hand):
    _declare(hand, [{"name": "bad_band", "op": "bands", "columns": ["channel"], "edges": [1], "labels": ["p", "q"]}])
    with pytest.raises(ValueError, match="not a number"):
        Workspace(hand).sources.frame("orders")


# ---------- 5) a source that is not a csv or excel file ----------

def test_a_sqlite_source_applies_the_same_declarations(tmp_path):
    con = sqlite3.connect(tmp_path / "t.db")
    pd.DataFrame({"d": ["2026-01-01"] * 4, "v": [1.0, 5.0, 9.0, 20.0]}).to_sql("t", con, index=False)
    con.close()
    spec = {"type": "sqlite", "path": "t.db", "table": "t",
            "derive_columns": [{"name": "v_band", "op": "bands", "columns": ["v"], "edges": [4, 10], "labels": ["a", "b", "c"]}]}
    f = sources.Sources({"t": spec}, tmp_path).frame("t")
    assert "v_band" in f.columns and f["v_band"].tolist() == ["a", "b", "b", "c"]
