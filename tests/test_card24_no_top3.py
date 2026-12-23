"""Card 24: the script must not cut the "most uncertain" list to 3 on the AI's behalf.

Fictional data only. Calling most_uncertain_items without `limit` returns every item; a positive int keeps
that many; anything else (0, negative, non-int) is an error that names the parameter and the value received.
"""

from __future__ import annotations

import pytest

from aib.card import card_definition_payload, most_uncertain_items
from aib.explore import render_card_yaml


def _model() -> dict:
    # 6 items over must_answer / families / relations, confidences deliberately mixed.
    return {
        "must_answer": {
            "q_alpha": {"definition": "alpha?", "confidence": "low"},
            "q_beta": {"definition": "beta?", "confidence": "high"},
            "q_gamma": {"definition": "gamma?", "confidence": "medium"},
        },
        "families": {
            "fam_one": {"definition": "one", "confidence": "low"},
            "fam_two": {"definition": "two", "confidence": "high"},
        },
        "relations": [{"a": "x", "b": "y", "confidence": "medium", "definition": "x vs y"}],
    }


def test_no_limit_returns_every_item():
    out = most_uncertain_items(_model())
    assert len(out) == 6
    assert {o["id"] for o in out} == {
        "must:q_alpha", "must:q_beta", "must:q_gamma", "family:fam_one", "family:fam_two", "relation:x~y",
    }


def test_no_limit_keeps_least_confident_first():
    out = most_uncertain_items(_model())
    confs = [o["confidence"] for o in out]
    assert confs == ["low", "low", "medium", "medium", "high", "high"]


def test_explicit_positive_int_keeps_that_many():
    assert len(most_uncertain_items(_model(), limit=2)) == 2
    assert len(most_uncertain_items(_model(), limit=1)) == 1
    assert len(most_uncertain_items(_model(), limit=6)) == 6
    assert len(most_uncertain_items(_model(), limit=50)) == 6


def test_explicit_limit_takes_the_head_of_the_full_list():
    full = most_uncertain_items(_model())
    assert most_uncertain_items(_model(), limit=4) == full[:4]


@pytest.mark.parametrize("bad", [0, -1, -3])
def test_non_positive_limit_is_an_error_naming_value(bad):
    with pytest.raises(ValueError) as e:
        most_uncertain_items(_model(), limit=bad)
    assert str(e.value) == f"limit 必须是正整数，收到：{bad}"


@pytest.mark.parametrize("bad", ["3", 2.5, True, [3]])
def test_non_int_limit_is_an_error_naming_value(bad):
    with pytest.raises(ValueError) as e:
        most_uncertain_items(_model(), limit=bad)
    assert str(e.value) == f"limit 必须是正整数，收到：{bad!r}"


def test_card_payload_lists_every_uncertain_item():
    payload = card_definition_payload(_model())
    assert len(payload["most_uncertain"]) == 6


def test_explore_card_section_lists_every_uncertain_item():
    card = render_card_yaml(_model(), depth="full", lang="en")
    sec = next(s for s in card["sections"] if s["id"] == "most_uncertain")
    assert len(sec["body"]) == 6


def test_explore_card_section_title_does_not_promise_three():
    card = render_card_yaml(_model(), depth="full", lang="en")
    sec = next(s for s in card["sections"] if s["id"] == "most_uncertain")
    assert "3" not in sec["title"]["en"] and "3" not in sec["title"]["zh"]
    assert "≤" not in sec["title"]["en"] and "≤" not in sec["title"]["zh"]


def test_explore_card_section_small_model_unchanged():
    m = {"must_answer": {"q_only": {"definition": "only?", "confidence": "low"}}}
    card = render_card_yaml(m, depth="full", lang="zh")
    sec = next(s for s in card["sections"] if s["id"] == "most_uncertain")
    assert [o["id"] for o in sec["body"]] == ["must:q_only"]
