"""Card 3 round 8 (Judge notes on rounds 6 and 7).

A   a path step with a leading zero (by_month.01) matches only its own text on a mapping, never the key without the zero.
B   known gap, ruled 12-23 (A+B): a chosen denominator still counts as a confirmation. The counterexamples below are
    strict xfail until the fix lands via card 4 (采集与口径); then the markers come off and they must pass.
C1  regress puts "nothing ran" first and counts what did not run.   C2/C7 note --from says out loud that paths were not found.
C3  cli._resolve_path is gone.   C4 a literal key "b[0]" and a list "b": the list item wins.
C5  evolve.apply does not write an expectation with a window it cannot read.

Fictional data only.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli, evolve, paths
from aib.workspace import Workspace

SEED = 20261223


def _make_ws(tmp_path: Path, rows: list[dict]) -> Workspace:
    pd.DataFrame(rows).to_csv(tmp_path / "sales.csv", index=False)
    (tmp_path / "project.yaml").write_text(yaml.safe_dump({
        "name": "fictional-shop", "lang": "en",
        "sources": {"sales": {"type": "csv", "path": "sales.csv", "date_columns": ["date"], "key": "order_id"}},
    }), encoding="utf-8")
    (tmp_path / "model.yaml").write_text(yaml.safe_dump({
        "measures": {"rev": {"source": "sales", "date": "date", "column": "amount", "agg": "sum", "dimensions": ["region", "channel"]}},
        "metrics": {"revenue": {"measure": "rev", "kind": "amount", "status": "confirmed"}},
        "dimensions": {"region": {"column": "region"}, "channel": {"column": "channel"}},
    }), encoding="utf-8")
    (tmp_path / "rules.yaml").write_text(yaml.safe_dump({"params": {}}), encoding="utf-8")
    (tmp_path / "world.yaml").write_text(yaml.safe_dump(
        {"entities": [], "mechanisms": [], "events": [], "actions": [], "findings": []}), encoding="utf-8")
    return Workspace(tmp_path)


def _rows():
    days = [("2026-03-0%d" % d) for d in range(1, 8)] + [("2026-03-1%d" % d) for d in range(0, 5)]
    return [{"order_id": f"o{i}", "date": dt, "region": "North", "channel": "Online", "amount": 10.0 + i}
            for i, dt in enumerate(days)]


def _case(result):
    return yaml.safe_load(Path(result["regression"]).read_text(encoding="utf-8"))


def _cli_json(argv, capsys):
    rc = cli.main(argv)
    return rc, json.loads(capsys.readouterr().out)


# ======================= A. a leading zero is matched only as written on a mapping =======================

def test_a_record_with_only_the_key_1_does_not_answer_by_month_01():
    rec = {"by_month": {"1": "one"}}
    assert paths.resolve(rec, "by_month.01") is paths.MISSING
    assert paths.resolve(rec, "by_month[01]") is paths.MISSING
    assert paths.lookup(rec, "by_month.01")[1] == "not_in_record"
    assert paths.resolve(rec, "by_month.1") == "one" and paths.resolve(rec, "by_month[1]") == "one"


def test_a_record_with_only_the_key_01_answers_01_and_not_1():
    rec = {"by_month": {"01": "zero-one"}}
    assert paths.resolve(rec, "by_month.01") == "zero-one" and paths.resolve(rec, "by_month[01]") == "zero-one"
    assert paths.resolve(rec, "by_month.1") is paths.MISSING


def test_both_keys_each_answer_only_their_own_text():
    rec = {"m": {"01": "zero-one", "1": "one", "007": "bond", "7": "seven"}}
    assert [paths.resolve(rec, p) for p in ("m.01", "m.1", "m.007", "m.7")] == ["zero-one", "one", "bond", "seven"]
    assert paths.resolve({"m": {"7": "seven"}}, "m.007") is paths.MISSING


def test_a_plain_number_step_still_finds_a_mapping_with_an_int_key():
    assert paths.resolve({"m": {1: "int-key"}}, "m.1") == "int-key"
    assert paths.resolve({"m": {1: "int-key"}}, "m.01") is paths.MISSING


def test_on_a_list_a_leading_zero_step_is_still_the_index():
    rec = {"l": ["a", "b", "c"]}
    assert paths.resolve(rec, "l.01") == "b" and paths.resolve(rec, "l[01]") == "b" and paths.resolve(rec, "l.1") == "b"
    assert paths.resolve(rec, "l.03") is paths.MISSING


def test_a_literal_key_with_brackets_loses_to_the_list_it_looks_like():
    both = {"b": ["list-0", "list-1"], "b[0]": "literal"}
    assert paths.resolve(both, "b[0]") == "list-0"
    assert paths.resolve({"b[0]": "literal"}, "b[0]") == "literal"  # no list "b": the literal key is found (plain form)
    assert paths.resolve(both, 'b["[0]"]') is paths.MISSING


def _rand_value(rng, depth, keys):
    if depth == 0 or rng.random() < 0.25:
        return rng.choice([0, 1, None, "", "x", 3.5, True])
    if rng.random() < 0.3:
        return [_rand_value(rng, depth - 1, keys) for _ in range(rng.randint(0, 3))]
    return {k: _rand_value(rng, depth - 1, keys) for k in rng.sample(keys, rng.randint(1, min(4, len(keys))))}


def _all_paths(rec, rng, pool_extra):
    """Every dot path that really exists in rec, plus mutations (a leading zero added or removed, a wrong key)."""
    out = []

    def walk(o, pre):
        if isinstance(o, dict):
            for k, v in o.items():
                out.append(pre + [str(k)])
                walk(v, pre + [str(k)])
        elif isinstance(o, list):
            for i, v in enumerate(o):
                out.append(pre + [str(i)])
                walk(v, pre + [str(i)])
    walk(rec, [])
    muts = []
    for p in out:
        muts.append(p)
        q = list(p)
        j = rng.randrange(len(q))
        q[j] = rng.choice([q[j], "0" + q[j] if q[j].isdigit() else q[j], q[j].lstrip("0") or "0", rng.choice(pool_extra)])
        muts.append(q)
    return [".".join(m) for m in muts]


def _old(obj, path):
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return paths.MISSING
    return cur


def test_random_records_anything_the_old_dot_split_found_the_new_helper_finds_with_the_same_value():
    rng = random.Random(SEED)
    keys = ["a", "b", "0", "1", "01", "007", "7", "10", "x y", "k"]
    cases = found_old = 0
    for _ in range(600):
        rec = _rand_value(rng, 4, keys)
        for p in _all_paths(rec, rng, keys):
            cases += 1
            old = _old(rec, p)
            new = paths.resolve(rec, p)
            if old is not paths.MISSING:
                found_old += 1
                assert new is not paths.MISSING and new == old and type(new) is type(old), (SEED, rec, p)
    assert cases >= 3000 and found_old >= 1500, (cases, found_old)


def test_random_records_with_bracket_looking_keys_the_old_path_is_still_found_and_a_different_value_is_only_a_list_collision():
    rng = random.Random(SEED + 1)
    keys = ["a", "b", "b[0]", "k[usd]", "0", "01", "x.y"]
    cases = found_old = differ = 0
    for _ in range(600):
        rec = _rand_value(rng, 4, keys)
        for p in _all_paths(rec, rng, keys):
            cases += 1
            old = _old(rec, p)
            if old is paths.MISSING:
                continue
            found_old += 1
            new = paths.resolve(rec, p)
            assert new is not paths.MISSING, (SEED + 1, rec, p)
            if not (new == old and type(new) is type(old)):
                differ += 1
                assert "[" in p, (SEED + 1, rec, p)  # only a bracket step can read a list item instead of a literal key
    assert cases >= 3000 and found_old >= 1000, (cases, found_old, differ)


# ======================= B. known gap (ruled 12-23, A+B): a chosen denominator is not a confirmation =======================

_GAP = pytest.mark.xfail(strict=True, reason=(
    "known gap since 1baaaf1: apply_metric_definition treats a chosen denominator as a confirmation, so a 'no' (or any "
    "other answer) plus a denominator is recorded as confirmed. Ruled 12-23 (A+B): the fix lands via card 4 from 采集与口径 "
    "(metric_def.py:202-204 belongs to 采集与口径). Remove this marker after card 4 is integrated."))


def _ratio_ws(tmp_path):
    ws = _make_ws(tmp_path, _rows())
    model = yaml.safe_load((tmp_path / "model.yaml").read_text(encoding="utf-8"))
    model["metrics"]["heads"] = {"measure": "rev", "kind": "amount", "unit": "count", "role": "quantity", "status": "confirmed"}
    model["metrics"]["rate_x"] = {"kind": "ratio", "numerator": "revenue", "denominator": "heads", "unit": "currency",
                                  "source": {"kind": "formula"}, "status": "proposed"}
    (tmp_path / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return ws


def _confirm(tmp_path, answers, **extra):
    """Run confirm_metric; returns (result or None when it refused with an error, the stored status)."""
    _ratio_ws(tmp_path)
    try:
        r = evolve.apply(tmp_path, {"type": "confirm_metric", "metric": "rate_x", "quote": "my words", **extra, "answers": answers})
    except ValueError:  # a refusal is a way of not confirming
        r = None
    status = yaml.safe_load((tmp_path / "model.yaml").read_text(encoding="utf-8"))["metrics"]["rate_x"]["status"]
    return r, status


def _assert_not_confirmed(tmp_path, answers, **extra):
    r, status = _confirm(tmp_path, answers, **extra)
    assert status != "confirmed", "the metric was recorded as confirmed"
    if r is not None:
        assert {"status_of": "rate_x", "equals": "confirmed"} not in _case(r)["expect"]


@_GAP
def test_gap_answer_no_in_chinese_plus_a_top_level_denominator_is_not_confirmed(tmp_path):
    _assert_not_confirmed(tmp_path, {"metric:rate_x:confirm_formula": "\u5426"}, denominator="heads")


@_GAP
def test_gap_answer_no_plus_denominator_is_not_confirmed(tmp_path):
    _assert_not_confirmed(tmp_path, {"metric:rate_x:confirm_formula": "no", "metric:rate_x:denominator": "heads"})
    # (also written with the denominator beside the answers, as a caller may pass it)


@_GAP
def test_gap_answer_no_with_the_denominator_beside_the_answers_is_not_confirmed(tmp_path):
    _assert_not_confirmed(tmp_path, {"metric:rate_x:confirm_formula": "no"}, denominator="heads")


@_GAP
def test_gap_an_unrelated_answer_plus_a_denominator_is_not_confirmed(tmp_path):
    _assert_not_confirmed(tmp_path, {"foo": "bar"}, denominator="heads")


@_GAP
@pytest.mark.parametrize("value", [0, [], "\u200b"], ids=["zero", "empty_list", "zero_width_space"])
def test_gap_an_answer_that_says_nothing_plus_a_denominator_is_not_confirmed(tmp_path, value):
    _assert_not_confirmed(tmp_path, {"metric:rate_x:confirm_formula": value}, denominator="heads")


@_GAP
def test_gap_a_denominator_answer_alone_with_no_confirm_answer_is_not_confirmed(tmp_path):
    _assert_not_confirmed(tmp_path, {"metric:rate_x:denominator": "heads"})


def test_a_top_level_denominator_with_no_answers_at_all_is_not_confirmed_today(tmp_path):
    """Guard (green now and after the fix): nothing from a human, nothing confirmed, nothing applied."""
    _ratio_ws(tmp_path)
    r = evolve.apply(tmp_path, {"type": "confirm_metric", "metric": "rate_x", "quote": "q", "denominator": "heads"})
    assert r["metric_confirmed"] is False
    assert yaml.safe_load((tmp_path / "model.yaml").read_text(encoding="utf-8"))["metrics"]["rate_x"]["status"] == "proposed"


# ======================= C1. regress: nothing ran first, and a count of what did not run =======================

def test_regress_with_only_pending_items_says_nothing_ran_first_and_exits_0(tmp_path, capsys):
    _make_ws(tmp_path, _rows())
    evolve.apply(tmp_path, {"type": "add_action", "quote": "check north", "entry": {"claim": {"en": "Check north"}}})
    rc, out = _cli_json(["regress", "--workspace", str(tmp_path)], capsys)
    assert rc == 0
    assert list(out)[0] == "nothing_ran" and out["nothing_ran"] is True
    assert out["passed"] == 0 and out["total"] == 0 and out["did_not_run"] == 1 and "1" in out["did_not_run_note"]
    assert "\u6ca1\u8dd1" in out["did_not_run_note"]


def test_regress_with_no_checks_at_all_says_nothing_ran_and_keeps_its_note_and_exit_code(tmp_path, capsys):
    _make_ws(tmp_path, _rows())
    rc, out = _cli_json(["regress", "--workspace", str(tmp_path)], capsys)
    assert rc == 0 and list(out)[0] == "nothing_ran" and out["nothing_ran"] is True
    assert out["note"] == "checks: 0 / nothing ran" and out["did_not_run"] == 0 and "did_not_run_note" not in out


def test_regress_mixed_one_check_one_pending_says_how_many_did_not_run_and_exits_0(tmp_path, capsys):
    _make_ws(tmp_path, _rows())
    evolve.apply(tmp_path, {"type": "set_param", "name": "lookback", "value": 8, "quote": "use 8 weeks"})
    evolve.apply(tmp_path, {"type": "add_action", "quote": "check north", "entry": {"claim": {"en": "Check north"}}})
    rc, out = _cli_json(["regress", "--workspace", str(tmp_path)], capsys)
    assert rc == 0 and out["nothing_ran"] is False
    assert out["passed"] == 1 and out["total"] == 1 and out["did_not_run"] == 1 and "1" in out["did_not_run_note"]
    keys = list(out)
    assert keys.index("did_not_run") < keys.index("rows") and keys.index("passed") < keys.index("rows")
    assert out["pending_checks"] == 1


def test_regress_with_a_failing_check_still_exits_1_and_nothing_ran_is_false(tmp_path, capsys):
    _make_ws(tmp_path, _rows())
    evolve.apply(tmp_path, {"type": "set_param", "name": "lookback", "value": 8, "quote": "use 8 weeks"})
    rules = yaml.safe_load((tmp_path / "rules.yaml").read_text(encoding="utf-8"))
    rules["params"]["lookback"]["value"] = 4
    (tmp_path / "rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    rc, out = _cli_json(["regress", "--workspace", str(tmp_path)], capsys)
    assert rc == 1 and out["nothing_ran"] is False and out["passed"] == 0 and out["total"] == 1


# ======================= C2 + C7. note --from says out loud that paths were not found =======================

def _note_run(tmp_path, numbers, record):
    pd.DataFrame(_rows()).to_csv(tmp_path / "sales.csv", index=False)
    (tmp_path / "world.yaml").write_text(yaml.safe_dump({"findings": []}), encoding="utf-8")
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    (run / "record.json").write_text(json.dumps(record), encoding="utf-8")
    f = tmp_path / "n.yaml"
    f.write_text(yaml.safe_dump({"findings": [{"id": "n1", "numbers": numbers}]}), encoding="utf-8")
    return ["note", "--workspace", str(tmp_path), "--from", str(run), "--file", str(f)]


def test_note_from_with_a_path_not_in_the_record_puts_a_warning_first_and_names_the_misspelling_possibility(tmp_path, capsys):
    argv = _note_run(tmp_path, {"good": "cuts[0].got", "typo": "cuts[0].gott", "bad": "cuts[x].got"}, {"cuts": [{"got": 5}]})
    rc, out = _cli_json(argv, capsys)
    assert rc == 0 and out["ok"] is True and out["stored"] == 1  # the notes are still stored, as before
    assert list(out)[:2] == ["ok", "warning"]
    w = out["warning"]
    assert "2" in w and "typo" in w and "bad" in w and "good" not in w
    assert "misspelled" in w and "\u952e\u540d\u62fc\u9519" in w
    assert sorted(m["key"] for m in out["missing_paths"]) == ["bad", "typo"]


def test_note_from_with_every_path_found_has_no_warning(tmp_path, capsys):
    argv = _note_run(tmp_path, {"good": "cuts[0].got"}, {"cuts": [{"got": 5}]})
    rc, out = _cli_json(argv, capsys)
    assert rc == 0 and "warning" not in out and out["missing_paths"] == []


# ======================= C3. cli._resolve_path is gone =======================

def test_cli_has_no_resolve_path_function_left():
    assert not hasattr(cli, "_resolve_path")


# ======================= C5. a window that is not a [start, end] pair is not written as a regression =======================

@pytest.mark.parametrize("cur, base", [
    ("2026-03-08..2026-03-12", ["2026-03-01", "2026-03-07"]),
    (["2026-03-08", "2026-03-12"], {"start": "2026-03-01", "end": "2026-03-07"}),
    (["2026-03-08"], ["2026-03-01", "2026-03-07"]),
    (["2026-03-08", "not a date"], ["2026-03-01", "2026-03-07"]),
], ids=["string", "dict_base", "one_item", "bad_date"])
def test_apply_with_a_window_that_is_not_a_date_pair_goes_to_pending_and_regress_does_not_crash(tmp_path, cur, base):
    _make_ws(tmp_path, _rows())
    r = evolve.apply(tmp_path, {"type": "add_scope", "quote": "north only",
                                "entry": {"id": "s_north", "include": {"region": "North"}},
                                "run": {"metric": "revenue", "current": cur, "base": base}})
    assert _case(r)["expect"] == []
    assert len(r["pending_checks"]) == 1
    p = r["pending_checks"][0]
    assert p["status"] != "needs_check_method" and "window" in p["why"] and "[start, end]" in p["why"]
    assert evolve.regress(tmp_path) == []


def test_apply_with_two_date_pairs_still_writes_the_scope_check_and_it_passes(tmp_path):
    _make_ws(tmp_path, _rows())
    r = evolve.apply(tmp_path, {"type": "add_scope", "quote": "north only",
                                "entry": {"id": "s_north", "include": {"region": "North"}},
                                "run": {"metric": "revenue", "current": ["2026-03-08", "2026-03-12"],
                                        "base": ["2026-03-01", "2026-03-07"]}})
    assert len(_case(r)["expect"]) == 1 and r["pending_checks"] == []
    assert [x["pass"] for x in evolve.regress(tmp_path)] == [True]


def test_regress_on_an_old_case_file_with_a_string_window_reports_not_run_instead_of_crashing(tmp_path, capsys):
    _make_ws(tmp_path, _rows())
    (tmp_path / "regressions").mkdir()
    spec = {"id": "s_north", "metric": "revenue", "include": {"region": "North"}, "exclude": {},
            "current": "2026-03-08..2026-03-12", "base": ["2026-03-01", "2026-03-07"]}
    sc = yaml.safe_load((tmp_path / "model.yaml").read_text(encoding="utf-8"))
    sc["scopes"] = {"s_north": {"include": {"region": "North"}, "exclude": {}, "status": "confirmed"}}
    (tmp_path / "model.yaml").write_text(yaml.safe_dump(sc), encoding="utf-8")
    (tmp_path / "regressions" / "old.yaml").write_text(yaml.safe_dump(
        {"id": "old", "expect": [{"scope_resolves_to_same_rows": spec}]}), encoding="utf-8")
    rc, out = _cli_json(["regress", "--workspace", str(tmp_path)], capsys)
    assert rc == 1 and out["rows"][0]["status"] == "not_run" and "[start, end]" in out["rows"][0]["detail"]
