"""The home page does not write about pages that are not built.

v1 builds the home, public-data and intake pages only (see tests/test_site_v1_pages.py). The graph page, the learning
page and the architecture page are offline or deleted, so no design text on the home page may describe them, in either
language. Fictional data only.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
sys.path.insert(0, str(SITE / "vendor"))
sys.path.insert(0, str(SITE))
sys.path.insert(0, str(ROOT / "skills" / "analyst-in-a-box" / "scripts"))

import build  # noqa: E402

# Words that only the offline pages' design text uses.
OFFLINE_WORDS = {
    "zh": ["业务知识图谱", "知识图", "结构层", "人的纠偏进入知识", "它怎么学", "怎么搭的"],
    "en": ["Business knowledge graph", "knowledge graph", "structure layer", "structure-layer", "A correction becomes knowledge",
           "How it learns", "How it is built"],
}
GONE_PAGE = re.compile(r"(graph|learning|architecture|revenue_last_week|east_last_week|aov_last_week|june_price_volume|app_vs_web)\.html")


def _data():
    state = {"verdict_unusual": {"then": {"verdict": "within_usual_range"}}, "qualify": {"current_change": 0.01},
             "current": ["2026-10-19", "2026-10-25"]}
    return {"meta": {"git_head": "test", "engine_has_uncommitted_changes": False, "skill_version": "0"},
            "intake": {"draft": {"tables": [{}, {}], "questions": [{}, {}, {}]}, "formation": {"counts": {}}},
            "public": {"state": state, "labels": {}, "source": {"invoices": 5}, "html_reports": {}},
            "world": {"params": []}}


def _home(lang):
    data = _data()
    env = build.make_env()
    env.globals["skill_package"] = {"name": "x.zip", "kb": 1, "version": "0"}
    env.globals["site_meta"] = {**data["meta"], "font": "IBM Plex Sans", "footer": {"zh": "f", "en": "f"}}
    ctx = build.page_ctx("index.html", lang, "home")
    return env.get_template("home.html.j2").render({"h": build.home_view(data), "data": data, **ctx})


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_the_home_page_does_not_mention_pages_that_are_not_built(lang):
    html = _home(lang)
    for word in OFFLINE_WORDS[lang]:
        assert word not in html, word


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_the_home_page_does_not_link_to_pages_that_are_not_built(lang):
    assert not GONE_PAGE.search(_home(lang))
