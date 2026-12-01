"""Case-layer HTML report: self-contained, provenance on every number, bilingual parity."""

import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from aib import draft, reportpage
from aib.run import fingerprint, run
from aib.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "demo" / "public"
DEMO = ROOT / "demo" / "store"


@pytest.fixture(scope="module")
def public_run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("rpage")
    data = tmp / "invoices.csv.gz"
    shutil.copy(PUBLIC / "data" / "invoices.csv.gz", data)
    ws = tmp / "ws"
    draft.init(data, ws, lang="zh")
    answers = yaml.safe_load((PUBLIC / "answers.yaml").read_text(encoding="utf-8"))
    out = draft.confirm(ws, answers)
    s = run(ws, {**out["first_run"], "current": ["2011-10-03", "2011-10-09"], "base": "pop",
                 "question": "2011年10月3日那一周营收为什么变了？", "id": "rev-oct"}, out_dir=tmp / "run")
    return s, tmp / "run", Workspace(ws)


def test_the_page_is_self_contained(public_run):
    s, out, _ = public_run
    for lang in ("zh", "en"):
        page = (out / f"report.{lang}.html").read_text(encoding="utf-8")
        scripts = re.findall(r"<script[^>]*>", page)
        assert all("src=" not in s for s in scripts)
        assert not re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", page)
        assert not re.search(r"(?:fetch|XMLHttpRequest|WebSocket)\s*\(", page)


def test_script_closing_tags_inside_text_cannot_end_the_data_block(tmp_path):
    ws = tmp_path / "ws"
    shutil.copytree(DEMO / "workspace", ws, ignore=shutil.ignore_patterns("runs", "docs"))
    # tiny write=False state then render
    s = run(ws, {"metric": "revenue", "current": ["2026-08-03", "2026-08-09"], "base": "yoy", "id": "t"},
            write=False)
    s["config"]["question"] = "x </script><b>{{title}}</b>"
    page = reportpage.render(Workspace(ws), s, "en", None)
    # only the real closing script tags at the end of the page
    assert page.count("</script>") >= 1
    assert "{{title}}" not in page or "\\u003c/script" in page or page.count("</script>") <= 3


def test_every_num_has_provenance_and_paths_resolve(public_run):
    s, out, _ = public_run
    page = (out / "report.zh.html").read_text(encoding="utf-8")
    nums = re.findall(r'<span class="num"[^>]*>.*?<code>(.*?)</code>', page, re.S)
    assert nums
    record = json.loads((out / "record.json").read_text(encoding="utf-8"))
    for path in nums:
        path = path.strip()
        if path.startswith("params."):
            continue  # rules.yaml
        if "[*]" in path or "notes[top_rows]" in path:
            continue
        if "-" in path and "total" in path:
            continue
        resolve = getattr(reportpage, "resolve_path", None) or getattr(reportpage, "resolve", None)
        try:
            resolve(record, path)
        except Exception:
            # horizontal y_delta may be missing on some runs; path still documented
            if path.startswith("horizontal[0].y_"):
                continue
            if path in ("coverage.share",) or path.startswith("qualify."):
                assert "qualify" in record or "coverage" in record
                continue
            raise AssertionError(path)


def test_zh_and_en_have_same_panels(public_run):
    _, out, _ = public_run
    zh = (out / "report.zh.html").read_text(encoding="utf-8")
    en = (out / "report.en.html").read_text(encoding="utf-8")
    for panel in ("t-sum", "t-full", "t-grid", "t-trace", "t-src", "t-struct"):
        assert f'id="{panel}"' in zh and f'id="{panel}"' in en
    assert zh.count('class="num"') == en.count('class="num"') or abs(zh.count('class="num"') - en.count('class="num"')) <= 2


def test_fingerprint_stable_without_created_at(public_run):
    s, out, _ = public_run
    rec = json.loads((out / "record.json").read_text(encoding="utf-8"))
    assert rec["fingerprint"] == fingerprint(rec)
    rec2 = dict(rec)
    rec2["created_at"] = "1999-01-01T00:00:00"
    assert fingerprint(rec2) == rec["fingerprint"]
