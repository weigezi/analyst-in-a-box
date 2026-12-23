"""The site never writes "other N groups" without opening it: every collapsed group is listed with its amount and share.

Pure fictional data. No default cut: a level with no drill shows every group, not the first two. The collapsed
"other" of a tree level carries items (label, amount, share) that add up to its amount, and the page lists them.
Not covered here (needs the waterfall step list with merged[] from the card that adds it): the chart rows of a
per-dimension waterfall.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
sys.path.insert(0, str(SITE / "vendor"))
sys.path.insert(0, str(SITE))

import build  # noqa: E402

KEYS = ["a", "b", "c", "d", "e"]
DELTAS = [50.0, -30.0, 20.0, -10.0, 5.0]
TOTAL = sum(DELTAS)


def _labels() -> build.Labels:
    vals = {k: {"zh": "组" + k.upper(), "en": "Group " + k.upper()} for k in KEYS}
    return build.Labels({"labels": {
        "values": {"d1": vals, "d2": {"x": {"zh": "子X", "en": "Sub X"}, "y": {"zh": "子Y", "en": "Sub Y"}}},
        "dimensions": {"d1": {"zh": "维度一", "en": "Dim one"}, "d2": {"zh": "维度二", "en": "Dim two"}},
        "metrics": {},
    }})


def _additive(dimension, path, keys, deltas):
    total = sum(deltas)
    abs_sum = sum(abs(d) for d in deltas)
    segs = [{"key": k, "delta": d, "growth": d / 100.0, "abs_share": abs(d) / abs_sum, "share": d / total}
            for k, d in zip(keys, deltas)]
    return {"path": path, "dimension": dimension, "decision": {"then": {"action": "stop", "reason": None}},
            "result": {"operator": "additive", "segments": segs, "total_delta": total}}


def _no_drill_state():
    return {"cuts": [_additive("d1", [], KEYS, DELTAS)], "slots": []}


def _one_drilled_state():
    child = _additive("d2", [["d1", "a"]], ["x", "y"], [30.0, 20.0])
    return {"cuts": [_additive("d1", [], KEYS, DELTAS), child], "slots": []}


def test_a_level_without_a_drill_shows_every_group_not_the_first_two():
    out = build.cut_tree(_no_drill_state(), _labels(), {})
    assert [g["key"] for g in out["groups"]] == KEYS
    assert out["rest"] is None
    build.assert_tree_closes(out, "t")


def test_the_collapsed_rest_lists_every_group_with_its_amount_and_share():
    out = build.cut_tree(_one_drilled_state(), _labels(), {})
    assert [g["key"] for g in out["groups"]] == ["a"]
    rest = out["rest"]
    assert rest["n"] == 4
    items = {it["key"]: it for it in rest["items"]}
    assert set(items) == {"b", "c", "d", "e"} and len(rest["items"]) == rest["n"]
    for k, d in zip(KEYS, DELTAS):
        if k == "a":
            continue
        assert items[k]["amount"] == pytest.approx(d)
        assert items[k]["share"] == pytest.approx(d / TOTAL)
        assert items[k]["label"]["zh"] == "组" + k.upper()
    assert sum(it["amount"] for it in rest["items"]) == pytest.approx(rest["amount"])
    build.assert_tree_closes(out, "t")


def test_a_rest_whose_items_do_not_add_up_to_its_amount_fails_the_closure_check():
    out = build.cut_tree(_one_drilled_state(), _labels(), {})
    out["rest"]["items"][0]["amount"] += 1.0
    with pytest.raises(AssertionError):
        build.assert_tree_closes(out, "t")


def test_the_tree_page_writes_every_collapsed_group_with_its_share():
    out = build.cut_tree(_one_drilled_state(), _labels(), {})
    env = build.make_env()
    v = {"unit": "currency", "dp": 0, "currency": "CNY", "cuts": out}
    for zh in (True, False):
        tpl = env.from_string('{% import "_tree.html.j2" as tree with context %}{{ tree.cut_level(L, v) }}')
        html = tpl.render(L=out, v=v, zh=zh, lang="zh" if zh else "en")
        for k in ("b", "c", "d", "e"):
            assert ("组" + k.upper() if zh else "Group " + k.upper()) in html, k
        for it in out["rest"]["items"]:
            assert build.f_pct(it["share"], 0, False) in html


def _sides_state():
    seg = lambda key, total: {  # noqa: E731
        "key": key, "total": total, "growth_a": 0.1, "growth_b": 0.05, "mix": total / 2, "performance": total / 2,
        "share": total / 0.10}
    segs = [seg("a", 0.04), seg("b", 0.03), seg("c", 0.02), seg("d", 0.01)]
    cut = {"path": [], "dimension": "d1", "side_dimension": "d1", "sides": ["a", "b"],
           "decision": {"then": {"action": "stop", "reason": None}},
           "result": {"operator": "second_order_sides", "segments": segs, "top1_key": "a", "sides": ["a", "b"],
                      "growth_a": 0.1, "growth_b": 0.05, "gap": 0.10, "mix_total": 0.05, "performance_total": 0.05}}
    child = {"path": [["d1", "a"]], "dimension": "d2", "side_dimension": "d2", "sides": ["x", "y"],
             "decision": {"then": {"action": "stop", "reason": None}},
             "result": {"operator": "second_order_sides", "segments": [seg("x", 0.04)], "top1_key": "x",
                        "sides": ["x", "y"], "growth_a": 0.1, "growth_b": 0.05, "gap": 0.04,
                        "mix_total": 0.02, "performance_total": 0.02}}
    return {"cuts": [cut, child], "slots": []}


def test_the_second_order_chart_rest_row_carries_the_collapsed_groups():
    tree = build.cut_tree(_sides_state(), _labels(), {})
    assert tree["rest"]["n"] == 3 and len(tree["rest"]["items"]) == 3
    s = {"metric": "m", "current": ["2026-10-19", "2026-10-25"], "narrative": {}, "qualify": {}, "charts": {
        "daily": {"current": [], "base": []},
        "range": {"history": [], "current_change": 0.0, "usual_range": [0.0, 0.0], "unusual_below": 0.0, "unusual_above": 0.0}}}
    rows = build.chart_specs("c", s, _labels(), "ratio", 2, tree)["c.waterfall"]["rows"]
    others = [r for r in rows if r.get("kind") == "others"]
    assert len(others) == 1 and others[0]["n"] == 3
    assert [it["key"] for it in others[0]["items"]] == [it["key"] for it in tree["rest"]["items"]]
    assert all("share" in it and "amount" in it for it in others[0]["items"])


def test_the_chart_script_draws_the_items_of_an_others_row():
    src = (SITE / "assets" / "charts.js").read_text(encoding="utf-8")
    assert "c-others-list" in src and "r.items" in src
