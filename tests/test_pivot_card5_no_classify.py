"""Card 5: scripts return numbers and evidence; they do not classify, intercept, or silently rewrite.

Every table and document here is invented. No real company names, columns, or figures.
"""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import draft, intake, sources


# --------------------------------------------------------------------------- helpers

def _write_csv(path: Path, rows: list[dict]) -> Path:
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _shop_rows():
    return [
        {"shop_id": 1, "sold_on": "2025-01-01", "region": "north", "金额": 12.5, "ad_clicks": 3, "visits": 10, "orders": 20},
        {"shop_id": 2, "sold_on": "2025-01-02", "region": "south", "金额": 8.0, "ad_clicks": 1, "visits": 4, "orders": 2},
        {"shop_id": 1, "sold_on": "2025-01-03", "region": "north", "金额": 9.5, "ad_clicks": 2, "visits": 6, "orders": 3},
    ]


def _minimal_world(ws: Path) -> None:
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "world.yaml").write_text(
        yaml.dump({"entities": [{"id": "region:north", "type": "region", "key": "north"}],
                   "relations": [], "mechanisms": [], "events": [], "actions": []},
                  allow_unicode=True),
        encoding="utf-8",
    )


# --------------------------------------------------------------------------- sources: div keeps negative denominators

def test_div_negative_denominator_keeps_the_quotient():
    df = pd.DataFrame({"num": [20.0, 9.0, 4.0], "den": [-5.0, 0.0, 2.0]})
    out = sources.apply_derived_columns(df.copy(), [{"name": "ratio", "op": "div", "columns": ["num", "den"]}])
    assert out["ratio"].iloc[0] == pytest.approx(-4.0)
    assert pd.isna(out["ratio"].iloc[1])
    assert out["ratio"].iloc[2] == pytest.approx(2.0)


def test_div_zero_denominator_stays_blank_and_reports_counts():
    df = pd.DataFrame({"num": [20.0, 9.0, 4.0, 1.0], "den": [-5.0, 0.0, 2.0, None]})
    out = sources.apply_derived_columns(df.copy(), [{"name": "ratio", "op": "div", "columns": ["num", "den"]}])
    stats = sources.div_denominator_evidence(df["num"], df["den"])
    assert stats["zero_denominator_rows"] == 1
    assert stats["negative_denominator_rows"] == 1
    assert stats["null_denominator_rows"] == 1
    assert out["ratio"].iloc[0] == pytest.approx(-4.0)
    assert pd.isna(out["ratio"].iloc[1])      # zero denominator: no number to give
    assert out["ratio"].iloc[2] == pytest.approx(2.0)
    assert pd.isna(out["ratio"].iloc[3])      # empty denominator: no number to give
    assert not out["ratio"].isin([float("inf"), float("-inf")]).any()


def test_div_positive_denominator_still_divides():
    df = pd.DataFrame({"num": [10.0, 8.0], "den": [2.0, 4.0]})
    out = sources.apply_derived_columns(df.copy(), [{"name": "ratio", "op": "div", "columns": ["num", "den"]}])
    assert out["ratio"].tolist() == pytest.approx([5.0, 2.0])
    stats = sources.div_denominator_evidence(df["num"], df["den"])
    assert stats["zero_denominator_rows"] == 0
    assert stats["negative_denominator_rows"] == 0


def test_add_op_sums_any_number_of_columns():
    df = pd.DataFrame({"a": [1.0, 2.0, None], "b": [3.0, 4.0, 5.0], "c": [5.0, 6.0, 7.0]})
    out = sources.apply_derived_columns(df.copy(), [{"name": "total", "op": "add", "columns": ["a", "b", "c"]}])
    assert out["total"].iloc[:2].tolist() == pytest.approx([9.0, 12.0])
    assert pd.isna(out["total"].iloc[2])      # a blank in any column gives a blank, as for two columns


def test_add_op_still_sums_two_columns():
    df = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})
    out = sources.apply_derived_columns(df.copy(), [{"name": "total", "op": "add", "columns": ["a", "b"]}])
    assert out["total"].tolist() == pytest.approx([4.0, 6.0])


# --------------------------------------------------------------------------- sources: currency stays text

def test_clean_does_not_silently_convert_currency_text():
    df = pd.DataFrame({"paid": ["$1,025.00", "$8.50", "$3.00"]})
    out = sources.clean(df.copy())
    assert list(out["paid"]) == ["$1,025.00", "$8.50", "$3.00"]
    assert out["paid"].dtype == object or str(out["paid"].dtype) in ("string", "str")


