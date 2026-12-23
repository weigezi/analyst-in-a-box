"""Card 4 follow-up: a metric-definition confirmation counts only when the structured field `confirmed` is a real
boolean. The person's own reply text is stored word for word for the reader to interpret; no script reads wording,
and picking a denominator is not a confirmation. Anything that is not a boolean leaves the definition as it was, never
raises, and the evidence says plainly what was received. Neutral invented data only.
"""

from __future__ import annotations

import datetime as dt

import pytest
import yaml

from aib import evolve, metric_def

TODAY = "2026-01-02"
ZW = "\u200b"

# every value that is not a real boolean: words in both languages, numbers, empty and odd containers, nothing at all
NOT_BOOLEAN = [
    pytest.param("yes", id="yes"),
    pytest.param("Yes", id="Yes"),
    pytest.param("no", id="no"),
    pytest.param("是", id="shi"),
    pytest.param("否", id="fou"),
    pytest.param("true", id="true-word"),
    pytest.param("maybe", id="maybe"),
    pytest.param(0, id="zero"),
    pytest.param(1, id="one"),
    pytest.param([], id="empty-list"),
    pytest.param({}, id="empty-dict"),
    pytest.param({"foo": "bar"}, id="foo-bar"),
    pytest.param(None, id="None"),
    pytest.param(ZW, id="zero-width-space"),
]


def _write(root, name, data):
    (root / f"{name}.yaml").write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _root(tmp_path, name="ws"):
    root = tmp_path / name
    root.mkdir(parents=True)
    _write(root, "model", {
        "metrics": {
            "qty": {"label": "Qty", "unit": "count"},
            "visits": {"label": "Visits", "unit": "count"},
            "clicks": {"label": "Clicks", "unit": "count"},
            "amount": {"label": "Amount", "unit": "currency"},
            "rate_a": {"label": "Rate A", "kind": "ratio", "numerator": "amount", "denominator": "qty",
                       "status": "proposed"},
        },
        "identities": [{"id": "amt", "left": "amount", "factors": ["qty", "rate_a"], "operator": "multiply",
                        "status": "proposed", "source": {"kind": "team_note", "quote": "from the sync"}}],
    })
    return root


def _saved(root):
    return yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))


def _rate(root):
    return _saved(root)["metrics"]["rate_a"]


def _apply(root, answers, quote="as written", metric="rate_a"):
    return metric_def.apply_metric_definition(root, metric, answers, quote, today=TODAY)


DEN = {"metric:rate_a:denominator": "visits"}


# ---------------------------------------------------------------- not a boolean: unconfirmed, never an error


@pytest.mark.parametrize("value", NOT_BOOLEAN)
@pytest.mark.parametrize("with_denominator", [True, False], ids=["with-denominator", "alone"])
def test_a_value_that_is_not_a_boolean_leaves_the_definition_unconfirmed(tmp_path, value, with_denominator):
    root = _root(tmp_path)
    answers = {"confirmed": value, **(DEN if with_denominator else {})}
    out = _apply(root, answers)  # never raises
    saved = _rate(root)
    assert out["status"] == "proposed" and saved["status"] == "proposed"
    assert "status_reason" not in saved
    assert saved["denominator"] == ("visits" if with_denominator else "qty")  # a denominator is stored as answered


@pytest.mark.parametrize("value", NOT_BOOLEAN)
def test_a_value_that_is_not_a_boolean_is_kept_word_for_word_and_reported_as_received(tmp_path, value):
    root = _root(tmp_path)
    answers = {"confirmed": value, **DEN}
    out = _apply(root, answers, quote=f"the reply was {value!r}")
    saved = _rate(root)
    assert saved["answered"] == value and type(saved["answered"]) is type(value)  # kept as given
    assert saved["history"][-1]["answers"]["confirmed"] == value
    assert saved["history"][-1]["quote"] == f"the reply was {value!r}" and "source" not in saved  # words: history only
    ev = out["confirmation"]
    assert ev["confirmed"] is None
    assert ev["received"] == {"field": "confirmed", "value": repr(value), "type": type(value).__name__}
    assert "boolean" in ev["note"]  # says only a boolean counts; it is evidence, not a judgement
    assert out["identities_with_old_denominator"] == [{"id": "amt", "uses": "qty", "denominator_now": "visits"}]


