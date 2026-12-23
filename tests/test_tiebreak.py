"""The order a person gave their dimensions in decides ties between equally good cuts, and a blank value reads as blank."""

import sys
from pathlib import Path

import pytest
import yaml

from aib import intake, search
from aib.run import run
from aib.validate import all_problems
from aib.workspace import Workspace

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

CUR = ["2026-10-19", "2026-10-25"]
SAID = {"kind": "user", "date": "2026-11-04", "note": "order of the user's selection"}


def _proposed(order):
    return {"revenue": {"order": order, "mode": "drill", "source": SAID, "status": "proposed"}}


def _scored(monkeypatch, scores):
    """Every candidate cut gets the score given for its dimension (default 0.0); everything else is computed."""
    real = search.candidate

    def fake(ws, metric, dim, base, cur, filters):
        c = real(ws, metric, dim, base, cur, filters)
        if "error" not in c:
            c["score"] = scores.get(dim, 0.0)
        return c
    monkeypatch.setattr(search, "candidate", fake)


def _first_cut(ws, extra=None):
    rec = run(ws, {"metric": "revenue", "current": CUR, "base": "pop", **(extra or {})}, write=False)
    return rec["cuts"][0]["dimension"]


@pytest.fixture(scope="module")
def df():
    return synth.orders(seed=11, start="2026-06-01", per_day=60)


def _ws(tmp_path, df, priorities):
    root = synth.workspace(tmp_path, df, priorities=priorities)
    ws = Workspace(root)
    assert all_problems(ws) == []
    return ws


# ---------- item 1: intake keeps the order the person gave ----------

def test_intake_writes_the_order_the_user_chose_as_a_proposed_priority(tmp_path, df):
    tables = tmp_path / "t"
    tables.mkdir()
    df.to_csv(tables / "orders.csv", index=False)
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    answers = {"main_table": "orders", "date_column": "order_date", "measure_columns": ["revenue"],
               "measure_roles": {"revenue": "amount"}, "order_id": "order_id", "template": "orders",
               "north_star": "revenue", "dimensions": ["region", "customer_type", "channel"],
               "single_point_share": 0.5, "reversal_column": "none"}
    intake.confirm(ws, answers)
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    pr = model["priorities"]["revenue"]
    assert pr["order"] == ["region", "customer_type", "channel"]       # not alphabetical
    assert pr["status"] == "proposed"
    assert all_problems(Workspace(ws)) == []


# ---------- item 2: when nothing moved, the user's order picks the first cut ----------

DIP = [{"where": {"region": "x"}, "start": "2026-10-19", "end": "2026-10-25", "orders": 0.5}]
ORDER = ["region", "customer_type", "channel"]


@pytest.fixture(scope="module")
def dip_df():
    return synth.orders(seed=11, start="2026-06-01", per_day=60, effects=DIP)


def _record(ws):
    return run(ws, {"metric": "revenue", "current": CUR, "base": "pop"}, write=False)


def _rule(rec):
    return next(n["first_cut"]["rule"] for n in rec["notes"] if "first_cut" in n)



















def test_the_blank_label_changes_no_number_or_group(tmp_path, df):
    from aib.ops import additive
    from aib.workspace import window
    d2 = df.copy()
    d2["channel"] = d2["channel"].replace({"c": "NULL"})
    ws = _ws(tmp_path, d2, _proposed(["channel", "region"]))
    cur = window("2026-10-19", "2026-10-25")
    base = window("2026-10-12", "2026-10-18")
    r = additive.decompose(ws.segments("revenue", "channel", base, cur))
    keys = {x["key"] for x in r["segments"]}
    assert keys == {"a", "b", "NULL"}
    assert r["closed"] is True
