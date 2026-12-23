"""R1 top-rows data note and R2 rebound narrative on the public UCI week."""

import shutil
from pathlib import Path

import pytest
import yaml

from aib import draft
from aib.run import run

PUBLIC = Path(__file__).resolve().parent.parent / "demo" / "public"


@pytest.fixture
def public_ws(tmp_path):
    data = tmp_path / "invoices.csv.gz"
    shutil.copy(PUBLIC / "data" / "invoices.csv.gz", data)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang="en")
    answers = yaml.safe_load((PUBLIC / "answers.yaml").read_text(encoding="utf-8"))
    draft.confirm(ws, answers)
    first = {"metric": "revenue", "current": ["2011-11-28", "2011-12-04"], "base": "pop"}  # the caller names the window
    return ws, first


def test_r1_top_rows_note_on_oct_week(public_ws, tmp_path):
    ws, first = public_ws
    s = run(ws, {**first, "current": ["2011-10-03", "2011-10-09"], "base": "pop", "id": "r1"},
            out_dir=tmp_path / "out")
    note = next(n for n in s["quality"]["notes"] if n["note"] == "top_rows_concentrated")
    assert note["base_sum"] == pytest.approx(19316.64, rel=1e-4)
    assert note["current_sum"] == pytest.approx(55326.07, rel=1e-4)
    assert note["share_of_change"] == pytest.approx(0.511, rel=0.02)
    zh = (tmp_path / "out" / "report.zh.md").read_text(encoding="utf-8")
    assert "最大" in zh and "金额" in zh


def test_r1_fires_when_share_exceeds_one(public_ws, tmp_path):
    """When the top rows sum to more than the period change, still emit the note (share can be > 1)."""
    ws, first = public_ws
    s = run(ws, {**first, "current": ["2011-10-03", "2011-10-09"], "base": "pop", "id": "r1gt1"},
            write=False)
    note = next(n for n in s["quality"]["notes"] if n["note"] == "top_rows_concentrated")
    # Force a post-hoc check of the >1 path by synthesizing a smaller change
    from aib.quality import _top_rows_note
    from aib import report
    from aib.workspace import Workspace
    fake = dict(next(c for c in s["quality"]["checks"] if c["check"] == "no_single_row_dominates"))
    fake["change"] = note["current_sum"] * 0.5  # share becomes ~2
    out = _top_rows_note(Workspace(ws), s["metric"], s["base"], s["current"], s.get("filters"), fake)
    assert out is not None
    assert out["share_of_change"] > 1.0
    text = report._data_notes({"quality": {"notes": [out]}}, "zh")
    assert "仅作参考" in text or "远大于增量" in text
    assert "相当于本期增量的" not in text


def test_r1_absent_when_share_below_threshold(public_ws, tmp_path):
    ws, first = public_ws
    # raise threshold so the note does not fire
    import yaml as y
    rules = Path(ws) / "rules.yaml"
    data = y.safe_load(rules.read_text(encoding="utf-8"))
    data.setdefault("params", {})["quality_top_rows_note_share"] = {
        "value": 0.99, "source": {"kind": "demo_setting", "note": "test"}, "status": "proposed"}
    rules.write_text(y.safe_dump(data, allow_unicode=True), encoding="utf-8")
    s = run(ws, {**first, "current": ["2011-10-03", "2011-10-09"], "base": "pop", "id": "r1b"},
            write=False)
    assert not any(n.get("note") == "top_rows_concentrated" for n in s["quality"]["notes"])


def test_r2_rebound_on_oct_week(public_ws, tmp_path):
    ws, first = public_ws
    s = run(ws, {**first, "current": ["2011-10-03", "2011-10-09"], "base": "pop", "id": "r2"},
            out_dir=tmp_path / "out")
    rb = s["narrative"]["rebound"]
    assert rb is not None
    assert rb["base_change"] == pytest.approx(-0.3748, rel=1e-3)
    assert rb["base_window"] == ["2011-09-26", "2011-10-02"]
    md = (tmp_path / "out" / "report.zh.md").read_text(encoding="utf-8")
    assert "反弹" in md


def test_r2_absent_on_yoy(public_ws):
    ws, first = public_ws
    # force yoy even if data cannot support a long history — rebound must stay None by policy
    s = run(ws, {**first, "current": ["2011-10-03", "2011-10-09"], "base": "yoy", "id": "r2y"}, write=False)
    assert (s.get("narrative") or {}).get("rebound") in (None, {})
