"""The demo site does not call anything report.py no longer has, and does not read general_change.

Fictional data only. These tests exercise the site's own functions (page wording, case view) and
check by parsing the site's Python sources that every name it takes from aib.report exists there.
"""

from __future__ import annotations

import ast
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
sys.path.insert(0, str(SITE / "vendor"))
sys.path.insert(0, str(SITE))
sys.path.insert(0, str(ROOT / "skills" / "analyst-in-a-box" / "scripts"))

from aib import workspace  # noqa: E402

KINDS = workspace.SOURCE_KINDS  # a kind added there without a page label turns the tests below red
SAME_AS_KIND_IN_EN = {"document", "formula"}  # the English word is the kind name itself


def _module(name: str):
    return importlib.import_module(name)


# ----- pages_more: the knowledge page's source labels no longer come from aib.report -----

def test_pages_more_imports_with_the_current_aib_report():
    assert _module("pages_more").src_text({"kind": "user"}, "en")


@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("kind", KINDS)
def test_every_source_kind_has_a_label_in_both_languages(kind, lang):
    pm = _module("pages_more")
    assert kind in pm.SOURCE_LABEL[lang]
    assert pm.src_text({"kind": kind}, lang) == pm.SOURCE_LABEL[lang][kind]
    if lang == "zh" or kind not in SAME_AS_KIND_IN_EN:
        assert pm.SOURCE_LABEL[lang][kind] != kind, f"{lang} label for {kind} is not translated"


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_unmarked_source_and_unknown_kind_are_shown_as_given(lang):
    pm = _module("pages_more")
    assert pm.src_text(None, lang) == ("未标" if lang == "zh" else "not marked")
    assert pm.src_text({"kind": "made_up_kind"}, lang) == "made_up_kind"


def test_source_reference_is_appended_in_each_languages_brackets():
    pm = _module("pages_more")
    zh = pm.src_text({"kind": "document", "ref": "手册第 3 页"}, "zh")
    en = pm.src_text({"kind": "document", "ref": "manual p. 3"}, "en")
    assert zh.endswith("（手册第 3 页）")
    assert en.endswith(" (manual p. 3)")


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_entity_detail_page_rows_show_source_and_status(lang):
    pm = _module("pages_more")
    g = {"world": {"relations": [], "entities": {}}, "dimensions": {}}
    e = {"entity": "e1", "dimension": None, "label": {"zh": "某物", "en": "Thing"}, "external": True,
         "source": {"kind": "inferred"}, "status": "proposed"}
    detail = pm.entity_detail(g, e, lang)
    rows = dict(detail["rows"])
    D = pm.W[lang]["detail"]
    assert rows[D["source"]] == pm.src_text({"kind": "inferred"}, lang)
    assert rows[D["status"]] == pm.W[lang]["status"]["proposed"]


# ----- every name the site takes from aib.report exists there (structure check) -----

def test_site_sources_only_use_names_that_aib_report_has():
    report = _module("aib.report")
    bad = []
    for path in sorted(SITE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module_aliases = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "aib.report":
                bad += [f"{path.name}:{node.lineno} {a.name}" for a in node.names if not hasattr(report, a.name)]
            if isinstance(node, ast.ImportFrom) and node.module == "aib":
                module_aliases |= {a.asname or a.name for a in node.names if a.name == "report"}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id in module_aliases and not hasattr(report, node.attr)):
                bad.append(f"{path.name}:{node.lineno} report.{node.attr}")
    assert bad == [], bad


# ----- build.py: the case view does not read general_change -----

class _Watched(dict):
    """A narrative that records every key the site asks for."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.asked: list = []

    def get(self, key, default=None):
        self.asked.append(key)
        return super().get(key, default)

    def __getitem__(self, key):
        self.asked.append(key)
        return super().__getitem__(key)

    def __contains__(self, key):
        self.asked.append(key)
        return super().__contains__(key)


def _case(kind: str, narrative: dict) -> dict:
    state = {
        "metric": "revenue", "slots": [], "cuts": [], "horizontal": [], "checks": [], "quality": {}, "gaps": [], "to_confirm": [],
        "qualify": {"total_base": 100.0, "total_cur": 110.0, "current_change": 0.1, "history_n": 0,
                    "history_basis": {"left_out_for_holidays": []}, "calendar": None},
        "narrative": narrative, "verdict_unusual": {"then": {"verdict": "usual"}}, "charts": {
            "daily": {"current": [10.0, 11.0], "base": [9.0, 10.0]},
            "range": {"history": [], "current_change": 0.1, "usual_range": [-0.1, 0.1], "unusual_below": -0.2, "unusual_above": 0.2},
        },
        "current": ["2026-01-08", "2026-01-14"], "base": ["2026-01-01", "2026-01-07"], "config": {"base": "previous"}, "filters": {},
    }
    labels = {"dimensions": {}, "metrics": {"revenue": {"zh": "收入", "en": "Revenue"}}, "values": {}}
    return {"state": state, "labels": labels, "kind": kind, "question": "q", "entries": {}}


@pytest.mark.parametrize("kind", ["external", "additive", "ratio"])
def test_case_view_keeps_the_case_kind_whatever_the_narrative_carries(kind):
    build = _module("build")
    narrative = _Watched({"general_change": True, "distribution": []})
    view, _charts = build.case_view("fictional", _case(kind, narrative), {"unusual_z": 3.0})
    assert view["kind"] == kind


def test_case_view_never_asks_the_narrative_for_general_change():
    build = _module("build")
    narrative = _Watched({"general_change": True, "distribution": []})
    build.case_view("fictional", _case("additive", narrative), {"unusual_z": 3.0})
    assert "general_change" not in narrative.asked
    assert narrative.asked, "the narrative was never read, so this check proves nothing"
