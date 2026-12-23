"""The site reads the report from `draw`'s output and the check tools' output; nothing of the retired run is left.

Public data only: tests/fixtures/site_draw is a copy of the integration public run's report blocks and check results.
"""

from __future__ import annotations

import ast
import inspect
import json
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

import sitedata  # noqa: E402

CHECK_FILES = ("chk_closes", "chk_main_chart", "chk_reconcile", "chk_shares")


@pytest.fixture
def ws(tmp_path):
    dst = tmp_path / "ws"
    shutil.copytree(FIX, dst)
    return dst


def _fixture_rows():
    rows = []
    for name in sorted(CHECK_FILES):
        rows.append({"check": name, **json.loads((FIX / "flow" / f"{name}.out.json").read_text(encoding="utf-8"))})
    return rows


def _func(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{path.name} has no function {name}")


# ---- sitedata calls draw; problems fail the build ----

def test_draw_report_draws_both_languages_from_the_workspace(ws):
    out = sitedata.draw_report(ws)
    assert out["problems"] == []
    assert out["sections"] == {"zh": 4, "en": 4}
    assert out["charts"] == {"zh": 4, "en": 4}
    for lang in ("zh", "en"):
        assert (ws / f"report.{lang}.html").is_file()
        assert (ws / f"report.{lang}.md").is_file()


def test_draw_report_calls_draw_with_lang_both():
    fn = _func(SITE / "sitedata.py", "draw_report")
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
             and (getattr(n.func, "id", None) == "draw" or getattr(n.func, "attr", None) == "draw")]
    assert calls, "draw_report does not call draw"
    assert any(k.arg == "lang" and isinstance(k.value, ast.Constant) and k.value.value == "both"
               for c in calls for k in c.keywords)


def test_a_problem_from_draw_fails_the_build_and_is_printed(ws, capsys):
    p = ws / "report_blocks.zh.json"
    blocks = json.loads(p.read_text(encoding="utf-8"))
    del blocks["章节"][0]["图"][0]["基期"]
    p.write_text(json.dumps(blocks, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(RuntimeError):
        sitedata.draw_report(ws)
    shown = capsys.readouterr()
    assert "基期" in shown.out + shown.err
    assert "report_blocks.zh.json" in shown.out + shown.err


def test_a_missing_blocks_file_fails_the_build(ws, capsys):
    (ws / "report_blocks.en.json").unlink()
    with pytest.raises(RuntimeError):
        sitedata.draw_report(ws)
    shown = capsys.readouterr()
    assert "report_blocks.en.json" in shown.out + shown.err


def test_collect_draws_before_anything_else_and_fails_on_problems(ws):
    (ws / "report_blocks.zh.json").unlink()
    with pytest.raises(RuntimeError):
        sitedata.collect(ws)


def test_read_checks_returns_the_check_results_as_written(ws):
    assert sitedata.read_checks(ws) == _fixture_rows()


def test_read_checks_fails_when_the_workspace_has_no_check_results(ws):
    shutil.rmtree(ws / "flow")
    with pytest.raises(FileNotFoundError):
        sitedata.read_checks(ws)


@pytest.mark.parametrize("fn", ["draw_report", "read_checks", "collect"])
def test_the_workspace_path_is_given_and_has_no_default(fn):
    param = inspect.signature(getattr(sitedata, fn)).parameters["ws"]
    assert param.default is inspect.Parameter.empty


def test_build_takes_the_workspace_with_no_default():
    import build

    assert inspect.signature(build.build).parameters["ws"].default is inspect.Parameter.empty


# ---- no run, no runs directory, no fixed data path (in the new code path) ----

@pytest.mark.parametrize("fn", ["draw_report", "read_checks"])
def test_the_new_path_does_not_use_run_or_runs(fn):
    node = _func(SITE / "sitedata.py", fn)
    names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    attrs = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
    strings = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert "run" not in names | attrs
    assert not any("runs" in s for s in strings)


def test_sitedata_has_no_fixed_path_to_the_integration_public_run():
    text = (SITE / "sitedata.py").read_text(encoding="utf-8")
    assert "e2e-public" not in text and "集成" not in text


# ---- the appendix reads the check results' own fields ----

OLD_FIELDS = ("status", "level", "robust_z", "tier")


def test_appendix_source_does_not_name_the_four_old_fields():
    text = (SITE / "templates" / "_appendix.html.j2").read_text(encoding="utf-8")
    for word in OLD_FIELDS:
        assert not re.search(rf"\b{word}\b", text), word


@pytest.mark.parametrize("zh", [True, False])
def test_appendix_shows_the_check_fields_as_given_and_judges_nothing(zh):
    import build

    rows = _fixture_rows()
    html = build.make_env().get_template("_appendix.html.j2").render(
        v={"checks": rows}, zh=zh, data={"meta": {"git_head": "test"}})
    for r in rows:
        assert r["check"] in html
        for key in ("got", "want", "gap", "closed"):
            assert str(r[key]) in html, (r["check"], key)
    assert "add:market" in html  # the labels of chk_closes, as written
    assert "pass" not in html.lower().replace("r-appendix", "")
    assert "通过" not in html


# ---- things that are gone ----

def test_base_vs_cut_report_lines_is_gone():
    name = "base_vs_cut_" + "report_lines"
    assert not (SITE / "diagrams" / f"{name}.py").exists()
    assert not (SITE / "assets" / f"{name}.png").exists()
    hits = []
    for base in (SITE, ROOT / "tests", ROOT / "tools", ROOT / ".github"):
        for p in base.rglob("*"):
            if p.is_file() and "vendor" not in p.parts and p.suffix in (".py", ".j2", ".md", ".mjs", ".yml", ".yaml", ".html", ".json", ".toml"):
                if name in p.read_text(encoding="utf-8", errors="ignore") and p.name != Path(__file__).name:
                    hits.append(str(p.relative_to(ROOT)))
    assert hits == []


def test_the_general_change_tagging_and_template_are_gone():
    assert not (SITE / "templates" / "_r_general.html.j2").exists()
    text = (SITE / "build.py").read_text(encoding="utf-8")
    for word in ("labeled_dist", "dim_for_dist", 'narr["distribution"]', "general-change"):
        assert word not in text, word
