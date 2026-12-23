"""A report whose pre-delivery checks failed speaks with one voice: nothing on the page is a finding yet.

Found by two outside reviewers who ran the published tool: the head said "do not use the conclusions below" while the
same page said "the breakdown is still computed" and "the conclusions stand", and the Conclusion named a main cause.
"""

import copy
import json
import re
import shutil
from pathlib import Path

import pandas as pd
import pytest

from aib import report
from aib.run import run
from aib.workspace import Workspace

ROOT = Path(__file__).absolute().parent.parent
DEMO = ROOT / "demo" / "store" / "workspace"
WEEK = {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}


def heads(md):
    return {h.split("\n")[0]: h for h in md.split("\n## ")}


@pytest.fixture(scope="module")
def blocked(tmp_path_factory):
    """A real run where _reconcile is monkeypatched to a mismatch so blocked comes from step_checks."""
    import aib.run as runmod
    tmp = tmp_path_factory.mktemp("blocked")
    ws = tmp / "ws"
    shutil.copytree(DEMO, ws, ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))

    def _bad_reconcile(ws, s):
        return False, "Channel: groups add to 100.00, total is 200.00"

    orig = runmod._reconcile
    runmod._reconcile = _bad_reconcile
    try:
        s = run(ws, {**WEEK, "id": "blk"}, out_dir=tmp / "out")
    finally:
        runmod._reconcile = orig
    assert s["blocked"] and any(c["check"] == "segments_add_up_to_total" and not c["pass"] for c in s["checks"])
    return s, tmp / "out", ws


def md_of(out, lang):
    return (out / f"report.{lang}.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def data_suspect(tmp_path_factory):
    """Create a run that fails a 'data' tier check (data_quality) but does NOT block."""
    tmp = tmp_path_factory.mktemp("data_suspect")
    ws = tmp / "ws"
    shutil.copytree(DEMO, ws, ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))
    o = pd.read_csv(ws / "data" / "orders.csv.gz")
    pd.concat([o, o[o["order_date"] == "2026-10-21"].head(5)]).to_csv(ws / "data" / "orders.csv.gz", index=False)
    s = run(ws, {**WEEK, "id": "ds"}, out_dir=tmp / "out")
    assert not s["blocked"] and s.get("data_suspect", False)
    return s, tmp / "out", ws


def test_a_clean_report_is_unchanged_and_the_demo_figures_do_not_move(tmp_path):
    root = tmp_path / "ws"
    shutil.copytree(DEMO, root, ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))
    s = run(root, {**WEEK, "id": "ok"}, out_dir=tmp_path / "out")
    assert not s["blocked"]
    q = s["qualify"]
    assert round(q["total_cur"] / q["total_base"] - 1, 4) == -0.0965 and round(q["robust_z"], 2) == -4.47
    en = (tmp_path / "out" / "report.en.md").read_text(encoding="utf-8")
    assert ("The explanation cell that clears the gates is" in en or "The main cause is" in en) and "What led" in en
    assert "do not use" not in en and "no number" not in en.split("\n## ")[0].lower()
    assert len(s["checks"]) == 15
