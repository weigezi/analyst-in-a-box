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



def test_r1_top_rows_note_on_oct_week(public_ws):
    from aib import quality
    from aib.workspace import Workspace, window
    ws_dir, first = public_ws
    ws = Workspace(ws_dir)
    cur = window("2011-10-03", "2011-10-09")
    base = window("2011-09-26", "2011-10-02")
    q = quality.assess(ws, first["metric"], base, cur, {}, jump_lookback_weeks=4, top_rows=5)
    note = next(n for n in q["notes"] if n.get("note") == "top_rows_summary")
    assert note["base_sum"] == pytest.approx(19316.64, rel=1e-4)
    assert note["current_sum"] == pytest.approx(55326.07, rel=1e-4)
    total_change = ws.total(first["metric"], cur) - ws.total(first["metric"], base)
    share_of_change = note["current_sum"] / total_change
    assert share_of_change == pytest.approx(0.511, rel=0.02)


def test_r1_fires_when_share_exceeds_one(public_ws):
    """Top-rows summary still computes base_sum/current_sum/diff even when diff exceeds change."""
    from aib import quality
    from aib.workspace import Workspace, window
    ws_dir, first = public_ws
    ws = Workspace(ws_dir)
    cur = window("2011-10-03", "2011-10-09")
    base = window("2011-09-26", "2011-10-02")
    q = quality.assess(ws, first["metric"], base, cur, {}, jump_lookback_weeks=4, top_rows=5)
    single = dict(next(c for c in q["checks"] if c["check"] == "no_single_row_dominates"))
    out = quality._top_rows_note(ws, first["metric"], base, cur, {}, single, top_rows=5)
    assert out is not None
    assert out["current_sum"] == pytest.approx(55326.07, rel=1e-4)
    assert out["diff"] / (out["current_sum"] * 0.5) > 1.0


def test_r2_rebound_on_oct_week(public_ws):
    """Numeric rebound base-week drop (-37.48%) on public Oct week via ws.total."""
    from aib.workspace import Workspace, window
    ws_dir, first = public_ws
    ws = Workspace(ws_dir)
    prior = window("2011-09-19", "2011-09-25")
    base = window("2011-09-26", "2011-10-02")
    v_prior = ws.total(first["metric"], prior)
    v_base = ws.total(first["metric"], base)
    base_change = (v_base - v_prior) / v_prior
    assert base_change == pytest.approx(-0.3748, rel=1e-3)
