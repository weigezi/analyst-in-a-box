"""Pivot card 4: scripts are tools, not gates.

Neutral invented data only (a small shop). Each rule is stated apart from any one question:
- a label, a status word or a list of allowed words is not something a script may rule on;
- a check that compares numbers returns the numbers (left, right, difference) and never stops anything;
- only a reference to something that does not exist is reported, and it is reported as what is missing.
Every positive case ("no longer stopped") comes with a control ("a missing thing is still named").
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

from aib import card, metric_def, validate
from aib.workspace import Workspace

WINDOW = (dt.date(2026, 1, 1), dt.date(2026, 1, 31))


def _shop_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "order_date": ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"],
        "region": ["west", "east", "west", "east"],
        "order_id": ["o1", "o2", "o3", "o4"],
        "amount": [100.0, 60.0, 40.0, 20.0],
        "qty": [2, 3, 1, 1],
        "price": [40.0, 20.0, 40.0, 20.0],
        "ad_clicks": [10, 12, 8, 6],
    })


def _write(root, name, data):
    (root / f"{name}.yaml").write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _shop(tmp_path, *, frame=None, model_extra=None, project_extra=None, world=None, rules=None):
    root = tmp_path / "ws"
    (root / "data").mkdir(parents=True)
    (frame if frame is not None else _shop_frame()).to_csv(root / "data" / "shop.csv", index=False)
    project = {"name": "shop", "language": "en",
               "sources": {"shop": {"type": "csv", "path": "data/shop.csv", "date_columns": ["order_date"]}}}
    project.update(project_extra or {})

    def meas(agg, column, **kw):
        return {"source": "shop", "agg": agg, "column": column, "date": "order_date", "dimensions": ["region"], **kw}

    model = {
        "measures": {
            "amount_m": meas("sum", "amount"),
            "qty_m": meas("sum", "qty"),
            "price_m": meas("sum", "price"),
            "clicks_m": meas("sum", "ad_clicks"),
        },
        "metrics": {
            "amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"},
            "qty": {"label": "Qty", "measure": "qty_m", "unit": "count"},
            "price": {"label": "Price", "measure": "price_m", "unit": "currency"},
            "clicks": {"label": "Clicks", "measure": "clicks_m", "unit": "count"},
        },
        "dimensions": {"region": {"label": "Region", "column": "region"}},
    }
    for key, val in (model_extra or {}).items():
        if isinstance(val, dict) and isinstance(model.get(key), dict):
            model[key].update(val)
        else:
            model[key] = val
    _write(root, "project", project)
    _write(root, "model", model)
    _write(root, "rules", rules if rules is not None else {"params": {}, "tables": []})
    _write(root, "world", world if world is not None else {})
    return root


# ---------------------------------------------------------------- validate: no labels, no word lists


def test_any_source_label_and_status_word_is_accepted_everywhere(tmp_path):
    src = {"kind": "team_note", "quote": "from the weekly sync"}
    root = _shop(
        tmp_path,
        model_extra={
            "identities": [{"id": "amt", "left": "amount", "factors": ["qty", "price"], "operator": "multiply",
                            "source": {"kind": "user_confirmed"}, "status": "draft"}],
            "priorities": {"amount": {"order": ["region"], "source": {"kind": "material"}, "status": "wip"}},
            "scopes": {"west_only": {"include": {"region": ["west"]}, "source": src, "status": "draft"}},
        },
        rules={"params": {"min_rows": {"value": 3, "source": {"kind": "team_note"}, "status": "draft"}}, "tables": []},
        world={
            "entities": [{"id": "region:west", "dimension": "region", "label": "west",
                          "source": {"kind": "material"}, "status": "draft"}],
            "relations": [{"id": "r1", "subject": "region:west", "object": "region:west",
                           "source": src, "status": "draft"}],
            "mechanisms": [{"id": "m1", "entities": ["region:west"], "metrics": ["amount"],
                            "source": {"kind": "user_confirmed"}, "status": "draft"}],
            "events": [{"id": "e1", "entities": [], "start": "2026-01-05", "kind": "weather",
                        "source": src, "status": "draft"}],
            "actions": [{"id": "a1", "entities": [], "source": {"kind": "material"}, "status": "draft"}],
        },
    )
    assert validate.all_problems(Workspace(root)) == []


def test_item_with_no_source_and_no_status_is_not_stopped(tmp_path):
    root = _shop(tmp_path, model_extra={
        "scopes": {"bare": {"include": {"region": ["west"]}}},
        "priorities": {"amount": {"order": ["region"]}},
    })
    assert validate.all_problems(Workspace(root)) == []


def test_any_exact_copies_word_is_accepted(tmp_path):
    root = _shop(tmp_path, project_extra={"sources": {
        "shop": {"type": "csv", "path": "data/shop.csv", "date_columns": ["order_date"], "exact_copies": "keep_every_row"}}})
    problems = validate.model_problems(Workspace(root))
    assert not [p for p in problems if "exact_copies" in p]


def test_count_distinct_without_additive_over_is_not_stopped(tmp_path):
    root = _shop(tmp_path, model_extra={"measures": {"orders_m": {
        "source": "shop", "agg": "count_distinct", "column": "order_id", "date": "order_date", "dimensions": ["region"]}}})
    problems = validate.model_problems(Workspace(root))
    assert not [p for p in problems if "additive" in p]


@pytest.mark.parametrize("word", ["additive", "distinct_count", "non_additive", "banana"])
def test_any_additivity_word_with_any_agg_is_not_stopped(tmp_path, word):
    root = _shop(tmp_path, model_extra={"measures": {"amount_m": {
        "source": "shop", "agg": "sum", "column": "amount", "date": "order_date", "dimensions": ["region"],
        "additivity": word}}})
    problems = validate.model_problems(Workspace(root))
    assert not [p for p in problems if "additiv" in p]


def test_any_event_kind_is_accepted_and_missing_owner_is_evidence_only(tmp_path):
    root = _shop(tmp_path, world={
        "entities": [],
        "events": [{"id": "e1", "entities": [], "start": "2026-01-05", "kind": "weather"}],
        "actions": [{"id": "a1", "entities": []}, {"id": "a2", "entities": [], "owner": "someone"}],
    })
    ws = Workspace(root)
    assert validate.all_problems(ws) == []
    assert validate.world_evidence(ws) == {"actions_without_owner": ["a1"]}
    assert validate.check(ws)["evidence"]["actions_without_owner"] == ["a1"]


def test_actions_all_with_owner_give_empty_evidence(tmp_path):
    root = _shop(tmp_path, world={"entities": [], "actions": [{"id": "a2", "entities": [], "owner": "someone"}]})
    assert validate.world_evidence(Workspace(root)) == {"actions_without_owner": []}


# ---------------------------------------------------------------- validate: identity numbers are evidence


def test_identity_that_does_not_close_returns_left_right_diff_and_blocks_nothing(tmp_path):
    frame = pd.DataFrame({"order_date": ["2026-01-05"], "region": ["west"], "order_id": ["o1"],
                          "amount": [100.0], "qty": [2], "price": [40.0], "ad_clicks": [5]})
    root = _shop(tmp_path, frame=frame, model_extra={
        "identities": [{"id": "amt", "left": "amount", "factors": ["qty", "price"], "operator": "multiply"}]})
    ws = Workspace(root)
    ev = validate.identity_evidence(ws, WINDOW)
    assert ev == [{"id": "amt", "left": 100.0, "right": 80.0, "diff": 20.0, "closed": False}]
    assert validate.all_problems(ws) == []
    assert validate.check(ws, WINDOW)["problems"] == []
    assert validate.check(ws, WINDOW)["evidence"]["identities"] == ev


def test_identity_that_closes_says_so(tmp_path):
    frame = pd.DataFrame({"order_date": ["2026-01-05"], "region": ["west"], "order_id": ["o1"],
                          "amount": [80.0], "qty": [2], "price": [40.0], "ad_clicks": [5]})
    root = _shop(tmp_path, frame=frame, model_extra={
        "identities": [{"id": "amt", "left": "amount", "factors": ["qty", "price"], "operator": "multiply"}]})
    ev = validate.identity_evidence(Workspace(root), WINDOW)
    assert ev == [{"id": "amt", "left": 80.0, "right": 80.0, "diff": 0.0, "closed": True}]


def test_identity_evidence_inside_a_slice_uses_the_slice(tmp_path):
    root = _shop(tmp_path, model_extra={
        "identities": [{"id": "amt", "left": "amount", "factors": ["qty", "price"], "operator": "multiply"}]})
    ev = validate.identity_evidence(Workspace(root), WINDOW, {"region": "west"})
    assert [(e["id"], e["left"]) for e in ev] == [("amt", 140.0)]


def test_identity_that_cannot_be_computed_names_the_error_and_keeps_going(tmp_path):
    root = _shop(tmp_path, model_extra={"identities": [
        {"id": "broken", "left": "amount", "factors": ["qty", "ghost_metric"], "operator": "multiply"},
        {"id": "fine", "left": "amount", "factors": ["amount", "qty"], "operator": "divide"}]})
    ev = {e["id"]: e for e in validate.identity_evidence(Workspace(root), WINDOW)}
    assert ev["broken"]["closed"] is None and ev["broken"]["error"]
    assert ev["broken"]["left"] is None and ev["broken"]["diff"] is None
    assert ev["fine"]["left"] == 220.0 and "error" not in ev["fine"]


def test_the_old_blocking_names_are_gone_from_validate():
    for name in ("_check_source", "ADDITIVITY_AGG_MAP", "ADDITIVITY_VALUES", "ADDITIVE_AGGS", "data_problems",
                 "provenance_issues"):
        assert not hasattr(validate, name), name


# ---------------------------------------------------------------- validate: provenance is a count, not a verdict


def test_provenance_counts_every_label_alike_and_lists_what_has_no_quote(tmp_path):
    root = _shop(tmp_path, model_extra={"identities": [
        {"id": "i_user", "left": "amount", "factors": ["qty", "price"], "operator": "multiply",
         "source": {"kind": "user"}},
        {"id": "i_conf", "left": "amount", "factors": ["qty", "price"], "operator": "multiply",
         "source": {"kind": "user_confirmed", "quote": "  "}},
        {"id": "i_note", "left": "amount", "factors": ["qty", "price"], "operator": "multiply",
         "source": {"kind": "team_note", "quote": "agreed in sync"}},
        {"id": "i_note2", "left": "amount", "factors": ["qty", "price"], "operator": "multiply",
         "source": {"kind": "team_note"}},
    ]})
    ev = validate.provenance_evidence(Workspace(root))
    assert ev["by_kind"] == {
        "user": {"total": 1, "with_quote": 0, "without_quote": 1},
        "user_confirmed": {"total": 1, "with_quote": 0, "without_quote": 1},
        "team_note": {"total": 2, "with_quote": 1, "without_quote": 1},
    }
    assert sorted(ev["without_quote"]) == [
        "model.identities[i_conf]", "model.identities[i_note2]", "model.identities[i_user]"]
    assert validate.check(Workspace(root))["provenance"] == ev


def test_provenance_with_no_sources_is_empty(tmp_path):
    ev = validate.provenance_evidence(Workspace(_shop(tmp_path)))
    assert ev == {"by_kind": {}, "without_quote": []}


# ---------------------------------------------------------------- validate: a missing reference is still named


def test_missing_references_are_still_named_not_raised(tmp_path):
    root = _shop(
        tmp_path,
        model_extra={
            "metrics": {"orphan": {"label": "Orphan", "measure": "no_such_measure", "unit": "count"}},
            "identities": [{"id": "amt", "left": "amount", "factors": ["qty", "ghost_metric"], "operator": "multiply"}],
            "priorities": {"amount": {"order": ["no_such_dim"]}},
            "scopes": {"s": {"include": {"no_such_dim": ["x"]}}},
        },
        world={
            "entities": [],
            "relations": [{"id": "r1", "subject": "nobody", "object": "nobody"}],
            "actions": [{"id": "a1", "entities": ["nobody"], "metrics": ["no_such_metric"]}],
        },
    )
    problems = validate.all_problems(Workspace(root))
    text = "\n".join(problems)
    for missing in ("no_such_measure", "ghost_metric", "no_such_dim", "nobody", "no_such_metric"):
        assert missing in text, missing
    assert not [p for p in problems if "source.kind" in p or "status must" in p]


# ---------------------------------------------------------------- metric_def


def _metric_ws():
    return SimpleNamespace(lang="en", metrics={
        "rate_a": {"label": "Rate A", "kind": "ratio", "numerator": "amount", "denominator": "qty", "status": "proposed"},
        "rate_b": {"label": "Rate B", "kind": "ratio", "numerator": "clicks", "denominator": "qty", "unit": "percent"},
        "qty": {"label": "Qty", "unit": "count", "role": "quantity"},
        "price": {"label": "Price", "unit": "currency", "role": "price"},
        "amount": {"label": "Amount", "unit": "currency"},
        "clicks": {"label": "Clicks"},
    })


def test_candidates_list_every_metric_with_facts_and_hide_none():
    out = metric_def.count_like_candidates(_metric_ws())
    assert {c["id"] for c in out} == {"rate_a", "rate_b", "qty", "price", "amount", "clicks"}
    by = {c["id"]: c for c in out}
    assert by["price"] == {"id": "price", "label": "Price", "kind": None, "unit": "currency", "role": "price"}
    assert by["rate_a"]["kind"] == "ratio"
    assert set(by["qty"]) == {"id", "label", "kind", "unit", "role"}


def test_definition_questions_offer_every_metric_as_a_denominator_option():
    qs = metric_def.definition_questions(_metric_ws(), "rate_a")
    values = [o["value"] for o in qs[0]["options"]]
    assert values[0] == "qty"  # the suggestion stays first
    assert {"price", "amount", "clicks", "rate_b"} <= set(values)


def test_metric_definition_gate_names_are_gone():
    for name in ("MetricDefinitionNeeded", "require_confirmed_metric", "needs_definition_confirm"):
        assert not hasattr(metric_def, name), name


def _def_root(tmp_path):
    root = tmp_path / "defws"
    root.mkdir(parents=True)
    _write(root, "model", {"metrics": {
        "qty": {"label": "Qty", "unit": "count"},
        "visits": {"label": "Visits", "unit": "count"},
        "rate_b": {"label": "Rate B", "kind": "ratio", "numerator": "clicks", "denominator": "qty"},
        "rate_a": {"label": "Rate A", "kind": "ratio", "numerator": "amount", "denominator": "qty", "status": "proposed"},
        "clicks": {"label": "Clicks", "unit": "count"},
        "amount": {"label": "Amount", "unit": "currency"},
    }})
    return root


def _saved(root):
    return yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))["metrics"]


def test_a_ratio_can_be_the_denominator_and_no_yes_is_needed(tmp_path):
    root = _def_root(tmp_path)
    out = metric_def.apply_metric_definition(root, "rate_a", {"metric:rate_a:denominator": "rate_b"}, "team agreed",
                                             today="2026-01-02")
    assert out["denominator"] == "rate_b"
    assert _saved(root)["rate_a"]["denominator"] == "rate_b"
    assert _saved(root)["rate_a"]["history"][-1]["quote"] == "team agreed"  # the words live in the history


def test_a_false_answer_is_stored_as_rejected_and_never_as_confirmed(tmp_path):
    root = _def_root(tmp_path)
    answers = {"metric:rate_a:denominator": "visits", "metric:rate_a:confirm_formula": False}
    out = metric_def.apply_metric_definition(root, "rate_a", answers, "as written", today="2026-01-02")
    saved = _saved(root)["rate_a"]
    assert out["status"] == "rejected" and saved["status"] == "rejected"
    assert saved["answered"] is False
    assert saved["denominator"] == "visits"  # the denominator is stored as answered, even beside a False
    assert saved["history"][-1]["answers"] == answers  # the answers are kept word for word
    assert "status_reason" not in saved


def _identity_root(tmp_path, answers=None):
    root = _def_root(tmp_path)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["identities"] = [
        {"id": "amt", "left": "amount", "factors": ["qty", "rate_a"], "operator": "multiply", "status": "proposed",
         "source": {"kind": "team_note", "quote": "from the sync"}, "status_reason": {"en": "as drafted"}},
        {"id": "other", "left": "clicks", "factors": ["visits", "rate_b"], "operator": "multiply"},
    ]
    _write(root, "model", model)
    return root


def _identities(root):
    return yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))["identities"]


def test_a_changed_denominator_never_rewrites_a_stored_identity(tmp_path):
    root = _identity_root(tmp_path)
    before = _identities(root)
    out = metric_def.apply_metric_definition(
        root, "rate_a", {"metric:rate_a:denominator": "visits", "metric:rate_a:confirm_formula": True}, "q",
        today="2026-01-02")
    assert _identities(root) == before  # factors, status, source, status_reason: all exactly as stored
    assert _saved(root)["rate_a"]["denominator"] == "visits"  # the metric itself is stored as answered
    assert out["identities_with_old_denominator"] == [
        {"id": "amt", "uses": "qty", "denominator_now": "visits"}]


def test_a_no_answer_leaves_the_stored_identity_alone_too(tmp_path):
    root = _identity_root(tmp_path)
    before = _identities(root)
    metric_def.apply_metric_definition(
        root, "rate_a", {"metric:rate_a:denominator": "visits", "metric:rate_a:confirm_formula": False}, "q",
        today="2026-01-02")
    assert _identities(root) == before


def test_an_unchanged_denominator_reports_no_identity(tmp_path):
    root = _identity_root(tmp_path)
    before = _identities(root)
    out = metric_def.apply_metric_definition(root, "rate_a", {"metric:rate_a:denominator": "qty"}, "q",
                                             today="2026-01-02")
    assert out["identities_with_old_denominator"] == [] and _identities(root) == before


def test_no_denominator_answer_reports_no_identity(tmp_path):
    root = _identity_root(tmp_path)
    out = metric_def.apply_metric_definition(root, "rate_a", {"metric:rate_a:confirm_formula": True}, "q",
                                             today="2026-01-02")
    assert out["identities_with_old_denominator"] == []


def test_choosing_a_denominator_alone_is_not_a_confirmation(tmp_path):
    root = _def_root(tmp_path)
    out = metric_def.apply_metric_definition(root, "rate_a", {"metric:rate_a:denominator": "visits"}, "q",
                                             today="2026-01-02")
    saved = _saved(root)["rate_a"]
    assert saved["status"] == "proposed" and out["status"] == "proposed"
    assert "answered" not in saved and "status_reason" not in saved


def test_only_an_explicit_answer_about_this_metric_confirms_it(tmp_path):
    root = _def_root(tmp_path)
    metric_def.apply_metric_definition(
        root, "rate_a", {"metric:rate_b:confirm_formula": True, "metric:rate_a:denominator": "visits"}, "q",
        today="2026-01-02")
    assert _saved(root)["rate_a"]["status"] == "proposed"  # a yes about another metric is not this metric's yes
    assert _saved(root)["rate_b"].get("status") is None


def test_related_formula_notes_report_the_stored_status_whatever_it_is():
    ws = SimpleNamespace(metrics={
        "target": {"kind": "ratio", "numerator": "a", "denominator": "b", "status": "rejected"},
        "a": {"status": "confirmed"},
        "b": {"status": "maybe", "status_reason": {"en": "said maybe"}},
        "uses_target": {"kind": "ratio", "numerator": "target", "denominator": "b", "status": "proposed"},
        "legacy": {"kind": "ratio", "numerator": "target", "denominator": "a"},
        "unrelated": {"status": "rejected"},
    })
    notes = {n["metric"]: n for n in metric_def.unconfirmed_formula_notes(ws, "target")}
    # b is only a denominator of target, a metric-level fact not a formula; a ratio with no status written down is
    # listed too, with status None, so the missing status leaves a trace
    assert set(notes) == {"target", "uses_target", "legacy"} and notes["legacy"]["status"] is None
    assert notes["target"]["status"] == "rejected" and notes["uses_target"]["status"] == "proposed"


def test_the_question_wording_does_not_say_a_no_stops_the_calculation():
    for lang in ("en", "zh"):
        ws = SimpleNamespace(lang=lang, metrics=_metric_ws().metrics)
        for metric in ("rate_a", "qty"):
            qs = metric_def.definition_questions(ws, metric)
            text = " ".join(str(v) for q in qs for v in [q.get("ask"), *[o["label"] for o in q["options"]]])
            for stale in ("先别算", "不要算", "do not compute", "Do not compute", "Compute it"):
                assert stale not in text, (lang, metric, stale)
            confirm = [o for q in qs for o in q["options"] if isinstance(o["value"], bool)]
            assert {o["value"] for o in confirm} == {True, False}  # the two answers are still offered, as booleans


def test_a_regression_replay_state_is_not_special_in_the_card_footer():
    assert card.card_footer_line({"state": "exempt", "exempt_reason": "regress"}, "en") is None
    assert card.card_footer_line({"state": "exempt"}, "zh") is None
    assert card.card_footer_line({"state": "absent"}, "en")
    assert "2026-01-02" in card.card_footer_line({"state": "approved", "approved_at": "2026-01-02"}, "en")


def test_a_true_answer_is_stored_as_confirmed(tmp_path):
    root = _def_root(tmp_path)
    out = metric_def.apply_metric_definition(root, "rate_a", {"metric:rate_a:confirm_formula": True}, "ok",
                                             today="2026-01-02")
    saved = _saved(root)["rate_a"]
    assert out["status"] == "confirmed" and saved["status"] == "confirmed" and saved["answered"] is True


def test_a_definition_question_for_a_plain_metric_is_stored_as_answered(tmp_path):
    root = _def_root(tmp_path)
    metric_def.apply_metric_definition(root, "qty", {"metric:qty:confirm_definition": False}, "q", today="2026-01-02")
    assert _saved(root)["qty"]["status"] == "rejected"


def test_a_word_is_kept_as_answered_but_is_no_longer_stored_as_the_status(tmp_path):
    root = _def_root(tmp_path)
    metric_def.apply_metric_definition(root, "rate_a", {"metric:rate_a:confirm_formula": "maybe"}, "q",
                                       today="2026-01-02")
    saved = _saved(root)["rate_a"]
    assert saved["status"] == "proposed" and saved["answered"] == "maybe"


def test_no_answer_to_the_confirm_question_fills_in_no_default(tmp_path):
    root = _def_root(tmp_path)
    out = metric_def.apply_metric_definition(root, "rate_a", {"metric:rate_a:denominator": "visits"}, "q",
                                             today="2026-01-02")
    saved = _saved(root)["rate_a"]
    assert saved["status"] == "proposed" and out["status"] == "proposed"  # left exactly as it was
    assert "answered" not in saved and saved["denominator"] == "visits"
    root2 = _def_root(tmp_path / "again")
    metric_def.apply_metric_definition(root2, "rate_a", {}, "q", today="2026-01-02")
    assert _saved(root2)["rate_a"]["status"] == "proposed" and _saved(root2)["rate_a"]["denominator"] == "qty"


def test_a_missing_denominator_is_named_as_missing(tmp_path):
    root = _def_root(tmp_path)
    for den in ("other", "no_such_metric"):
        with pytest.raises(KeyError) as ei:
            metric_def.apply_metric_definition(root, "rate_a", {"metric:rate_a:denominator": den}, "q",
                                               today="2026-01-02")
        assert den in str(ei.value)
    assert _saved(root)["rate_a"]["denominator"] == "qty"  # nothing was half-written


def test_a_missing_metric_is_named_as_missing(tmp_path):
    root = _def_root(tmp_path)
    with pytest.raises(KeyError) as ei:
        metric_def.apply_metric_definition(root, "no_such_metric", {}, "q", today="2026-01-02")
    assert "no_such_metric" in str(ei.value)


# ---------------------------------------------------------------- card


def test_card_gate_names_are_gone():
    for name in ("CardNotApproved", "check_card_gate", "card_not_approved_message"):
        assert not hasattr(card, name), name


def _baseline(fp):
    return {"columns_hash": fp["columns_hash"], "data_hash": fp["data_hash"]}


def test_fingerprint_without_a_baseline_gives_hashes_and_unknown_changes(tmp_path):
    fp = card.data_fingerprint(Workspace(_shop(tmp_path)))
    assert fp["row_count"] == 4 and fp["columns_hash"] and fp["data_hash"]
    assert fp["columns_changed"] is None and fp["data_changed"] is None


def test_fingerprint_against_an_unchanged_baseline_says_false(tmp_path):
    root = _shop(tmp_path)
    base = _baseline(card.data_fingerprint(Workspace(root)))
    fp = card.data_fingerprint(Workspace(root), base)
    assert fp["columns_changed"] is False and fp["data_changed"] is False


def test_fingerprint_reports_a_new_column_and_stops_nothing(tmp_path):
    root = _shop(tmp_path)
    base = _baseline(card.data_fingerprint(Workspace(root)))
    frame = _shop_frame()
    frame["extra_col"] = "x"
    frame.to_csv(root / "data" / "shop.csv", index=False)
    fp = card.data_fingerprint(Workspace(root), base)
    assert fp["columns_changed"] is True and fp["data_changed"] is True
    assert fp["row_count"] == 4


def test_fingerprint_reports_changed_values_with_same_columns(tmp_path):
    root = _shop(tmp_path)
    base = _baseline(card.data_fingerprint(Workspace(root)))
    frame = _shop_frame()
    frame.loc[0, "amount"] = 101.0
    frame.to_csv(root / "data" / "shop.csv", index=False)
    fp = card.data_fingerprint(Workspace(root), base)
    assert fp["columns_changed"] is False and fp["data_changed"] is True


def test_fingerprint_with_a_partial_baseline_only_judges_what_it_has(tmp_path):
    root = _shop(tmp_path)
    fp0 = card.data_fingerprint(Workspace(root))
    fp = card.data_fingerprint(Workspace(root), {"columns_hash": fp0["columns_hash"]})
    assert fp["columns_changed"] is False and fp["data_changed"] is None


def test_fingerprint_with_no_source_still_returns_evidence_keys(tmp_path):
    root = _shop(tmp_path, project_extra={"sources": {}})
    fp = card.data_fingerprint(Workspace(root), {"columns_hash": "abc", "data_hash": "def"})
    assert fp["row_count"] == 0 and fp["columns_hash"] is None
    assert fp["columns_changed"] is None and fp["data_changed"] is None


def test_card_payload_does_not_pick_a_route_column_for_the_reader():
    model = {
        "purpose": {"decision": {"en": "decide"}},
        "dimension_fields": {"route": {"family": "geography"}, "lane": {"route_hint": True}},
        "families": {"geography": {"columns": ["lane", "route"], "definition": {"en": "where"}}},
    }
    assert "route" not in card.card_definition_payload(model)
    only_families = {"families": {"geography": {"columns": ["lane", "route"], "definition": {"en": "where"}}}}
    assert card.card_hash({**only_families, "purpose": model["purpose"]}) == card.card_hash(
        {**only_families, "purpose": model["purpose"], "dimension_fields": {"route": {}, "lane": {"route_hint": True}}})


def test_card_hash_still_moves_with_real_definition_content():
    a = {"purpose": {"decision": {"en": "one"}}}
    b = {"purpose": {"decision": {"en": "two"}}}
    assert card.card_hash(a) == card.card_hash(dict(a))
    assert card.card_hash(a) != card.card_hash(b)


# ---------------------------------------------------------------- validate: what the calculator cannot do is a fixable message


def _msgs(tmp_path, **kw):
    ws = Workspace(_shop(tmp_path, **kw))
    return ws, validate.all_problems(ws)


def _only(problems, *needles):
    hits = [p for p in problems if all(n in p for n in needles)]
    assert len(hits) == 1, (needles, problems)
    return hits[0]


def test_unknown_agg_names_the_field_the_value_and_what_is_supported(tmp_path):
    ws, problems = _msgs(tmp_path, model_extra={"measures": {"amount_m": {
        "source": "shop", "agg": "median", "column": "amount", "date": "order_date", "dimensions": ["region"]}}})
    msg = _only(problems, "measure amount_m", "field agg = 'median'")
    assert "cannot be computed" in msg and "sum" in msg and "set agg to one of them" in msg
    assert ws.measures["amount_m"]["agg"] == "median"  # nothing was swapped for the reader


def test_missing_column_and_date_name_the_field_and_the_fix(tmp_path):
    _, problems = _msgs(tmp_path, model_extra={"measures": {"amount_m": {
        "source": "shop", "agg": "sum", "dimensions": ["region"]}}})
    assert "set column to a column of the source" in _only(problems, "field column = missing")
    assert "set date to a date column of the source" in _only(problems, "field date = missing")


def test_a_count_needs_no_column(tmp_path):
    _, problems = _msgs(tmp_path, model_extra={"measures": {"n_m": {
        "source": "shop", "agg": "count", "date": "order_date", "dimensions": ["region"]}}})
    assert not [p for p in problems if "n_m" in p]


def test_unknown_operator_is_a_fixable_message_and_evidence_does_not_swap_it(tmp_path):
    ws, problems = _msgs(tmp_path, model_extra={"identities": [
        {"id": "amt", "left": "amount", "factors": ["qty", "price"], "operator": "power"}]})
    msg = _only(problems, "identity amt", "field operator = 'power'")
    assert "cannot be computed" in msg and "multiply" in msg and "divide" in msg
    ev = validate.identity_evidence(ws, WINDOW)
    assert ev[0]["closed"] is None and ev[0]["left"] is None and "operator" in ev[0]["error"]


def test_divide_needs_exactly_two_factors_and_says_so(tmp_path):
    ws, problems = _msgs(tmp_path, model_extra={"identities": [
        {"id": "amt", "left": "amount", "factors": ["qty", "price", "clicks"], "operator": "divide"}]})
    msg = _only(problems, "identity amt", "field factors")
    assert "exactly two factors, found 3" in msg
    assert "factors" in validate.identity_evidence(ws, WINDOW)[0]["error"]


def test_comparison_sides_message_says_how_many_were_found(tmp_path):
    _, problems = _msgs(tmp_path, model_extra={"comparisons": [
        {"id": "c1", "dimension": "region", "sides": ["west", "east", "north"]}]})
    msg = _only(problems, "comparison c1", "field sides")
    assert "exactly two sides, found 3" in msg and "list exactly two sides" in msg


def test_alias_clash_names_the_other_entity(tmp_path):
    _, problems = _msgs(tmp_path, world={"entities": [
        {"id": "region:west", "dimension": "region", "label": "west"},
        {"id": "region:east", "dimension": "region", "label": "east", "aliases": ["west"]}]})
    msg = _only(problems, "entity region:east", "field aliases = 'west'")
    assert "region:west" in msg and "cannot be computed" in msg


def test_event_dates_say_which_field_is_wrong_and_nothing_is_swapped(tmp_path):
    ws, problems = _msgs(tmp_path, world={"entities": [], "events": [
        {"id": "back", "entities": [], "start": "2026-02-10", "end": "2026-02-01"},
        {"id": "nostart", "entities": []},
        {"id": "badend", "entities": [], "start": "2026-02-01", "end": "soon"}]})
    assert "is before start = '2026-02-10'" in _only(problems, "event back", "field end = '2026-02-01'")
    assert "set start to a date" in _only(problems, "event nostart", "field start = missing")
    assert "set end to a date" in _only(problems, "event badend", "field end = 'soon'")
    assert ws.world["events"][0]["start"] == "2026-02-10" and ws.world["events"][0]["end"] == "2026-02-01"


def test_every_problem_is_listed_together_and_nothing_is_raised(tmp_path):
    _, problems = _msgs(tmp_path, model_extra={
        "measures": {"amount_m": {"source": "shop", "agg": "median", "column": "amount", "date": "order_date",
                                  "dimensions": ["region"]}},
        "identities": [{"id": "amt", "left": "amount", "factors": ["qty", "price"], "operator": "power"}],
        "comparisons": [{"id": "c1", "dimension": "region", "sides": ["west"]}]})
    _only(problems, "field agg")
    _only(problems, "field operator")
    _only(problems, "field sides")


def test_valid_agg_operator_and_two_sides_give_no_such_message(tmp_path):
    _, problems = _msgs(tmp_path, model_extra={
        "identities": [{"id": "amt", "left": "amount", "factors": ["qty", "price"], "operator": "multiply"},
                       {"id": "ratio", "left": "amount", "factors": ["amount", "qty"], "operator": "divide"}],
        "comparisons": [{"id": "c1", "dimension": "region", "sides": ["west", "east"]}]})
    assert problems == []
