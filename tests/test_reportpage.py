"""Case-layer HTML report: self-contained, provenance on every number, bilingual parity."""

import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from aib import draft, netpage, reportpage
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
        assert all("src=" not in tag for tag in scripts)
        assert not re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", page)
        assert not re.search(r"(?:fetch|XMLHttpRequest|WebSocket)\s*\(", page)


def test_script_closing_tags_inside_text_cannot_end_the_data_block(tmp_path):
    """User-controlled strings in the page title and in <!--DATA--> must not close a <script> tag."""
    ws = tmp_path / "ws"
    shutil.copytree(DEMO / "workspace", ws, ignore=shutil.ignore_patterns("runs", "docs"))
    s = run(ws, {"metric": "revenue", "current": ["2026-08-03", "2026-08-09"], "base": "yoy", "id": "t"},
            write=False)
    poison = 'x </script><script>window.__pwned=1</script>{{title}}'
    # Title/body path (HTML-escaped) and DATA JSON path (\\u003c-escaped).
    s["config"]["question"] = poison
    s["run_id"] = poison
    page = reportpage.render(Workspace(ws), s, "en", None)
    assert "</script><script>window.__pwned" not in page
    # DATA block must use JSON unicode escapes for < and >.
    assert "\\u003c/script" in page
    # Visible HTML must use entity escapes for the same sequence.
    assert "&lt;/script" in page
    assert "{{tab_sum}}" not in page and "{{page_suffix}}" not in page
    assert page.lower().count("</script>") <= 4


def test_every_num_has_provenance_and_paths_resolve(public_run):
    s, out, _ = public_run
    page = (out / "report.zh.html").read_text(encoding="utf-8")
    nums = re.findall(r'<span class="num"[^>]*>.*?<code>(.*?)</code>', page, re.S)
    assert nums
    record = json.loads((out / "record.json").read_text(encoding="utf-8"))
    missing = reportpage._MISSING
    unresolved = []
    for path in nums:
        path = path.strip()
        if path.startswith("params."):
            continue  # rules.yaml
        if "[*]" in path or "notes[top_rows]" in path:
            continue
        if path in ("writes", "sources", "metrics", "dimensions") or path.startswith("slots[status"):
            continue  # counted / derived
        if "status==" in path or "tier" in path and "&" in path:
            continue
        got = reportpage.resolve(record, path)
        if got is missing:
            unresolved.append(path)
    assert not unresolved, f"paths that do not resolve in record.json: {unresolved[:20]}"


def test_check_cards_split_three_delivery_tiers(public_run):
    s, out, _ = public_run
    page = (out / "report.zh.html").read_text(encoding="utf-8")
    assert "算错档" in page and "数据档" in page and "证据档" in page
    assert "挡报告的两类" not in page
    cc = reportpage.check_counts(s)
    assert cc["w_n"] == 6 and cc["d_n"] == 3 and cc["e_n"] == 4
    assert f"{cc['w_ok']}/{cc['w_n']}" in page
    assert f"{cc['d_ok']}/{cc['d_n']}" in page
    assert f"{cc['e_ok']}/{cc['e_n']}" in page


def test_clues_include_r1_and_r2_on_public_week(public_run):
    s, out, _ = public_run
    assert (s.get("narrative") or {}).get("rebound")
    assert any(n.get("note") == "top_rows_concentrated" for n in s["quality"]["notes"])
    page = (out / "report.zh.html").read_text(encoding="utf-8")
    # three-lines clues must not say only 「没有」 while R1/R2 exist
    assert "反弹" in page
    assert "最大" in page and ("金额" in page or "张" in page)


def test_zh_and_en_have_same_panels(public_run):
    _, out, _ = public_run
    zh = (out / "report.zh.html").read_text(encoding="utf-8")
    en = (out / "report.en.html").read_text(encoding="utf-8")
    for panel in ("t-sum", "t-full", "t-grid", "t-trace", "t-src", "t-struct"):
        assert f'id="{panel}"' in zh and f'id="{panel}"' in en
    assert abs(zh.count('class="num"') - en.count('class="num"')) <= 2


def test_fingerprint_stable_without_created_at(public_run):
    s, out, _ = public_run
    rec = json.loads((out / "record.json").read_text(encoding="utf-8"))
    assert rec["fingerprint"] == fingerprint(rec)
    rec2 = dict(rec)
    rec2["created_at"] = "1999-01-01T00:00:00"
    assert fingerprint(rec2) == rec["fingerprint"]


def test_intake_empty_list_answer_counts_as_answered(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "draft.json").write_text(json.dumps({
        "language": "zh",
        "questions": [
            {"id": "q1", "ask": "A?", "options": [{"value": "x", "label": "X"}], "suggested": "x"},
            {"id": "q2", "ask": "B?", "options": [{"value": "y", "label": "Y"}], "multi": True},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    # q2 answered with empty selection; q1 unanswered
    page = Path(netpage.write_intake(ws, {"q2": []})["page"]).read_text(encoding="utf-8")
    assert "已回答 1 / 2" in page or "1 / 2" in page
    assert "还有 1" in page
