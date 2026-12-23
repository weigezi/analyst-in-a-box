"""Card 3 round 7 (Judge notes on round 5).

R1  the shared paths helper finds again every path the older plain dot access found (by_month.01, a.k[usd]).
S-A missing_paths says whether a path is badly formed or the record lacks it.
S-C regress with no check to run prints one plain fact line; exit code unchanged.
S-D typical_change with 1 past change adds a plain fact.

Fictional data only.
"""
from __future__ import annotations

import datetime as dt
import json
import statistics
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, evolve, quality

try:  # on a commit without aib/paths.py the tests below fail one by one instead of the file failing to import
    from aib import paths
except ImportError:
    paths = None
from aib.workspace import Workspace


def _make_ws(tmp_path: Path, rows: list[dict], *, measure: dict | None = None, extra_world: dict | None = None) -> Workspace:
    pd.DataFrame(rows).to_csv(tmp_path / "sales.csv", index=False)
    (tmp_path / "project.yaml").write_text(yaml.safe_dump({
        "name": "fictional-shop", "lang": "en",
        "sources": {"sales": {"type": "csv", "path": "sales.csv", "date_columns": ["date"], "key": "order_id"}},
    }), encoding="utf-8")
    rev = measure or {"source": "sales", "date": "date", "column": "amount", "agg": "sum", "dimensions": ["region", "channel"]}
    (tmp_path / "model.yaml").write_text(yaml.safe_dump({
        "measures": {"rev": rev},
        "metrics": {"revenue": {"measure": "rev", "kind": "amount", "status": "confirmed"}},
        "dimensions": {"region": {"column": "region"}, "channel": {"column": "channel"}},
    }), encoding="utf-8")
    (tmp_path / "rules.yaml").write_text(yaml.safe_dump({"params": {}}), encoding="utf-8")
    world = {"entities": [], "mechanisms": [], "events": [], "actions": [], "findings": []}
    if extra_world:
        world.update(extra_world)
    (tmp_path / "world.yaml").write_text(yaml.safe_dump(world), encoding="utf-8")
    return Workspace(tmp_path)


def _one_row():
    return [{"order_id": "1", "date": "2026-03-01", "region": "North", "channel": "Online", "amount": 100.0}]