def test_currency_evidence_reports_symbols_and_unparsed_samples():
    df = pd.DataFrame({"paid": ["$1,025.00", "n/a", "¥3"]})
    ev = sources.currency_column_evidence(df)
    col = next(x for x in ev if x["column"] == "paid")
    assert col["symbol_rows"] >= 2
    assert col["unparsed_rows"] >= 1
    assert any("n/a" in str(s) for s in col["unparsed_samples"])


def test_clean_leaves_plain_numbers_alone():
    df = pd.DataFrame({"qty": [1, 2, 3], "note": ["a", "b", "c"]})
    out = sources.clean(df.copy())
    assert out["qty"].tolist() == [1, 2, 3]
    assert list(out["note"]) == ["a", "b", "c"]


def test_currency_evidence_on_plain_text_has_zero_symbol_rows():
    df = pd.DataFrame({"note": ["alpha", "beta"]})
    ev = sources.currency_column_evidence(df)
    col = next(x for x in ev if x["column"] == "note")
    assert col["symbol_rows"] == 0
    assert col["unparsed_rows"] == 0


# --------------------------------------------------------------------------- sources: dirty dates

def test_one_dirty_date_does_not_fail_the_whole_table(tmp_path):
    _write_csv(tmp_path / "dirty_dates.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2},
        {"shop_id": 2, "sold_on": "not-a-date", "qty": 3},
        {"shop_id": 3, "sold_on": "2025-01-03", "qty": 4},
    ])
    src = sources.Sources({"shop": {"type": "csv", "path": "dirty_dates.csv", "date_columns": ["sold_on"]}}, tmp_path)
    df = src.frame("shop")
    assert len(df) == 3
    assert int(df["sold_on"].isna().sum()) == 1          # the dirty cell is blank; the other rows keep their dates
    assert df["sold_on"].iloc[0] == pd.Timestamp("2025-01-01")
    ev = src.date_parse_evidence("shop")["sold_on"]
    assert ev["unparsed_count"] == 1
    assert any("not-a-date" in str(s) for s in ev["unparsed_samples"])


def test_several_dirty_dates_are_counted_and_sampled(tmp_path):
    _write_csv(tmp_path / "dirty_dates.csv", [
        {"shop_id": 1, "sold_on": "nope", "qty": 1},
        {"shop_id": 2, "sold_on": "also-bad", "qty": 1},
        {"shop_id": 3, "sold_on": "2025-01-03", "qty": 1},
    ])
    src = sources.Sources({"shop": {"type": "csv", "path": "dirty_dates.csv", "date_columns": ["sold_on"]}}, tmp_path)
    df = src.frame("shop")
    assert len(df) == 3
    ev = src.date_parse_evidence("shop")["sold_on"]
    assert ev["unparsed_count"] == 2
    samples = " ".join(str(s) for s in ev["unparsed_samples"])
    assert "nope" in samples and "also-bad" in samples


def test_clean_iso_dates_load_with_zero_dirty_count(tmp_path):
    _write_csv(tmp_path / "shop.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 3},
    ])
    src = sources.Sources({"shop": {"type": "csv", "path": "shop.csv", "date_columns": ["sold_on"]}}, tmp_path)
    df = src.frame("shop")
    assert len(df) == 2
    assert pd.api.types.is_datetime64_any_dtype(df["sold_on"])
    ev = src.date_parse_evidence("shop")["sold_on"]
    assert ev["unparsed_count"] == 0
    assert ev["unparsed_samples"] == []


# --------------------------------------------------------------------------- sources: join evidence, no intercept

def test_join_duplicate_right_keys_does_not_raise(tmp_path):
    _write_csv(tmp_path / "shop.csv", [
        {"shop_id": 1, "qty": 2},
        {"shop_id": 2, "qty": 3},
    ])
    _write_csv(tmp_path / "dup_dim.csv", [
        {"shop_id": 1, "tag": "a"},
        {"shop_id": 1, "tag": "b"},
        {"shop_id": 2, "tag": "c"},
    ])
    specs = {
        "shop": {"type": "csv", "path": "shop.csv"},
        "dup_dim": {"type": "csv", "path": "dup_dim.csv"},
        "joined": {"type": "join", "base": "shop",
                   "joins": [{"source": "dup_dim", "on": {"shop_id": "shop_id"}, "columns": ["tag"]}]},
    }
    src = sources.Sources(specs, tmp_path)
    df = src.frame("joined")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 3                                  # the repeat is not hidden: the row count shows it
    ev = src.join_evidence("joined")
    assert ev["right_duplicate_key_count"] == 1
    assert ev["right_duplicate_row_count"] == 2
    assert ev["rows_before"] == 2 and ev["rows_after"] == 3


