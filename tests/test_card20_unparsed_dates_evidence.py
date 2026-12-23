"""Card 20: every command and engine entry that computes a metric over a date window says, in its output, how many
rows its window could not include because the row's date is not a readable date.

Evidence only: the field is numbers (a count per table and date column, and the total). It never blocks, never
changes a metric value, never changes an exit code. A count of 0 is shown as 0.

Field:  rows_with_unparsed_date = {"total": int,
                                   "by_source": [{"source", "date_column", "rows", "of_rows", "origin"}]}
        origin is "source" (a table of project.yaml sources) or "external" (project.yaml external).
        rows = rows of that table whose date column is not a date (NaT) after loading; of_rows = rows of the table;
        total = sum of rows over by_source.

Fictional neutral data only. Each test guards what it imports so it fails on its own assertion, never on collection.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

FIELD = "rows_with_unparsed_date"
BASE = (dt.date(2026, 10, 1), dt.date(2026, 10, 7))
CUR = (dt.date(2026, 10, 8), dt.date(2026, 10, 14))
BAD_BASE_ROW = 3     # order o3 is on 2026-10-02 (inside BASE) but its date is written "null"
BAD_CUR_ROW = 21     # order o21 is on 2026-10-11 (inside CUR) but its date is written "not-a-date"


def _orders(bad=True) -> pd.DataFrame:
    rows, i = [], 0
    for day in pd.date_range("2026-10-01", "2026-10-14"):
        for ch in ("a", "b"):
            i += 1
            rows.append({"order_id": f"o{i}", "order_date": day.strftime("%Y-%m-%d"), "channel": ch,
                         "revenue": 10.0 * i})
    df = pd.DataFrame(rows)
    if bad:
        df.loc[df["order_id"] == f"o{BAD_BASE_ROW}", "order_date"] = "null"
        df.loc[df["order_id"] == f"o{BAD_CUR_ROW}", "order_date"] = "not-a-date"
    return df


def _expected_revenue(df: pd.DataFrame, w) -> float:
    d = pd.to_datetime(df["order_date"], errors="coerce", format="%Y-%m-%d")
    inside = (d >= pd.Timestamp(w[0])) & (d <= pd.Timestamp(w[1]))
    return float(df.loc[inside, "revenue"].sum())


def _workspace(tmp_path, bad=True):
    from aib.workspace import Workspace
    df = _orders(bad)
    return Workspace(synth.workspace(tmp_path, df, dims=["channel"])), df


def _core(ev):
    """Round 2 added scope / includes_blank_dates / fact to the field; round 1 pins the numbers, so compare without them."""
    return {k: v for k, v in ev.items() if k not in ("scope", "includes_blank_dates", "fact")}


def _field(out, where="output"):
    assert isinstance(out, dict) and FIELD in out, f"{where} has no '{FIELD}' (keys: {sorted(out) if isinstance(out, dict) else type(out)})"
    return _core(out[FIELD])


def _entry(source, column, rows, of_rows, origin="source"):
    return {"source": source, "date_column": column, "rows": rows, "of_rows": of_rows, "origin": origin}


# ---------- the helper on the workspace ----------

def test_workspace_helper_counts_rows_per_table_and_date_column(tmp_path):
    ws, df = _workspace(tmp_path)
    fn = getattr(ws, "rows_with_unparsed_date", None)
    assert fn is not None, "Workspace has no rows_with_unparsed_date()"
    ev = _core(fn(metrics=["revenue"]))
    assert ev == {"total": 2, "by_source": [_entry("orders", "order_date", 2, len(df))]}


def test_workspace_helper_shows_zero_on_clean_data(tmp_path):
    ws, df = _workspace(tmp_path / "clean", bad=False)
    fn = getattr(ws, "rows_with_unparsed_date", None)
    assert fn is not None, "Workspace has no rows_with_unparsed_date()"
    assert _core(fn(metrics=["revenue"])) == {"total": 0, "by_source": [_entry("orders", "order_date", 0, len(df))]}


def test_workspace_helper_counts_each_table_and_column_once_across_metrics(tmp_path):
    ws, df = _workspace(tmp_path)
    fn = getattr(ws, "rows_with_unparsed_date", None)
    assert fn is not None, "Workspace has no rows_with_unparsed_date()"
    ev = _core(fn(metrics=["revenue", "orders", "aov"]))
    assert ev == {"total": 2, "by_source": [_entry("orders", "order_date", 2, len(df))]}


def _two_table_workspace(tmp_path):
    """Orders (2 bad dates) and a second table of visits with its own date column (1 bad date, 1 blank)."""
    from aib.workspace import Workspace
    df = _orders(True)
    root = synth.workspace(tmp_path, df, dims=["channel"])
    visits = pd.DataFrame({"visit_id": [f"v{i}" for i in range(1, 11)],
                           "visit_day": ["2026-10-01", "2026-10-02", "2026-10-08", "2026-10-09", "2026-10-10",
                                         "2026-10-11", "n/a", "2026-10-12", "", "2026-10-13"],
                           "channel": ["a", "b"] * 5})
    visits.to_csv(root / "data" / "visits.csv", index=False)
    project = yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8"))
    project["sources"]["visits"] = {"type": "csv", "path": "data/visits.csv", "date_columns": ["visit_day"]}
    (root / "project.yaml").write_text(yaml.safe_dump(project), encoding="utf-8")
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["measures"]["visits_m"] = {"source": "visits", "agg": "count_distinct", "column": "visit_id",
                                     "date": "visit_day", "dimensions": ["channel"], "additive_over": ["channel"]}
    model["metrics"]["visits"] = {"label": "Visits", "measure": "visits_m", "unit": "count"}
    model["metrics"]["order_rate"] = {"label": "Orders per visit", "kind": "ratio", "numerator": "orders",
                                      "denominator": "visits", "unit": "ratio"}
    (root / "model.yaml").write_text(yaml.safe_dump(model), encoding="utf-8")
    return Workspace(root), df


def test_a_ratio_over_two_tables_counts_each_table_and_column_and_adds_them_up(tmp_path):
    ws, df = _two_table_workspace(tmp_path)
    fn = getattr(ws, "rows_with_unparsed_date", None)
    assert fn is not None, "Workspace has no rows_with_unparsed_date()"
    ev = fn(metrics=["order_rate"])
    got = {(e["source"], e["date_column"]): (e["rows"], e["of_rows"]) for e in ev["by_source"]}
    # visits: "n/a" cannot be read and the empty cell has no date: neither can sit in a window
    assert got == {("orders", "order_date"): (2, len(df)), ("visits", "visit_day"): (2, 10)}
    assert ev["total"] == 4 and len(ev["by_source"]) == 2


# ---------- aib check quality (CLI) and quality.assess ----------

def _quality_args(ws_root):
    return ["check", "quality", "--workspace", str(ws_root), "--metric", "revenue",
            "--base", BASE[0].isoformat(), BASE[1].isoformat(), "--current", CUR[0].isoformat(), CUR[1].isoformat(),
            "--jump-lookback-weeks", "1", "--top-rows", "2"]


def test_check_quality_cli_reports_the_count_and_still_exits_0(tmp_path, capsys):
    from aib import cli
    ws, df = _workspace(tmp_path)
    rc = cli.main(_quality_args(ws.root))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert _field(out, "check quality") == {"total": 2, "by_source": [_entry("orders", "order_date", 2, len(df))]}


def test_check_quality_cli_shows_zero_on_clean_data(tmp_path, capsys):
    from aib import cli
    ws, df = _workspace(tmp_path / "clean", bad=False)
    rc = cli.main(_quality_args(ws.root))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert _field(out, "check quality") == {"total": 0, "by_source": [_entry("orders", "order_date", 0, len(df))]}


def test_quality_assess_counts_per_table_for_every_metric_it_uses(tmp_path):
    from aib import quality
    ws, df = _two_table_workspace(tmp_path)
    out = quality.assess(ws, "order_rate", BASE, CUR, {}, jump_lookback_weeks=1, top_rows=2)
    ev = _field(out, "quality.assess")
    got = {(e["source"], e["date_column"]): e["rows"] for e in ev["by_source"]}
    assert got == {("orders", "order_date"): 2, ("visits", "visit_day"): 2} and ev["total"] == 4


def test_quality_assess_leaves_the_numbers_it_already_gave_unchanged(tmp_path):
    from aib import quality
    ws, df = _workspace(tmp_path)
    out = quality.assess(ws, "revenue", BASE, CUR, {}, jump_lookback_weeks=1, top_rows=2)
    _field(out, "quality.assess")
    valid = df[~df["order_id"].isin([f"o{BAD_BASE_ROW}", f"o{BAD_CUR_ROW}"])]
    row_ratio = next(c for c in out["checks"] if c["check"] == "row_ratio")["sources"][0]
    # the rows counted in each window are the rows with a readable date, as before
    base_rows = int(((pd.to_datetime(valid["order_date"]) >= pd.Timestamp(BASE[0])) &
                     (pd.to_datetime(valid["order_date"]) <= pd.Timestamp(BASE[1]))).sum())
    cur_rows = int(((pd.to_datetime(valid["order_date"]) >= pd.Timestamp(CUR[0])) &
                    (pd.to_datetime(valid["order_date"]) <= pd.Timestamp(CUR[1]))).sum())
    assert (row_ratio["base_rows"], row_ratio["current_rows"]) == (base_rows, cur_rows) == (13, 13)


def test_quality_scope_facts_carries_the_count(tmp_path):
    from aib import quality
    ws, df = _workspace(tmp_path)
    facts = quality.scope_facts(ws, {"metric": "revenue", "current": CUR, "base": BASE, "cuts": []})
    assert _field(facts, "quality.scope_facts") == {"total": 2, "by_source": [_entry("orders", "order_date", 2, len(df))]}


# ---------- the metric value does not change ----------

def test_metric_value_is_over_the_readable_rows_only_and_is_not_changed_by_the_evidence(tmp_path):
    ws, df = _workspace(tmp_path)
    want_base, want_cur = _expected_revenue(df, BASE), _expected_revenue(df, CUR)
    before = (ws.total("revenue", BASE), ws.total("revenue", CUR))
    assert before == (want_base, want_cur)
    fn = getattr(ws, "rows_with_unparsed_date", None)
    assert fn is not None, "Workspace has no rows_with_unparsed_date()"
    fn(metrics=["revenue"])
    assert (ws.total("revenue", BASE), ws.total("revenue", CUR)) == before
    # the same value as a table that never had the two rows
    gone = df[~df["order_id"].isin([f"o{BAD_BASE_ROW}", f"o{BAD_CUR_ROW}"])].reset_index(drop=True)
    from aib.workspace import Workspace
    twin = Workspace(synth.workspace(tmp_path / "twin", gone, dims=["channel"]))
    assert (twin.total("revenue", BASE), twin.total("revenue", CUR)) == before
    assert before[0] != _expected_revenue(_orders(False), BASE)  # the two rows really were left out


def test_rows_with_a_bad_date_do_not_change_what_check_quality_counts_in_the_window(tmp_path):
    from aib import quality
    ws, df = _workspace(tmp_path)
    gone = df[~df["order_id"].isin([f"o{BAD_BASE_ROW}", f"o{BAD_CUR_ROW}"])].reset_index(drop=True)
    from aib.workspace import Workspace
    twin = Workspace(synth.workspace(tmp_path / "twin", gone, dims=["channel"]))
    a = quality.assess(ws, "revenue", BASE, CUR, {}, jump_lookback_weeks=1, top_rows=2)
    b = quality.assess(twin, "revenue", BASE, CUR, {}, jump_lookback_weeks=1, top_rows=2)
    _field(a, "quality.assess")
    strip = lambda o: {k: v for k, v in o.items() if k != FIELD}  # noqa: E731
    assert json.dumps(strip(a), sort_keys=True, default=str) == json.dumps(strip(b), sort_keys=True, default=str)
    assert a[FIELD]["total"] == 2 and b.get(FIELD, {}).get("total") == 0


# ---------- other entries that compute a metric over a window ----------

def test_validate_check_with_a_window_carries_the_count_in_evidence(tmp_path):
    from aib import validate
    ws, df = _workspace(tmp_path)
    rep = validate.check(ws, CUR)
    assert _field(rep["evidence"], "validate.check evidence") == {
        "total": 2, "by_source": [_entry("orders", "order_date", 2, len(df))]}
    assert "identities" in rep["evidence"]


def test_validate_check_without_a_window_computes_no_window_metric_and_adds_nothing(tmp_path):
    from aib import validate
    ws, df = _workspace(tmp_path)
    rep = validate.check(ws)
    assert "identities" not in rep["evidence"] and FIELD not in rep["evidence"]


def test_residual_compute_carries_the_count(tmp_path):
    from aib import residual
    ws, df = _workspace(tmp_path)
    out = residual.compute(ws, "revenue", BASE, CUR, {})
    assert _field(out, "residual.compute") == {"total": 2, "by_source": [_entry("orders", "order_date", 2, len(df))]}


def test_cross_dimension_waterfall_carries_the_count(tmp_path):
    from aib import waterfall
    ws, df = _workspace(tmp_path)
    out = waterfall.cross_dimension_waterfall(ws, "revenue", BASE, CUR, {}, [])
    assert _field(out, "cross_dimension_waterfall") == {"total": 2, "by_source": [_entry("orders", "order_date", 2, len(df))]}


def test_per_dimension_waterfalls_each_carry_the_count(tmp_path):
    from aib import waterfall
    ws, df = _workspace(tmp_path)
    out = waterfall.waterfalls_for_dimensions(ws, "revenue", BASE, CUR, {}, ["channel"])
    assert len(out) == 1
    assert _field(out[0], "waterfalls_for_dimensions[0]") == {
        "total": 2, "by_source": [_entry("orders", "order_date", 2, len(df))]}


def test_external_event_check_counts_the_metric_table_and_the_outside_table(tmp_path):
    from aib import explain
    ws, df = _workspace(tmp_path)
    ext = ws.root / "external"
    ext.mkdir(exist_ok=True)
    pd.DataFrame({"date": ["2026-10-09", "2026-10-10", "null", "2026-10-12"], "temp": [1.0, 2.0, 3.0, 4.0]}).to_csv(
        ext / "weather.csv", index=False)
    project = yaml.safe_load((ws.root / "project.yaml").read_text(encoding="utf-8"))
    project["external"] = {"weather": {"type": "csv", "path": "external/weather.csv", "date_columns": ["date"],
                                       "value": "temp"}}
    (ws.root / "project.yaml").write_text(yaml.safe_dump(project), encoding="utf-8")
    from aib.workspace import Workspace
    ws = Workspace(ws.root)
    event = {"id": "ev1", "start": "2026-10-09", "end": "2026-10-10", "entities": [],
             "evidence": {"source": "weather"}}
    out = explain.external_checks(ws, explain.World(ws), event, "revenue", BASE, CUR, {}, 100.0)
    ev = _field(out, "explain.external_checks")
    got = {(e["source"], e["date_column"], e["origin"]): (e["rows"], e["of_rows"]) for e in ev["by_source"]}
    assert got == {("orders", "order_date", "source"): (2, len(df)), ("weather", "date", "external"): (1, 4)}
    assert ev["total"] == 3


# ---------- aib regress (CLI) ----------

def _with_scope_case(ws, expect_window: bool):
    model = yaml.safe_load((ws.root / "model.yaml").read_text(encoding="utf-8"))
    model["scopes"] = {"a_only": {"include": {"channel": ["a"]}, "exclude": {}, "status": "confirmed"}}
    (ws.root / "model.yaml").write_text(yaml.safe_dump(model), encoding="utf-8")
    reg = ws.root / "regressions"
    reg.mkdir(exist_ok=True)
    if expect_window:
        expect = [{"scope_resolves_to_same_rows": {"id": "a_only", "metric": "revenue", "include": {"channel": ["a"]},
                                                   "exclude": {}, "current": list(map(str, CUR)),
                                                   "base": list(map(str, BASE))}}]
    else:
        expect = [{"param": "nothing_here", "equals": None}]
    (reg / "case1.yaml").write_text(yaml.safe_dump({"id": "case1", "expect": expect}), encoding="utf-8")


def test_regress_cli_counts_the_table_a_window_expectation_reads_and_keeps_its_exit_code(tmp_path, capsys):
    from aib import cli
    ws, df = _workspace(tmp_path)
    _with_scope_case(ws, expect_window=True)
    rc = cli.main(["regress", "--workspace", str(ws.root)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["passed"] == 1 and out["total"] == 1
    assert _field(out, "regress") == {"total": 2, "by_source": [_entry("orders", "order_date", 2, len(df))]}


def test_regress_cli_shows_zero_when_no_expectation_reads_a_window(tmp_path, capsys):
    from aib import cli
    ws, df = _workspace(tmp_path)
    _with_scope_case(ws, expect_window=False)
    rc = cli.main(["regress", "--workspace", str(ws.root)])
    out = json.loads(capsys.readouterr().out)
    assert _field(out, "regress") == {"total": 0, "by_source": []}
    assert out["total"] == 1 and rc == 0
