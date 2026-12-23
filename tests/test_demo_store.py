"""The demo shop has known causes planted in its data. The skill must find every one of them."""

import shutil
import sys
from pathlib import Path

import pytest
import yaml

from aib import evolve
from aib.run import run
from aib.workspace import Workspace

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
DEMO = ROOT / "demo" / "store"
sys.path.insert(0, str(DEMO))
import answer_key  # noqa: E402

CASES = answer_key.CASES


def copy_workspace(tmp: Path) -> Path:
    dst = tmp / "workspace"
    shutil.copytree(DEMO / "workspace", dst, ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))
    return dst


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    return Workspace(copy_workspace(tmp_path_factory.mktemp("demo")))


@pytest.fixture(scope="module")
def runs(ws, tmp_path_factory):
    out = tmp_path_factory.mktemp("runs")
    return {k: run(ws, {**c["run"], "id": k, "question": c["question"]}, out_dir=out / k) for k, c in CASES.items()}






def test_reports_written_in_both_languages(runs):
    for s in runs.values():
        out = Path(s["out_dir"])
        zh, en = (out / "report.zh.md").read_text(encoding="utf-8"), (out / "report.en.md").read_text(encoding="utf-8")
        assert zh.startswith("# ") and en.startswith("# ")
        assert zh.count("\n## ") == en.count("\n## ")
        assert list((out / "charts").glob("*.svg"))






def test_other_correction_types(tmp_path):
    root = copy_workspace(tmp_path)
    config = {**CASES["revenue_last_week"]["run"], "id": "revenue_last_week"}
    evolve.apply(root, {"type": "set_priority", "metric": "revenue", "order": ["region", "channel"], "quote": "look at regions first", "run": config})
    evolve.apply(root, {"type": "set_param", "name": "single_point_min_share", "value": 0.6, "quote": "60% counts as one point"})
    evolve.apply(root, {"type": "add_alias", "entity": "ch_marketplace", "alias": "platform", "quote": "we call it the platform"})
    evolve.apply(root, {"type": "confirm", "bucket": "events", "id": "ev_east_rainstorm", "quote": "yes, it rained"})
    rows = evolve.regress(root)
    assert len(rows) == 4 and all(r["pass"] for r in rows), rows
    s = run(root, config, write=False)
    assert s["cuts"][0]["dimension"] == "region"