def test_join_same_name_column_does_not_raise(tmp_path):
    _write_csv(tmp_path / "shop.csv", [
        {"shop_id": 1, "region": "north", "qty": 2},
        {"shop_id": 2, "region": "south", "qty": 3},
    ])
    _write_csv(tmp_path / "clash_dim.csv", [
        {"shop_id": 1, "region": "east"},
        {"shop_id": 2, "region": "west"},
    ])
    specs = {
        "shop": {"type": "csv", "path": "shop.csv"},
        "clash_dim": {"type": "csv", "path": "clash_dim.csv"},
        "joined": {"type": "join", "base": "shop",
                   "joins": [{"source": "clash_dim", "on": {"shop_id": "shop_id"}, "columns": ["region"]}]},
    }
    src = sources.Sources(specs, tmp_path)
    df = src.frame("joined")
    assert isinstance(df, pd.DataFrame)
    assert list(df["region"]) == ["north", "south"]       # the main table's own column is not overwritten
    assert sorted(df["region_clash_dim"]) == ["east", "west"]  # the incoming one is kept under a new name
    ev = src.join_evidence("joined")
    assert ev["clash_columns"] == ["region"]
    assert ev["renamed_columns"] == {"region": "region_clash_dim"}
    assert ev["rows_before"] == 2 and ev["rows_after"] == 2


def test_join_unique_keys_without_clash_still_returns_a_frame(tmp_path):
    _write_csv(tmp_path / "shop.csv", [
        {"shop_id": 1, "qty": 2},
        {"shop_id": 2, "qty": 3},
    ])
    _write_csv(tmp_path / "dim.csv", [
        {"shop_id": 1, "tag": "a"},
        {"shop_id": 2, "tag": "b"},
    ])
    specs = {
        "shop": {"type": "csv", "path": "shop.csv"},
        "dim": {"type": "csv", "path": "dim.csv"},
        "joined": {"type": "join", "base": "shop",
                   "joins": [{"source": "dim", "on": {"shop_id": "shop_id"}, "columns": ["tag"]}]},
    }
    src = sources.Sources(specs, tmp_path)
    df = src.frame("joined")
    assert len(df) == 2 and list(df["tag"]) == ["a", "b"]
    ev = src.join_evidence("joined")
    assert ev["right_duplicate_key_count"] == 0
    assert ev["clash_columns"] == []
    assert ev["rows_before"] == ev["rows_after"] == 2


# --------------------------------------------------------------------------- draft: no classification lists

def test_draft_has_no_fixed_role_list():
    assert not hasattr(draft, "ROLES")


def test_draft_has_no_identifier_or_measure_classifiers():
    assert not hasattr(draft, "is_identifier")
    assert not hasattr(draft, "classify_measure")
    assert not hasattr(draft, "composite_dates")
    assert not hasattr(draft, "MAX_DIM_VALUES")
    assert not hasattr(draft, "ISO_DATE")


def test_draft_has_no_visit_or_click_stems():
    assert not hasattr(draft, "_VISIT_STEMS")
    assert not hasattr(draft, "_CLICK_STEMS")
    assert not hasattr(draft, "classify_visits_column_name")
    assert not hasattr(draft, "resolve_conversion_denominator")
    assert not hasattr(draft, "conversion_denominator_question")
    assert not hasattr(draft, "visits_column_total")
    assert not hasattr(draft, "numerator_order_total")
    assert not hasattr(draft, "_ratio_grain_check")
    assert not hasattr(draft, "TEMPLATES")
    assert not hasattr(draft, "with_count")
    assert not hasattr(draft, "count_basis")
    assert not hasattr(draft, "measure_columns")


def test_profile_returns_objective_column_facts_only():
    df = pd.DataFrame({"金额": [1.5, None, 3.0], "region": ["n", "s", "n"]})
    prof = draft.profile(df)
    assert prof["rows"] == 3
    assert prof["duplicate_rows"] == 0
    by = {c["name"]: c for c in prof["columns"]}
    assert set(by["金额"]) >= {"name", "raw_dtype", "non_null_count", "null_count", "distinct_count",
                               "min", "max", "sample_values"}
    assert by["金额"]["null_count"] == 1
    assert by["金额"]["non_null_count"] == 2
    assert by["region"]["distinct_count"] == 2
    assert "shape" not in by["金额"]
    assert "kind" not in by["金额"]


