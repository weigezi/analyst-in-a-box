"""The demo site does not call anything report.py no longer has, and does not read general_change.

Fictional data only. These tests exercise the site's own functions (page wording, case view) and
import every site module and run the ones that use aib.report on invented data.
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

@pytest.mark.parametrize("name", ["build", "graphdata", "pages_more", "sitedata"])
def test_every_site_module_imports_with_the_current_aib_report(name):
    # Run for real (not read as text): a name the site takes from aib.report that report.py no longer has
    # stops the import. Names used inside functions are covered by the tests below that call those functions.
    assert _module(name) is not None



# ----- real runs: the site functions that use aib.report, run on invented data -----

class _FictionalWorkspace:
    dimensions = {"channel": {"label": {"zh": "渠道", "en": "Channel"}}, "region": {"label": "Region"}}
    metrics = {"revenue": {"label": {"zh": "收入", "en": "Revenue"}}}


class _FictionalWorld:
    entities = {"e1": {"label": {"zh": "网店", "en": "Web shop"}}}

    def entity_for(self, dim, key):
        return "e1" if (dim, key) == ("channel", "web") else None


def test_sitedata_labels_are_built_for_real_with_the_current_aib_report():
    # sitedata is the one site module that takes names from aib.report (seg_label, slot_label). This calls them.
    sd = _module("sitedata")
    state = {
        "cuts": [{"dimension": "channel", "result": {"segments": [{"key": "web"}, {"key": "app"}, {"key": ""}]}}],
        "filters": {},
        "slots": [{"id": "s1", "dimension": "region", "value": "north", "path": [["channel", "web"]], "citations": []}],
        "charts": {},
    }
    got = sd.labels_for(_FictionalWorkspace(), _FictionalWorld(), state)
    assert got["values"]["channel"] == {"web": {"zh": "网店", "en": "Web shop"}, "app": {"zh": "app", "en": "app"},
                                         "": {"zh": "(空)", "en": "(blank)"}}
    assert got["values"]["region"] == {"north": {"zh": "north", "en": "north"}}
    assert got["slots"] == {"s1": {"zh": "渠道=网店 → Region=north", "en": "Channel=Web shop → Region=north"}}
    assert got["metrics"] == {"revenue": {"zh": "收入", "en": "Revenue"}}


def test_graphdata_layout_helpers_run_and_give_known_answers():
    # graphdata does not use aib.report; its layout helpers are run here so that a name used only inside a
    # function body (which importing the module cannot show) still fails when the function runs.
    g = _module("graphdata")
    assert g.lines("", 12, 100) == 0 and g.lines("ab cd", 10, 1000) == 1 and g.lines("字" * 10, 10, 50) == 3
    boxes = [{"want": 50, "h": 20}, {"want": 50, "h": 20}]
    g.resolve(boxes, 10)
    assert [b["y"] for b in boxes] == [25, 55]
    a, b = {"x": 0, "y": 0, "w": 10, "h": 10}, {"x": 110, "y": 50, "w": 10, "h": 10}
    assert g.curve(a, b) == {"d": "M10.0,5.0 C60.0,5.0 60.0,55.0 110.0,55.0"}
    assert g.curve(b, a) == g.curve(a, b)


def test_pages_more_helper_functions_run_for_real_in_both_languages():
    pm = _module("pages_more")
    assert pm.src_text({"kind": "user", "ref": "x"}, "en").endswith(" (x)") and pm.src_text({"kind": "user", "ref": "x"}, "zh").endswith("（x）")
    assert pm.join(["a", "b", "c"], "en") == "a, b and c" and pm.join(["a", "b", "c"], "zh") == "a、b、c"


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