@pytest.mark.parametrize("word", ["no", "否", "yes", "是", "Yes"])
def test_a_word_beside_a_denominator_is_never_read_as_an_answer(tmp_path, word):
    # the reported failure: a "no" that came with a denominator was recorded as confirmed
    root = _root(tmp_path)
    out = _apply(root, {**DEN, "metric:rate_a:confirm_formula": word})
    assert out["status"] == "proposed" and _rate(root)["status"] == "proposed"
    assert _rate(root)["answered"] == word
    assert out["confirmation"]["received"]["field"] == "metric:rate_a:confirm_formula"
    assert out["confirmation"]["received"]["value"] == repr(word)


@pytest.mark.parametrize("word", ["no", "否", "yes", "是", "Yes"])
def test_the_same_word_on_the_plain_definition_question_is_not_an_answer_either(tmp_path, word):
    root = _root(tmp_path)
    out = _apply(root, {"metric:qty:confirm_definition": word}, metric="qty")
    assert "status" not in _saved(root)["metrics"]["qty"] and out["status"] is None
    assert out["confirmation"]["confirmed"] is None


def test_a_reply_that_is_only_a_denominator_is_not_a_confirmation(tmp_path):
    root = _root(tmp_path)
    out = _apply(root, dict(DEN))
    saved = _rate(root)
    assert saved["status"] == "proposed" and out["status"] == "proposed" and saved["denominator"] == "visits"
    assert "answered" not in saved
    assert out["confirmation"]["confirmed"] is None and out["confirmation"]["received"] is None
    assert "boolean" in out["confirmation"]["note"]


def test_no_answers_at_all_changes_nothing(tmp_path):
    root = _root(tmp_path)
    before = _rate(root)
    out = _apply(root, {})
    assert _rate(root)["status"] == "proposed" == out["status"] and _rate(root)["denominator"] == before["denominator"]
    assert out["confirmation"]["confirmed"] is None and out["confirmation"]["received"] is None


@pytest.mark.parametrize("quote", ["是", "yes", "否", "no", ZW])
def test_the_wording_of_the_reply_text_never_confirms_anything(tmp_path, quote):
    root = _root(tmp_path)
    out = _apply(root, dict(DEN), quote=quote)
    assert out["status"] == "proposed" and _rate(root)["history"][-1]["quote"] == quote and "source" not in _rate(root)


# ---------------------------------------------------------------- a real boolean is the only thing that counts


@pytest.mark.parametrize("with_denominator", [True, False], ids=["with-denominator", "alone"])
def test_true_confirms_and_the_reply_text_is_stored_verbatim(tmp_path, with_denominator):
    root = _root(tmp_path)
    out = _apply(root, {"confirmed": True, **(DEN if with_denominator else {})}, quote="否，不对——哦等等，是的")
    saved = _rate(root)
    assert out["status"] == "confirmed" and saved["status"] == "confirmed"
    assert saved["answered"] is True and saved["status_reason"]["en"]
    assert saved["source"]["quote"] == "否，不对——哦等等，是的"  # the text is for the reader; the field decided
    assert out["confirmation"]["confirmed"] is True
    assert out["confirmation"]["received"] == {"field": "confirmed", "value": "True", "type": "bool"}


@pytest.mark.parametrize("with_denominator", [True, False], ids=["with-denominator", "alone"])
def test_false_rejects_and_a_confirming_sounding_reply_text_does_not_change_that(tmp_path, with_denominator):
    root = _root(tmp_path)
    out = _apply(root, {"confirmed": False, **(DEN if with_denominator else {})}, quote="是的，确认")
    saved = _rate(root)
    assert out["status"] == "rejected" and saved["status"] == "rejected"
    assert saved["answered"] is False and "status_reason" not in saved
    assert saved["denominator"] == ("visits" if with_denominator else "qty")
    assert out["confirmation"]["confirmed"] is False


@pytest.mark.parametrize("key", ["metric:rate_a:confirm_formula", "metric:rate_a:confirm_definition", "confirm"])
def test_a_boolean_on_a_question_key_counts_exactly_like_the_confirmed_field(tmp_path, key):
    root = _root(tmp_path)
    out = _apply(root, {key: True, **DEN})
    assert out["status"] == "confirmed" and out["confirmation"]["received"]["field"] == key
    root2 = _root(tmp_path, "again")
    assert _apply(root2, {key: False})["status"] == "rejected"


