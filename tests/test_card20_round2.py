"""Card 20, round 2: the field says what it covers, and the holes Judge found by breaking the code are closed.

Fictional neutral data only. Each test guards what it imports so it fails on its own assertion, never on collection.
Field (see date_evidence.py): rows_with_unparsed_date = {"total", "by_source": [...], "scope", "includes_blank_dates", "fact"}.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

FIELD = "rows_with_unparsed_date"
BASE = (dt.date(2026, 10, 1), dt.date(2026, 10, 7))
CUR = (dt.date(2026, 10, 8), dt.date(2026, 10, 14))
# channel is "a" for odd order numbers and "b" for even ones; o4 is on 10-02 (BASE), o22 is on 10-11 (CUR)
BAD_IN_B = {"o4": "null", "o22": "not-a-date"}


def _orders(bad: dict | None = None) -> pd.DataFrame:
    rows, i = [], 0
    for day in pd.date_range("2026-10-01", "2026-10-14"):
        for ch in ("a", "b"):
            i += 1
            rows.append({"order_id": f"o{i}", "order_date": day.strftime("%Y-%m-%d"), "channel": ch,
                         "revenue": 10.0 * i})
    df = pd.DataFrame(rows)
    for oid, word in (bad or {}).items():
        df.loc[df["order_id"] == oid, "order_date"] = word
    return df


def _ws(tmp_path, bad=None, df=None):
    from aib.workspace import Workspace
    df = _orders(bad) if df is None else df
    return Workspace(synth.workspace(tmp_path, df, dims=["channel"])), df


def _field(out, where="output"):
    assert isinstance(out, dict) and FIELD in out, f"{where} has no '{FIELD}'"
    return out[FIELD]


def _orders_entry(ev):
    es = [e for e in ev["by_source"] if e["source"] == "orders"]
    assert len(es) == 1, ev["by_source"]
    return es[0]


def _helper(ws):
    fn = getattr(ws, "rows_with_unparsed_date", None)
    assert fn is not None, "Workspace has no rows_with_unparsed_date()"
    return fn


# ---------- MUST FIX 1: the output says what the count covers ----------

def test_field_says_whole_table_and_that_blank_dates_are_counted(tmp_path):
    ws, _ = _ws(tmp_path, BAD_IN_B)
    ev = _helper(ws)(metrics=["revenue"])
    assert ev.get("scope") == "whole_table"
    assert ev.get("includes_blank_dates") is True
    fact = ev.get("fact")
    assert isinstance(fact, str) and "整表" in fact and "whole table" in fact
    assert "空白" in fact and "blank" in fact
    assert "每列" in fact and "per date column" in fact  # total adds up table x date column


def test_zero_count_also_says_what_it_covers(tmp_path):
    ws, _ = _ws(tmp_path)
    ev = _helper(ws)(metrics=["revenue"])
    assert ev["total"] == 0 and ev.get("scope") == "whole_table" and ev.get("includes_blank_dates") is True


def test_check_quality_says_the_count_is_the_whole_table_when_a_slice_is_asked_for(tmp_path):
    from aib import quality
    ws, _ = _ws(tmp_path, BAD_IN_B)
    for flt, in_slice in (({}, None), ({"channel": "a"}, 0), ({"channel": "b"}, 2)):
        out = quality.assess(ws, "revenue", BASE, CUR, flt, jump_lookback_weeks=1, top_rows=2)
        ev = _field(out, "quality.assess")
        e = _orders_entry(ev)
        assert ev["total"] == 2 and e["rows"] == 2, flt          # the whole table, whatever the slice
        assert ev.get("scope") == "whole_table", flt
        if in_slice is None:
            assert "rows_in_slice" not in e, flt                 # nothing was sliced
        else:
            assert e.get("rows_in_slice") == in_slice, flt       # the bad-date rows inside the slice


def test_check_quality_cli_gives_rows_in_slice_and_still_exits_0(tmp_path, capsys):
    from aib import cli
    ws, _ = _ws(tmp_path, BAD_IN_B)
    rc = cli.main(["check", "quality", "--workspace", str(ws.root), "--metric", "revenue",
                   "--base", BASE[0].isoformat(), BASE[1].isoformat(), "--current", CUR[0].isoformat(),
                   CUR[1].isoformat(), "--jump-lookback-weeks", "1", "--top-rows", "2", "--filters", '{"channel": "a"}'])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    ev = _field(out, "check quality")
    assert ev["total"] == 2 and _orders_entry(ev).get("rows_in_slice") == 0 and ev.get("scope") == "whole_table"


def test_every_entry_that_takes_a_slice_gives_rows_in_slice(tmp_path):
    from aib import explain, quality, residual, waterfall
    ws, _ = _ws(tmp_path, BAD_IN_B)
    outs = {
        "residual.compute": residual.compute(ws, "revenue", BASE, CUR, {"channel": "a"}),
        "cross_dimension_waterfall": waterfall.cross_dimension_waterfall(ws, "revenue", BASE, CUR, {"channel": "a"}, []),
        "quality.scope_facts": quality.scope_facts(ws, {"metric": "revenue", "current": CUR, "base": BASE, "cuts": [],
                                                        "filters": {"channel": "a"}}),
        "explain.external_checks": explain.external_checks(
            ws, explain.World(ws), {"id": "ev1", "start": "2026-10-09", "end": "2026-10-10", "entities": []},
            "revenue", BASE, CUR, {"channel": "a"}, 100.0),
    }
    wfs = waterfall.waterfalls_for_dimensions(ws, "revenue", BASE, CUR, {"channel": "a"}, ["channel"])
    assert len(wfs) == 1
    outs["waterfalls_for_dimensions"] = wfs[0]
    for name, out in outs.items():
        e = _orders_entry(_field(out, name))
        assert e["rows"] == 2 and e.get("rows_in_slice") == 0, name
    # the other slice: the bad dates are in it
    out = residual.compute(ws, "revenue", BASE, CUR, {"channel": "b"})
    assert _orders_entry(_field(out, "residual.compute")).get("rows_in_slice") == 2


def test_rows_in_slice_is_not_computed_rather_than_zero_when_the_slice_cannot_be_cut(tmp_path):
    ws, _ = _ws(tmp_path, BAD_IN_B)
    try:
        ev = _helper(ws)(metrics=["revenue"], filters={"no_such_dimension": "x"})
    except TypeError as exc:
        raise AssertionError(f"rows_with_unparsed_date() takes no filters: {exc}")
    e = _orders_entry(ev)
    assert e["rows"] == 2 and "rows_in_slice" in e and e["rows_in_slice"] is None


# ---------- MUST FIX 2: holes found by breaking the code ----------

def _two_date_columns(tmp_path):
    """orders has two date columns used by two measures; o3 is bad in both, o21 only in order_date, o8 only in ship_date."""
    from aib.workspace import Workspace
    df = _orders({"o3": "null", "o21": "not-a-date"})
    df["ship_date"] = (pd.to_datetime(_orders()["order_date"]) + pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")
    df.loc[df["order_id"] == "o3", "ship_date"] = "n/a"
    df.loc[df["order_id"] == "o8", "ship_date"] = "-"
    root = synth.workspace(tmp_path, df, dims=["channel"])
    project = yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8"))
    project["sources"]["orders"]["date_columns"] = ["order_date", "ship_date"]
    (root / "project.yaml").write_text(yaml.safe_dump(project), encoding="utf-8")
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["measures"]["shipped_m"] = {"source": "orders", "agg": "count_distinct", "column": "order_id",
                                      "date": "ship_date", "dimensions": ["channel"], "additive_over": ["channel"]}
    model["metrics"]["shipped"] = {"label": "Shipped", "measure": "shipped_m", "unit": "count"}
    (root / "model.yaml").write_text(yaml.safe_dump(model), encoding="utf-8")
    return Workspace(root), df


def test_a_second_date_column_of_the_same_table_is_counted_on_its_own(tmp_path):
    ws, df = _two_date_columns(tmp_path)
    ev = _helper(ws)(metrics=["revenue", "shipped"])
    got = {(e["source"], e["date_column"]): (e["rows"], e["of_rows"]) for e in ev["by_source"]}
    assert got == {("orders", "order_date"): (2, len(df)), ("orders", "ship_date"): (2, len(df))}
    assert len(ev["by_source"]) == 2
    # o3 is bad in both columns and is counted once per column, which the fact string says
    assert ev["total"] == 4 and "每列" in ev.get("fact", "") and "per date column" in ev.get("fact", "")


def _visits_workspace(tmp_path):
    """Orders (clean) and a visits table whose date has bad rows; orders = visits x orders_per_visit is an identity."""
    from aib.workspace import Workspace
    df = _orders()
    root = synth.workspace(tmp_path, df, dims=["channel"])
    pd.DataFrame({"visit_id": [f"v{i}" for i in range(1, 9)],
                  "visit_day": ["2026-10-08", "2026-10-09", "unknown", "2026-10-10", "", "2026-10-11", "2026-10-12", "2026-10-13"],
                  "channel": ["a", "b"] * 4}).to_csv(root / "data" / "visits.csv", index=False)
    project = yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8"))
    project["sources"]["visits"] = {"type": "csv", "path": "data/visits.csv", "date_columns": ["visit_day"]}
    (root / "project.yaml").write_text(yaml.safe_dump(project), encoding="utf-8")
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["measures"]["visits_m"] = {"source": "visits", "agg": "count_distinct", "column": "visit_id",
                                     "date": "visit_day", "dimensions": ["channel"], "additive_over": ["channel"]}
    model["metrics"]["visits"] = {"label": "Visits", "measure": "visits_m", "unit": "count"}
    model["metrics"]["order_rate"] = {"label": "Orders per visit", "kind": "ratio", "numerator": "orders",
                                      "denominator": "visits", "unit": "ratio"}
    model["identities"] = [{"id": "orders_by_visits", "left": "orders", "factors": ["visits", "order_rate"],
                            "operator": "multiply", "source": {"kind": "formula"}, "status": "confirmed"}]
    (root / "model.yaml").write_text(yaml.safe_dump(model), encoding="utf-8")
    return Workspace(root)


def test_validate_check_counts_the_tables_of_the_identity_factors_not_only_the_left_side(tmp_path):
    from aib import validate
    ws = _visits_workspace(tmp_path)
    rep = validate.check(ws, CUR)
    ev = _field(rep["evidence"], "validate.check evidence")
    got = {(e["source"], e["date_column"]): e["rows"] for e in ev["by_source"]}
    # the left side (orders) is clean; the bad dates are only in the table of a factor (visits)
    assert got.get(("visits", "visit_day")) == 2 and got.get(("orders", "order_date")) == 0
    assert ev["total"] == 2


def test_a_date_column_that_is_not_in_the_table_is_reported_as_missing_not_as_nothing(tmp_path):
    ws, df = _ws(tmp_path)
    ws.model["measures"]["revenue_m"]["date"] = "no_such_date"
    ev = _helper(ws)(metrics=["revenue"])
    assert len(ev["by_source"]) == 1
    e = ev["by_source"][0]
    assert (e["source"], e["date_column"]) == ("orders", "no_such_date")
    assert e["rows"] is None and e["status"] == "date_column_missing" and "列缺失" in e["note"]
    assert ev["total"] == 0


def test_a_date_column_that_was_not_read_as_dates_is_reported_not_counted_as_zero(tmp_path):
    ws, df = _ws(tmp_path)
    ext = ws.root / "external"
    ext.mkdir(exist_ok=True)
    pd.DataFrame({"date": ["2026-10-09", "null"], "temp": [1.0, 2.0]}).to_csv(ext / "weather.csv", index=False)
    project = yaml.safe_load((ws.root / "project.yaml").read_text(encoding="utf-8"))
    project["external"] = {"weather": {"type": "csv", "path": "external/weather.csv", "value": "temp"}}  # no date_columns
    (ws.root / "project.yaml").write_text(yaml.safe_dump(project), encoding="utf-8")
    from aib.workspace import Workspace
    ev = _helper(Workspace(ws.root))(external=["weather"])
    e = ev["by_source"][0]
    assert e["origin"] == "external" and e["rows"] is None and e["status"] == "date_column_not_read_as_dates"
    assert e["of_rows"] == 2 and ev["total"] == 0


# ---------- Suggestion 3: which values count as a bad date ----------

def _with_date_values(tmp_path, values: dict):
    df = _orders()
    for oid, word in values.items():
        df.loc[df["order_id"] == oid, "order_date"] = word
    return _ws(tmp_path, df=df)


def test_readable_dates_in_mixed_formats_do_not_count_as_bad(tmp_path):
    ws, df = _with_date_values(tmp_path, {"o1": "10/03/2026", "o2": "2026/10/04", "o3": "Oct 5 2026",
                                          "o4": "2026-10-06 12:00:00", "o5": "2026-10-07T08:00:00"})
    e = _orders_entry(_helper(ws)(metrics=["revenue"]))
    assert e["rows"] == 0 and e["of_rows"] == len(df)


@pytest.mark.parametrize("word", ["-", "未知", "#N/A", " ", "", "null", "N/A", "not-a-date", "NaT", "2026-13-45"])
def test_each_of_these_values_counts_as_a_date_that_cannot_be_used(tmp_path, word):
    ws, df = _with_date_values(tmp_path, {"o1": "2026-10-03", "o2": word})
    e = _orders_entry(_helper(ws)(metrics=["revenue"]))
    assert e["rows"] == 1 and e["of_rows"] == len(df)