def _weekly_rows():
    """70 fictional days from 2025-12-29; each week is a bit bigger than the last, so past changes differ."""
    start = dt.date(2025, 12, 29)
    return [{"order_id": f"o{i}", "date": (start + dt.timedelta(days=i)).isoformat(), "region": "North",
             "channel": "Online", "amount": 100.0 + 5.0 * (i // 7) ** 2} for i in range(70)]


def _week(k):
    s = dt.date(2025, 12, 29) + dt.timedelta(days=7 * k)
    return (s, s + dt.timedelta(days=6))


def _assess(ws, pairs):
    return quality.assess(ws, "revenue", _week(7), _week(8), {}, pairs=pairs, jump_lookback_weeks=8, top_rows=5)


def _single_row_check(res):
    return next(c for c in res["checks"] if c["check"] == "no_single_row_dominates")



def _old_resolve(obj, path):
    """The access every path had before the shared helper (plain dot split), kept here as the reference."""
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return _GONE
    return cur


_GONE = object()

REC = {
    "by_month": {"01": 3, "02": 4, "10": 5},
    "twin": {"01": "zero-one", "1": "one"},
    "a": {"k[usd]": 3, "plain": 1, "x.y": 9},
    "cuts": [{"result": {"got": 5}}, {"result": {"got": 6}}],
    "l": [7, [8, 9]],
    "n": {"0": "zero", "none": None, "zero": 0, "empty": ""},
}


def _need_paths():
    assert paths is not None, "aib/paths.py is missing"


# ---------- R1: every path the old plain-dot access found is found again ----------

@pytest.mark.parametrize("path, expected", [
    ("by_month.01", 3), ("by_month.02", 4), ("by_month.10", 5), ("a.k[usd]", 3), ("a.plain", 1),
    ("cuts.0.result.got", 5), ("cuts.1.result.got", 6), ("l.1.0", 8), ("n.0", "zero"),
])
def test_old_plain_dot_forms_are_found_again(path, expected):
    _need_paths()
    assert paths.resolve(REC, path) == expected
    assert cli._resolve_path(REC, path) == expected


def test_every_path_the_old_access_found_gives_the_same_value_now():
    _need_paths()
    tried = [".".join(p) for p in [
        ("by_month", "01"), ("by_month", "10"), ("twin", "01"), ("twin", "1"), ("a", "k[usd]"), ("a", "plain"),
        ("cuts", "0", "result", "got"), ("cuts", "1"), ("l", "0"), ("l", "1", "1"), ("n", "0"), ("n", "none"),
        ("n", "zero"), ("n", "empty"), ("by_month",), ("cuts", "5"), ("cuts", "x"), ("a", "nope"), ("nope",),
    ]]
    found = 0
    for p in tried:
        old = _old_resolve(REC, p)
        if old is not _GONE:
            found += 1
            assert paths.resolve(REC, p) == old and paths.resolve(REC, p) is not paths.MISSING, p
    assert found >= 15


def test_a_key_written_with_a_leading_zero_is_not_read_as_the_key_without_it():
    _need_paths()
    assert paths.resolve(REC, "twin.01") == "zero-one"
    assert paths.resolve(REC, "twin.1") == "one"
    assert paths.resolve(REC, "twin[1]") == "one"
    assert paths.resolve(REC, "twin[01]") == "zero-one"


def test_a_list_still_takes_only_an_index_never_a_key_text():
    _need_paths()
    for p in ("l.x", "l['0']", "l.01x", "l.2"):
        assert paths.resolve(REC, p) is paths.MISSING, p
    assert paths.resolve(REC, "l.0") == 7 and paths.resolve(REC, "l[1][0]") == 8


def test_present_none_zero_and_empty_are_still_values():
    _need_paths()
    assert [paths.resolve(REC, f"n.{k}") for k in ("none", "zero", "empty")] == [None, 0, ""]


# ---------- the interface other code imports stays as it was ----------

def test_parse_still_returns_plain_str_and_int_steps_and_resolve_never_raises():
    _need_paths()
    assert paths.parse("cuts[0].result.got") == ["cuts", 0, "result", "got"]
    assert paths.parse("by_month.01") == ["by_month", 1]  # unchanged: values only; the written text is in parse_steps
    with pytest.raises(paths.PathError):
        paths.parse("cuts[")
    for p in ("", "cuts[", "a..b", "cuts[-1]", 'x["0'):
        assert paths.resolve(REC, p) is paths.MISSING
    for name in ("MISSING", "PathError", "parse", "resolve", "is_missing"):
        assert hasattr(paths, name)


def test_parse_steps_keeps_each_steps_own_text():
    _need_paths()
    st = paths.parse_steps("by_month.01.x[3]['k[usd]']")
    assert [(s.value, s.raw) for s in st] == [("by_month", "by_month"), (1, "01"), ("x", "x"), (3, "3"), ("k[usd]", "k[usd]")]


# ---------- suggestion 1: a bad path and a missing key are told apart ----------

def test_lookup_tells_a_badly_formed_path_from_a_key_the_record_lacks():
    _need_paths()
    assert paths.lookup(REC, "by_month.01") == (3, None)
    v, why = paths.lookup(REC, "cuts[5].result")
    assert v is paths.MISSING and why == "not_in_record"
    v, why = paths.lookup(REC, "cuts[x].result")
    assert v is paths.MISSING and why.startswith("malformed_path: ")


def test_note_from_finds_old_form_keys_and_gives_each_missing_path_a_reason(tmp_path, capsys):
    pd.DataFrame(_one_row()).to_csv(tmp_path / "sales.csv", index=False)
    (tmp_path / "world.yaml").write_text(yaml.safe_dump({"findings": []}), encoding="utf-8")
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    (run / "record.json").write_text(json.dumps(REC), encoding="utf-8")
    note_f = tmp_path / "n.yaml"
    note_f.write_text(yaml.safe_dump({"findings": [{"id": "n1", "numbers": {
        "month": "by_month.01", "usd": "a.k[usd]", "dot": "cuts.0.result.got", "bracket": "cuts[0].result.got",
        "absent": "cuts[7].result.got", "typo": "cuts[x].result.got"}}]}), encoding="utf-8")
    rc = cli.main(["note", "--workspace", str(tmp_path), "--from", str(run), "--file", str(note_f)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["ok"] is True
    by_key = {m["key"]: m for m in out["missing_paths"]}
    assert sorted(by_key) == ["absent", "typo"]
    assert by_key["absent"]["reason"] == "not_in_record"
    assert by_key["typo"]["reason"].startswith("malformed_path: ")


# ---------- suggestion 3: regress with nothing to run says so, exit code unchanged ----------

def test_regress_with_no_checks_prints_a_plain_fact_and_keeps_its_exit_code(tmp_path, capsys):
    _make_ws(tmp_path, _one_row())
    rc = cli.main(["regress", "--workspace", str(tmp_path)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["total"] == 0 and out["note"] == "checks: 0 / nothing ran"


def test_regress_with_a_check_has_no_such_note_and_a_failing_one_still_exits_1(tmp_path, capsys):
    _make_ws(tmp_path, _one_row())
    evolve.apply(tmp_path, {"type": "set_param", "name": "lookback", "value": 8, "quote": "use 8 weeks"})
    rc = cli.main(["regress", "--workspace", str(tmp_path)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["total"] == 1 and "note" not in out
    rules = yaml.safe_load((tmp_path / "rules.yaml").read_text(encoding="utf-8"))
    rules["params"]["lookback"]["value"] = 4
    (tmp_path / "rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    rc = cli.main(["regress", "--workspace", str(tmp_path)])
    assert rc == 1


# ---------- suggestion 4: one past change gets a plain fact ----------

def test_typical_change_with_one_past_change_adds_a_fact_and_with_two_does_not(tmp_path):
    ws = _make_ws(tmp_path, _weekly_rows())
    one = _single_row_check(_assess(ws, pairs=[(_week(6), _week(5))]))
    assert one["typical_change_fact"] == "only 1 past change was used, so the spread is 0.0"
    assert one["typical_change_periods_used"] == 1
    two = _single_row_check(_assess(ws, pairs=[(_week(6), _week(5)), (_week(5), _week(4))]))
    assert "typical_change_fact" not in two and two["typical_change_periods_used"] == 2
    zero = _single_row_check(_assess(ws, pairs=()))
    assert "typical_change_fact" not in zero