def test_a_confirmed_field_about_another_metric_is_not_this_metrics_answer(tmp_path):
    root = _root(tmp_path)
    out = _apply(root, {"metric:qty:confirm_definition": True, **DEN})
    assert out["status"] == "proposed" and "status" not in _saved(root)["metrics"]["qty"]


def test_a_confirmation_leaves_a_stored_identity_alone_and_keeps_the_old_denominator_evidence(tmp_path):
    root = _root(tmp_path)
    before = _saved(root)["identities"]
    out = _apply(root, {"confirmed": True, **DEN})
    assert _saved(root)["identities"] == before
    assert out["identities_with_old_denominator"] == [{"id": "amt", "uses": "qty", "denominator_now": "visits"}]


def test_the_confirm_questions_offer_booleans_so_an_answer_can_be_passed_back_as_is():
    from types import SimpleNamespace
    ws = SimpleNamespace(lang="en", metrics=_saved_metrics())
    for metric in ("rate_a", "qty"):
        qs = metric_def.definition_questions(ws, metric)
        confirm = [q for q in qs if "confirm" in q["id"]]
        assert confirm
        for q in confirm:
            assert [o["value"] for o in q["options"]] == [True, False]
            assert q["suggested"] is True


def _saved_metrics():
    return {
        "qty": {"label": "Qty", "unit": "count"},
        "visits": {"label": "Visits", "unit": "count"},
        "rate_a": {"label": "Rate A", "kind": "ratio", "numerator": "amount", "denominator": "qty",
                   "status": "proposed"},
        "amount": {"label": "Amount", "unit": "currency"},
    }


# ---------------------------------------------------------------- the correction command (evolve) reads the same field


def _correct(root, **fields):
    return evolve.apply(root, {"type": "confirm_metric", "metric": "rate_a", "quote": "the reply", **fields},
                        today=dt.date(2026, 1, 2))


def _expect(res):
    return yaml.safe_load(open(res["regression"], encoding="utf-8").read())["expect"]


@pytest.mark.parametrize("word", ["no", "否", "yes", "是", "Yes", ZW])
def test_a_correction_with_a_denominator_and_a_word_does_not_confirm(tmp_path, word):
    # the denominator shortcut used to add a "yes" of its own, which also beat a "no" in the same answers
    root = _root(tmp_path)
    res = _correct(root, denominator="visits", quote=word, answers={"confirm": word})
    saved = _rate(root)
    assert saved["status"] == "proposed" and saved["denominator"] == "visits"
    assert not any(e.get("status_of") == "rate_a" for e in _expect(res))


def test_a_correction_with_only_a_denominator_does_not_confirm(tmp_path):
    root = _root(tmp_path)
    res = _correct(root, denominator="visits")
    assert _rate(root)["status"] == "proposed" and _rate(root)["denominator"] == "visits"
    assert {"metric_denominator": {"metric": "rate_a", "equals": "visits"}} in _expect(res)
    assert not any(e.get("status_of") == "rate_a" for e in _expect(res))


@pytest.mark.parametrize("value", NOT_BOOLEAN)
def test_a_correction_whose_confirmed_is_not_a_boolean_does_not_raise_or_confirm(tmp_path, value):
    root = _root(tmp_path)
    res = _correct(root, denominator="visits", confirmed=value)
    assert _rate(root)["status"] == "proposed" and _rate(root)["answered"] == value
    assert not any(e.get("status_of") == "rate_a" for e in _expect(res))


def test_a_correction_with_confirmed_true_confirms_and_records_what_must_stay_true(tmp_path):
    root = _root(tmp_path)
    res = _correct(root, denominator="visits", confirmed=True, quote="否，等一下，其实是的")
    assert _rate(root)["status"] == "confirmed" and _rate(root)["source"]["quote"] == "否，等一下，其实是的"
    assert {"status_of": "rate_a", "equals": "confirmed"} in _expect(res)


def test_a_correction_with_confirmed_false_rejects(tmp_path):
    root = _root(tmp_path)
    res = _correct(root, denominator="visits", confirmed=False, quote="yes")
    assert _rate(root)["status"] == "rejected" and _rate(root)["denominator"] == "visits"
    assert {"status_of": "rate_a", "equals": "rejected"} in _expect(res)


def test_a_boolean_inside_the_answers_of_a_correction_counts_too(tmp_path):
    root = _root(tmp_path)
    _correct(root, answers={"confirmed": True, **DEN})
    assert _rate(root)["status"] == "confirmed" and _rate(root)["denominator"] == "visits"