def test_profile_counts_fully_duplicate_rows():
    df = pd.DataFrame({"a": [1, 1, 2], "b": ["x", "x", "y"]})
    prof = draft.profile(df)
    assert prof["rows"] == 3
    assert prof["duplicate_rows"] == 1


def test_non_english_amount_column_is_not_forced_into_a_role():
    df = pd.DataFrame({"金额": [10.0, 20.0, 15.0], "sold_on": ["2025-01-01", "2025-01-02", "2025-01-03"]})
    prof = draft.profile(df)
    col = next(c for c in prof["columns"] if c["name"] == "金额")
    blob = json.dumps(col, ensure_ascii=False)
    for banned in ("amount", "profit", "cost", "quantity", "visits", "records", "additive", "identifier"):
        assert banned not in blob
    facts = intake._table_facts("shop", "shop.csv", df)
    blob = json.dumps(facts, ensure_ascii=False, default=str)
    for banned in ("amount", "profit", "suggested_kind", "id_columns", "grain"):
        assert banned not in blob


def test_ad_clicks_column_is_not_classified_by_word_stem():
    df = pd.DataFrame({"ad_clicks": [3, 1, 2], "sold_on": ["2025-01-01", "2025-01-02", "2025-01-03"]})
    prof = draft.profile(df)
    col = next(c for c in prof["columns"] if c["name"] == "ad_clicks")
    assert set(col) == {"name", "raw_dtype", "non_null_count", "null_count", "distinct_count", "min", "max", "sample_values"}
    assert col["min"] == 1 and col["max"] == 3
    facts = intake._table_facts("ads", "ads.csv", df)
    assert "ad_clicks" in json.dumps(facts, default=str)
    assert not hasattr(draft, "classify_visits_column_name")


def test_belongs_to_candidates_still_lists_pairs_without_choosing():
    df = pd.DataFrame({"city": ["s", "h", "b", "s"], "region": ["e", "e", "n", "e"]})
    found = draft.belongs_to_candidates(df, ["city", "region"])
    assert found == [{"child": "city", "parent": "region", "pairs": 3}]
    assert all("suggested" not in row and "chosen" not in row for row in found)


def test_built_model_carries_no_auto_ratio_no_proposed_and_no_status_reason():
    specs = [
        {"column": "orders", "role": "my own label", "source": "data", "date": "sold_on", "dimensions": []},
        {"column": "visits", "role": "another label", "source": "data", "date": "sold_on", "dimensions": []},
    ]
    id_spec = {"column": "shop_id", "source": "data", "date": "sold_on", "dimensions": []}
    measures, metrics = draft.build_metrics(specs, id_spec, {"kind": "user"})
    assert set(metrics) >= {"orders", "visits", "id_count"}
    blob = json.dumps(metrics)
    assert "proposed" not in blob
    assert "status_reason" not in blob
    assert all(m.get("kind") != "ratio" for m in metrics.values())
    assert metrics["orders"]["role"] == "my own label"     # the caller's own words, not checked against a list


# --------------------------------------------------------------------------- draft.confirm: no intercept

def _draft_ws(tmp_path, rows, lang="en"):
    data = tmp_path / "shop.csv"
    pd.DataFrame(rows).to_csv(data, index=False)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang=lang)
    return ws


def test_conversion_rate_above_100_percent_is_not_intercepted(tmp_path):
    ws = _draft_ws(tmp_path, [
        {"sold_on": "2025-01-01", "visits": 10, "orders": 20, "shop_id": 1},
        {"sold_on": "2025-01-02", "visits": 4, "orders": 2, "shop_id": 2},
    ])
    answers = {"date_column": "sold_on", "role:visits": "visits", "role:orders": "quantity",
               "order_id": "shop_id", "dimensions": []}
    out = draft.confirm(ws, answers)                      # visits total (14) is below orders total (22): no stop
    assert set(out["metrics"]) >= {"visits", "orders"}
    d = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    assert not [q for q in d["questions"] if "conversion" in q["id"]]
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "conversion" not in model["metrics"]            # no formula is applied for the caller


def test_draft_confirm_missing_date_scan_does_not_raise_for_unscanned_dates(tmp_path):
    ws = _draft_ws(tmp_path, [
        {"sold_on": "2025/01/01", "qty": 2},
        {"sold_on": "2025/01/02", "qty": 3},
    ])
    # Slash dates are not ISO; confirm must not block because a scan found no date column.
    out = draft.confirm(ws, {"date_column": "sold_on", "dimensions": []})
    assert isinstance(out, dict)


