"""The demo site does not read the removed larger_effect / structure_split fields and still renders without them."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
sys.path.insert(0, str(SITE / "vendor"))
sys.path.insert(0, str(SITE))

import build  # noqa: E402
import pages_more  # noqa: E402

SOURCE_SUFFIXES = {".py", ".j2", ".js", ".html"}
SKIP_DIRS = {"vendor", "dist", "__pycache__", "node_modules"}
READS = re.compile(r"larger_effect|structure_split|\bLARGER\b|\[\"larger\"\]|\['larger'\]|\.larger\b|\blarger=|\"larger\":")


def _site_sources():
    for path in sorted(SITE.rglob("*")):
        if path.is_file() and path.suffix in SOURCE_SUFFIXES and not (set(path.relative_to(SITE).parts) & SKIP_DIRS):
            yield path


def _labels() -> build.Labels:
    return build.Labels({"labels": {
        "values": {"d1": {"a": {"zh": "甲", "en": "A"}, "b": {"zh": "乙", "en": "B"}}},
        "dimensions": {"d1": {"zh": "维度", "en": "Dim"}},
        "metrics": {},
    }})


def _divisive_cut() -> dict:
    seg = lambda key, total: {  # noqa: E731
        "key": key, "total": total, "structure": total / 2, "rate": total / 2, "interaction": 0.0,
        "rate_base": 1.0, "rate_cur": 2.0, "weight_base": 0.5, "weight_cur": 0.5,
    }
    return {"path": [], "dimension": "d1", "decision": {"then": {"action": "stop", "reason": None}}, "result": {
        "operator": "divisive", "segments": [seg("a", 4.0), seg("b", 1.0)], "top1_key": "a",
        "structure_total": 2.5, "rate_total": 2.5, "interaction_total": 0.0, "rate_delta": 5.0,
    }}


def _sides_cut() -> dict:
    seg = lambda key, total: {  # noqa: E731
        "key": key, "total": total, "growth_a": 0.1, "growth_b": 0.05, "mix": total / 2, "performance": total / 2,
    }
    return {"path": [], "dimension": "d1", "side_dimension": "d1", "sides": ["a", "b"], "decision": {"then": {"action": "stop", "reason": None}},
            "result": {"operator": "second_order_sides", "segments": [seg("a", 0.03), seg("b", 0.01)], "top1_key": "a",
                       "sides": ["a", "b"], "growth_a": 0.1, "growth_b": 0.05, "gap": 0.04,
                       "mix_total": 0.02, "performance_total": 0.02}}


# ----- should trigger: nothing reads the removed fields, and the page still builds without them -----

def test_site_sources_do_not_name_the_removed_fields():
    hits = []
    for path in _site_sources():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if READS.search(line):
                hits.append(f"{path.relative_to(SITE)}:{n}")
    assert hits == [], hits


def test_divisive_cut_level_builds_without_larger_effect():
    out = build.cut_tree({"cuts": [_divisive_cut()], "slots": []}, _labels(), {})
    assert out["op"] == "divisive"
    assert out["structure"] == 2.5 and out["rate"] == 2.5
    assert "larger" not in out


def test_sides_cut_level_builds_without_larger_effect():
    out = build.cut_tree({"cuts": [_sides_cut()], "slots": []}, _labels(), {})
    assert out["op"] == "second_order_sides"
    assert out["mix"] == 0.02 and out["performance"] == 0.02
    assert "larger" not in out


def test_pvm_branch_renders_without_larger_effect():
    env = build.make_env()
    module = env.get_template("_tree.html.j2").make_module({"zh": False, "lang": "en"})
    p = {"dimension_label": {"zh": "维度", "en": "Dim"}, "volume_total": 3.0, "price_total": 2.0, "mix_total": 1.0,
         "quantity_base": 10, "quantity_cur": 12}
    v = {"unit": "currency", "dp": 0, "currency": "CNY"}
    html = str(module.pvm_branch(p, v))
    assert "How much sold" in html and "At what price" in html and "What was sold" in html
    assert 'class="tr-node on"' not in html


def test_cut_level_renders_without_a_larger_line():
    env = build.make_env()
    module = env.get_template("_tree.html.j2").make_module({"zh": False, "lang": "en"})
    level = {"dimension": {"zh": "维度", "en": "Dim"}, "n_groups": 2, "reason": None, "groups": [], "rest": None, "separate": [], "op": "divisive"}
    v = {"unit": "currency", "dp": 0, "currency": "CNY", "cuts": {"sides": []}}
    html = str(module.cut_level(level, v))
    assert "By dim, 2 groups." in html
    assert "led" not in html


def test_pvm_step_text_has_no_larger_part_verdict():
    g = {"tree": {"nodes": {"q": {"label": {"zh": "订单", "en": "Orders"}}, "m": {"label": {"zh": "营收", "en": "Revenue"}}}},
         "dimensions": {"d1": {"zh": "维度", "en": "Dim"}},
         "ws": type("WS", (), {"metrics": {"m": {"unit": "currency"}}})()}
    p = {"labels": {"values": {}, "slots": {}}, "metric": "m", "entries": {}, "steps": [
        {"kind": "pvm", "metric": "m", "dimension": "d1", "quantity": "q", "total": 6.0, "volume": 3.0, "price": 2.0, "mix": 1.0,
         "quantity_growth": 0.1}]}
    for lang in ("en", "zh"):
        steps = pages_more.path_steps(g, p, lang)
        assert len(steps) == 1
        assert "larger part" not in steps[0][1] and "占大头" not in steps[0][1]


# ----- should not trigger -----

def test_other_cut_fields_are_still_carried_to_the_page():
    out = build.cut_tree({"cuts": [_divisive_cut()], "slots": []}, _labels(), {})
    assert out["total"] == 5.0
    assert [g["key"] for g in out["groups"]] == ["a", "b"]
