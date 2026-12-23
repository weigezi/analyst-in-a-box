"""Site v1 (Chef's decision): the build makes the home page, the intake page and the public-data page, and nothing else.

The state-machine page is deleted. The store cases, the adversarial block and the learning block are offline: no page,
no navigation entry, no data collected. The build cannot run end to end yet (demo/intake/run_intake.py still calls the
retired run), so these tests drive build.build() with the data layer and the renderer stubbed and read what it asks to write.

Fictional data only.
"""

from __future__ import annotations

import inspect
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
FIX = ROOT / "tests" / "fixtures" / "site_draw" / "ws"
sys.path.insert(0, str(SITE / "vendor"))
sys.path.insert(0, str(SITE))
sys.path.insert(0, str(ROOT / "skills" / "analyst-in-a-box" / "scripts"))

import build  # noqa: E402
import pages_more  # noqa: E402
import sitedata  # noqa: E402

EXPECTED = {"index.html", "reports/public.html", "reports/public.case.html", "intake.html"}
EXPECTED_BOTH = EXPECTED | {"en/" + p for p in EXPECTED}


def _v1_data():
    state = {"verdict_unusual": {"then": {"verdict": "within_usual_range"}}, "qualify": {"current_change": 0.01},
             "current": ["2026-10-19", "2026-10-25"]}
    return {
        "report": {"files": [], "sections": {"zh": 1, "en": 1}, "charts": {"zh": 0, "en": 0}, "problems": []},
        "checks": [],
        "meta": {"git_head": "test", "engine_has_uncommitted_changes": False, "skill_version": "0"},
        "derived_fields": {},
        "intake": {"draft": {"tables": [{}, {}], "questions": [{}, {}, {}]}, "formation": {"counts": {}}},
        "public": {"state": state, "labels": {}, "source": {"invoices": 5}, "html_reports": {"zh": "<p>z</p>", "en": "<p>e</p>"}},
        "world": {"params": []},
    }


@pytest.fixture
def ws(tmp_path):
    dst = tmp_path / "ws"
    shutil.copytree(FIX, dst)
    return dst


@pytest.fixture
def built(tmp_path, monkeypatch):
    """build.build() with the data layer and the renderer stubbed; returns (what was written, dist dir)."""
    dist = tmp_path / "dist"
    asked = []

    def fake_render(env, template, ctx, extra):
        asked.append(template)
        (dist / ctx["out"]).parent.mkdir(parents=True, exist_ok=True)
        (dist / ctx["out"]).write_text("<html></html>", encoding="utf-8")
        return ctx["out"]

    monkeypatch.setattr(sitedata, "collect", lambda ws: _v1_data())
    monkeypatch.setattr(build, "DIST", dist)
    monkeypatch.setattr(build, "ROOT", tmp_path)  # build() prints DIST relative to ROOT
    monkeypatch.setattr(build, "case_view", lambda cid, case, params, entries=None: ({"id": cid}, {}))
    monkeypatch.setattr(build, "render", fake_render)
    monkeypatch.setattr(build, "make_env", lambda: type("E", (), {"globals": {}})())
    monkeypatch.setattr(build, "write_package", lambda: {"name": "x.zip", "kb": 1, "version": "0"})
    monkeypatch.setattr(build, "write_assets", lambda data, charts: None)
    monkeypatch.setattr(pages_more, "intake_context", lambda data, lang: {})
    written = build.build(Path("unused"))
    return written, dist, asked


# ---- the build writes only home, public and intake ----

def test_the_build_writes_only_the_home_public_and_intake_pages(built):
    written, dist, _ = built
    assert set(written) == EXPECTED_BOTH
    on_disk = {str(p.relative_to(dist)) for p in dist.rglob("*.html")}
    assert on_disk == EXPECTED_BOTH


def test_the_build_asks_for_no_template_of_an_offline_or_deleted_page(built):
    _, _, asked = built
    assert set(asked) == {"home.html.j2", "public.html.j2", "intake.html.j2"}


def test_the_navigation_links_only_to_pages_the_build_writes(built):
    assert {i["key"] for i in build.NAV} == {"intake", "reports"}
    paths = [i["path"] for i in build.NAV] + [r["path"] for r in build.NAV_REPORTS]
    assert paths and all(p in EXPECTED for p in paths), paths


def test_collect_gathers_only_intake_and_public_and_the_draw_output(ws, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("an offline block was collected")

    for name in ("store_cases", "adversarial", "learning"):
        monkeypatch.setattr(sitedata, name, boom)
    monkeypatch.setattr(sitedata, "intake", lambda: {"i": 1})
    monkeypatch.setattr(sitedata, "public", lambda tmp: {"p": 1})
    monkeypatch.setattr(sitedata, "world_stats", lambda: {"params": []})
    monkeypatch.setattr(sitedata, "meta", lambda: {"git_head": "t"})
    data = sitedata.collect(ws)
    assert set(data) == {"report", "checks", "meta", "derived_fields", "intake", "public", "world"}


def test_the_home_page_renders_from_intake_and_public_data_alone():
    data = _v1_data()
    env = build.make_env()
    env.globals["skill_package"] = {"name": "x.zip", "kb": 1, "version": "0"}
    env.globals["site_meta"] = {**data["meta"], "font": "IBM Plex Sans", "footer": {"zh": "f", "en": "f"}}
    extra = {"views": {}} if "views" in inspect.signature(build.home_view).parameters else {}
    for lang in ("zh", "en"):
        ctx = build.page_ctx("index.html", lang, "home")
        html = env.get_template("home.html.j2").render({"h": build.home_view(data, **extra), "data": data, **ctx})
        assert "<html" in html


# ---- the state machine is gone ----

def test_the_state_machine_page_and_its_code_are_deleted():
    import graphdata

    assert not hasattr(graphdata, "state_machine")
    assert not hasattr(pages_more, "arch_context") and not hasattr(pages_more, "AW")
    assert not (SITE / "templates" / "architecture.html.j2").exists()
    for f in SITE.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        for word in ("state_machine", "TRANSITIONS", "architecture.html"):
            assert word not in text, (f.name, word)
    assert "architecture" not in {i["key"] for i in build.NAV}
    assert "architecture.html" not in [p[0] for p in pages_more.PAGES]


def test_the_pages_that_stay_do_not_link_to_pages_that_are_gone():
    gone = re.compile(r'href="[^"]*(graph|learning|architecture|revenue_last_week|east_last_week|aov_last_week|june_price_volume|app_vs_web)\.html"')
    for name in ("home", "intake", "public", "base"):
        text = (SITE / "templates" / f"{name}.html.j2").read_text(encoding="utf-8")
        assert not gone.search(text), name