def test_draft_confirm_missing_role_answers_does_not_raise(tmp_path):
    ws = _draft_ws(tmp_path, [
        {"sold_on": "2025-01-01", "qty": 2, "金额": 5.0},
        {"sold_on": "2025-01-02", "qty": 3, "金额": 6.0},
    ])
    out = draft.confirm(ws, {"date_column": "sold_on", "dimensions": []})
    assert isinstance(out, dict)
    assert out["metrics"] == []                           # nothing was named as a measure: nothing is invented
    out2 = draft.confirm(ws, {"date_column": "sold_on", "dimensions": [], "role:金额": "revenue"})
    assert out2["metrics"] == ["金额"]


def test_draft_confirm_without_date_column_names_the_missing_answer(tmp_path):
    ws = _draft_ws(tmp_path, [{"sold_on": "2025-01-01", "qty": 2}])
    with pytest.raises(ValueError) as e:
        draft.confirm(ws, {"dimensions": []})
    assert "date_column" in str(e.value)


def test_draft_confirm_missing_workspace_names_the_missing_item(tmp_path):
    with pytest.raises((FileNotFoundError, ValueError, KeyError)) as e:
        draft.confirm(tmp_path / "no_such_ws", {})
    msg = str(e.value).lower()
    assert "draft" in msg or "workspace" in msg or "no_such_ws" in msg


def test_build_metrics_does_not_auto_apply_formula_templates():
    specs = [{"column": "qty", "role": "quantity", "source": "data", "date": "sold_on", "dimensions": []}]
    id_spec = {"column": "shop_id", "source": "data", "date": "sold_on", "dimensions": []}
    measures, metrics = draft.build_metrics(specs, id_spec, {"kind": "user"})
    assert "per_id" not in metrics
    assert "conversion" not in metrics
    assert all(m.get("status") != "proposed" for m in metrics.values())
    assert "unit" not in metrics["qty"]                   # the unit is the caller's to name; it is not read off a label
    measures2, metrics2 = draft.build_metrics(
        [{**specs[0], "unit": "count"}], id_spec, {"kind": "user"})
    assert metrics2["qty"]["unit"] == "count"


def test_confirm_does_not_drop_high_cardinality_dimension_entities(tmp_path):
    rows = [{"sold_on": "2025-01-01", "sku": f"s{i}", "qty": 1} for i in range(60)]
    ws = _draft_ws(tmp_path, rows)
    draft.confirm(ws, {"date_column": "sold_on", "dimensions": ["sku"]})
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    sku_ents = [e for e in world["entities"] if e.get("dimension") == "sku"]
    assert len(sku_ents) == 60


def test_bulk_accept_does_not_downgrade_relation_status(tmp_path):
    rows = [
        {"sold_on": "2025-01-01", "city": "s", "region": "e", "qty": 1},
        {"sold_on": "2025-01-02", "city": "h", "region": "e", "qty": 1},
        {"sold_on": "2025-01-03", "city": "b", "region": "n", "qty": 1},
    ]
    ws = _draft_ws(tmp_path, rows)
    draft.confirm(ws, {"date_column": "sold_on", "dimensions": ["city", "region"],
                       "belongs:city>region": "yes", "_via": {"belongs:city>region": "bulk_accept"}})
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    assert world["relations"]
    assert all(r["status"] == "confirmed" for r in world["relations"])


# --------------------------------------------------------------------------- intake: slash dates, no NoTimeAxis

def test_slash_dates_do_not_raise_no_time_axis(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "slash_only.csv", [
        {"sold_on": "2025/01/01", "qty": 2, "shop_id": 1},
        {"sold_on": "2025/01/02", "qty": 3, "shop_id": 2},
    ])
    d = intake.init([folder], tmp_path / "ws", lang="en")
    assert "tables" in d
    assert not hasattr(intake, "NoTimeAxis")


def test_intake_has_no_kind_or_order_key_guessers():
    for gone in ("_suggest_kind", "_field_name_clues", "_order_key", "_quantity_like", "_amount_like", "NoTimeAxis",
                 "NeedsAnswers", "AGG_OPTIONS", "_ask_or_apply_agg", "_NeedsTimes", "_param", "_no_time_axis",
                 "_climb", "_measure_question", "_derived_questions", "_derived_dimension_question",
                 "_derived_dimension_specs", "_per_key_proposals", "_detail_proposals", "_same_row_proposal",
                 "_confirm_other_main", "_pending", "_follow_up", "_why_not"):
        assert not hasattr(intake, gone), gone


def test_table_facts_are_objective_counts_only():
    df = pd.DataFrame({"sold_on": ["2025/01/01", "2025/01/02"], "金额": [1.0, 2.0], "ad_clicks": [3, 4]})
    facts = intake._table_facts("shop", "shop.csv", df)
    assert facts["rows"] == 2
    assert "start_end" not in facts
    assert "grain" not in facts
    assert "id_columns" not in facts
    assert "suggested_kind" not in facts
    blob = json.dumps(facts, default=str)
    assert "per_date" not in blob
    assert "per_event" not in blob


def test_links_return_raw_counts_without_suggested_or_threshold_hide(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 3},
        {"shop_id": 3, "sold_on": "2025-01-03", "qty": 4},
    ])
    _write_csv(folder / "dim.csv", [
        {"shop_id": 1, "tag": "a"},
        {"shop_id": 2, "tag": "b"},
    ])
    d = intake.init([folder], tmp_path / "ws", lang="en")
    assert d["links"]
    for lk in d["links"]:
        assert "suggested" not in lk
        assert "coverage" in lk
        assert "matched_rows" in lk or "rows" in lk


def test_two_tables_main_table_question_has_no_suggested_and_lists_every_table(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 3},
    ])
    _write_csv(folder / "visits.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "visits": 10},
        {"shop_id": 2, "sold_on": "2025-01-02", "visits": 4},
    ])
    d = intake.init([folder], tmp_path / "ws", lang="en")
    mq = next(q for q in d["questions"] if q["id"] == "main_table")
    assert "suggested" not in mq
    option_values = [o["value"] if isinstance(o, dict) else o for o in mq["options"]]
    assert set(option_values) == {"shop", "visits"}
    text = json.dumps(mq, ensure_ascii=False)
    assert "shop" in text and "visits" in text
    # facts, not a pre-picked default: row counts appear for both tables
    assert "2" in text
    tables = d["tables"]
    assert tables["shop"]["rows"] == 2 and tables["visits"]["rows"] == 2


def test_candidates_helper_still_lists_without_choosing():
    assert hasattr(intake, "_candidates")
    src = inspect.getsource(intake._candidates)
    assert "suggested" not in src


def test_intake_init_missing_path_names_the_missing_item(tmp_path):
    missing = tmp_path / "no_such_shop.csv"
    with pytest.raises((FileNotFoundError, ValueError)) as e:
        intake.init([missing], tmp_path / "ws", lang="en")
    msg = str(e.value)
    assert "no_such_shop.csv" in msg or "path" in msg.lower() or "file" in msg.lower()


def test_intake_confirm_does_not_raise_needs_answers_for_unanswered_followups(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", _shop_rows())
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    out = intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on", "dimensions": ["region"]})
    assert isinstance(out, dict)
    assert out["metrics"] == []                           # no number was named: nothing is invented, nothing stops
    out2 = intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on", "dimensions": ["region"],
                               "measure_columns": ["金额"], "role:金额": "my own label"})
    assert out2["metrics"] == ["金额"]
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["metrics"]["金额"]["role"] == "my own label"


def test_intake_confirm_missing_required_answers_name_the_missing_item(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", _shop_rows())
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    with pytest.raises(ValueError) as e:
        intake.confirm(ws, {"date_column": "sold_on"})
    assert "main_table" in str(e.value)
    with pytest.raises(ValueError) as e2:
        intake.confirm(ws, {"main_table": "shop"})
    assert "date_column" in str(e2.value)


def test_sum_columns_accepts_more_than_two_columns():
    df = pd.DataFrame({"a": [1, 2], "b": [3, 4], "c": [5, 6]})
    specs = intake._derived_specs({"sum_columns": ["a", "b", "c"]}, df, df)
    assert len(specs) == 1
    assert specs[0]["op"] == "add"
    assert specs[0]["columns"] == ["a", "b", "c"]
    two = intake._derived_specs({"sum_columns": ["a", "b"]}, df, df)
    assert two[0]["columns"] == ["a", "b"]


def test_unit_price_without_times_does_not_raise_needs_times():
    df = pd.DataFrame({"rate": [1.5, 2.5], "nights": [2, 3]})
    assert intake._derived_specs({"unit_price": "rate"}, df, df) == []
    both = intake._derived_specs({"unit_price": "rate", "unit_price_times": "nights"}, df, df)
    assert both == [{"name": "rate_x_nights", "op": "mul", "columns": ["rate", "nights"]}]
    # a unit price named as a number to analyse as well is the caller's call: no stop
    again = intake._derived_specs({"unit_price": "rate", "unit_price_times": "nights", "role:rate": "amount"}, df, df)
    assert again == both


def test_agg_mean_is_not_rejected_by_a_fixed_option_list(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", _shop_rows())
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    out = intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on",
                              "dimensions": [], "agg:金额": "mean", "role:金额": "amount"})
    assert isinstance(out, dict)


def test_confirm_does_not_lock_average_order_value_wording(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2, "region": "n"},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 3, "region": "s"},
    ])
    _write_csv(folder / "other.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 9, "region": "n"},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 8, "region": "s"},
    ])
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    out = intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on", "dimensions": [],
                              "kind:other": "business", "date_column:other": "sold_on", "measure_columns": ["qty"],
                              "role:qty": "my label", "role:other.qty": "my label"})
    blob = json.dumps(out, ensure_ascii=False)
    assert "cannot be changed during intake" not in blob
    assert "这次在采集里改不了" not in blob


# --------------------------------------------------------------------------- propose: evidence, no reject

def test_propose_accepts_summary_quote_and_arbitrary_type_with_quote_found_false(tmp_path):
    ws = tmp_path / "ws"
    _minimal_world(ws)
    doc = tmp_path / "memo.txt"
    doc.write_text("The north shop restocked tea on Monday after the weekend rush.\n", encoding="utf-8")
    r = intake.propose(ws, doc, [{
        "type": "note",
        "quote": "north shop had a busy weekend and restocked",
        "entry": {"claim": "weekend rush", "entities": ["region:north"]},
    }])
    assert r["rejected"] == []
    assert r["accepted"]
    item = r["accepted"][0]
    assert item["quote_found"] is False
    assert item["char_len"] == len(intake._norm("north shop had a busy weekend and restocked"))
    assert item["match_offset"] is None
    assert item["type"] == "note"


def test_propose_verbatim_quote_returns_found_true_and_offset(tmp_path):
    ws = tmp_path / "ws"
    _minimal_world(ws)
    doc = tmp_path / "memo.txt"
    sentence = "The north shop restocked tea on Monday after the weekend rush."
    doc.write_text("Intro line.\n" + sentence + "\n", encoding="utf-8")
    r = intake.propose(ws, doc, [{
        "type": "event",
        "quote": sentence,
        "entry": {"start": "2025-01-06", "entities": ["region:north"], "what": {"en": "restock"}},
    }])
    assert r["rejected"] == []
    item = r["accepted"][0]
    assert item["quote_found"] is True
    assert isinstance(item["match_offset"], int) and item["match_offset"] >= 0
    assert item["char_len"] == len(intake._norm(sentence))


def test_propose_short_quote_is_not_rejected_for_length(tmp_path):
    ws = tmp_path / "ws"
    _minimal_world(ws)
    doc = tmp_path / "memo.txt"
    doc.write_text("Tea sold well.\n", encoding="utf-8")
    r = intake.propose(ws, doc, [{
        "type": "note",
        "quote": "Tea",
        "entry": {"claim": "tea", "entities": ["region:north"]},
    }])
    assert r["rejected"] == []
    assert r["accepted"][0]["quote_found"] is True


def test_quote_in_returns_evidence_fields():
    ev = intake.quote_in("alpha beta gamma", "beta")
    assert ev == {"quote_found": True, "char_len": 4, "match_offset": 5}   # offset in the text with blanks removed
    miss = intake.quote_in("alpha beta gamma", "zzz")
    assert miss == {"quote_found": False, "char_len": 3, "match_offset": None}
    assert intake.quote_in("alpha", "")["quote_found"] is False


def test_propose_missing_required_field_is_named_not_judged(tmp_path):
    ws = tmp_path / "ws"
    _minimal_world(ws)
    doc = tmp_path / "memo.txt"
    doc.write_text("Tea sold well.\n", encoding="utf-8")
    r = intake.propose(ws, doc, [{"type": "note", "quote": "Tea sold well.", "entry": {"claim": "tea"}}])
    assert [x["reason"] for x in r["rejected"]] == ["missing: entities"]
    assert r["accepted"] == []


def test_source_files_hold_no_removed_symbols_and_no_threshold_reads():
    root = Path(draft.__file__).parent
    names = ("_VISIT_STEMS", "_CLICK_STEMS", "classify_visits_column_name", "resolve_conversion_denominator",
             "is_identifier", "classify_measure", "composite_dates", "_suggest_kind", "_field_name_clues",
             "_order_key", "NoTimeAxis", "AGG_OPTIONS", "_ask_or_apply_agg", "MAX_DIM_VALUES", "ROLES")
    for fname in ("draft.py", "intake.py"):
        text = (root / fname).read_text(encoding="utf-8")
        for n in names:
            assert not re.search(r"\b%s\b" % re.escape(n), text), (fname, n)
        assert not re.search(r"(?:\"|')intake_[a-z_]+(?:\"|')", text), fname
        assert "defaults.PARAMS" not in text, fname


def test_links_and_table_questions_carry_no_suggested_answer(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", [{"shop_id": i, "sold_on": "2025-01-0%d" % i, "qty": i} for i in range(1, 4)])
    _write_csv(folder / "dim.csv", [{"shop_id": 1, "tag": "a"}, {"shop_id": 2, "tag": "b"}])
    d = intake.init([folder], tmp_path / "ws", lang="en")
    assert not [q["id"] for q in d["questions"] if "suggested" in q]
    assert [q["id"] for q in d["questions"]] == ["main_table", "kind:dim", "kind:shop"]
    assert d["main"] is None                              # no table was chosen for the caller
    for t in d["tables"].values():
        assert set(t) == {"name", "path", "rows", "duplicate_rows", "columns"}


def test_main_table_options_are_name_ordered_and_the_big_table_is_not_first(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "a_small.csv", [{"k": 1, "v": 1.5}])
    _write_csv(folder / "z_big.csv", [{"k": i, "sold_on": "2025-01-01", "amount_x": float(i)} for i in range(1, 8)])
    d = intake.init([folder], tmp_path / "ws", lang="en")
    mq = next(q for q in d["questions"] if q["id"] == "main_table")
    assert [o["value"] for o in mq["options"]] == ["a_small", "z_big"]
    rows = {o["value"]: o["rows"] for o in mq["options"]}
    assert rows == {"a_small": 1, "z_big": 7}
    for o in mq["options"]:
        assert not ({"suggested", "default", "preferred", "recommended"} & set(o))
        assert [c["name"] for c in o["columns"]]          # every column is listed with its raw type
    big = next(o for o in mq["options"] if o["value"] == "z_big")
    assert big["number_columns"] == ["k", "amount_x"]     # numeric by raw type only
    assert "evidence" not in mq or "suggest" not in mq["evidence"].lower()


def test_agg_words_pass_through_to_the_measure_unchecked(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", _shop_rows())
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on", "dimensions": [],
                        "measure_columns": ["金额"], "agg:金额": "mean"})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["measures"]["m_金额"]["agg"] == "mean"


# --------------------------------------------------------------------------- missing required params

def test_sources_unknown_name_names_the_missing_item(tmp_path):
    src = sources.Sources({}, tmp_path)
    with pytest.raises(KeyError) as e:
        src.frame("shop")
    assert "shop" in str(e.value)


def test_draft_init_missing_file_names_the_missing_item(tmp_path):
    missing = tmp_path / "absent.csv"
    with pytest.raises((FileNotFoundError, ValueError)) as e:
        draft.init(missing, tmp_path / "ws")
    assert "absent.csv" in str(e.value) or "path" in str(e.value).lower()


# --------------------------------------------------------------------------- no automatic derived dimensions

def test_a_detail_table_does_not_make_intake_propose_derived_dimensions(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    orders = [{"ord_k": f"o{i}", "sold_on": "2025-01-%02d" % (1 + i % 20), "cust": f"c{i % 5}", "region": "north" if i % 2 else "south",
               "amount": 10.0 + i} for i in range(40)]
    lines = [{"line_id": f"l{i}-{j}", "ord_k": f"o{i}", "price": 1.0 + j} for i in range(40) for j in range(1 + i % 4)]
    _write_csv(folder / "orders.csv", orders)
    _write_csv(folder / "lines.csv", lines)
    ws = tmp_path / "ws"
    d = intake.init([folder], ws, lang="en")
    assert not [q["id"] for q in d["questions"] if "derived" in q["id"]]
    assert not any("derived" in json.dumps(q, ensure_ascii=False) for q in d["questions"])
    out = intake.confirm(ws, {"main_table": "orders", "date_column": "sold_on", "dimensions": ["region"],
                              "measure_columns": ["amount"], "order_id": "ord_k", "kind:lines": "lookup"})
    project = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8"))
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert out["dimensions"] == ["region"] and set(model["dimensions"]) == {"region"}
    assert not any(s.get("derive_columns") for s in project["sources"].values())

