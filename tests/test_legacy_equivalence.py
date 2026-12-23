"""Re-run legacy cases and assert cuts, slots, and rounded numbers still match frozen goldens.

Guards the onboarding (入职) PR (E0–E2): legacy workspaces (no E1/E2 exploration)
keep the same cuts and numbers. After E2, analysis stays AIB P0–P5; not S2.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from aib import draft
from aib.run import run
from aib.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "legacy_golden"
DEMO = ROOT / "demo" / "store"
PUBLIC = ROOT / "demo" / "public"
SITE = ROOT / "site"

sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(DEMO))
sys.path.insert(0, str(SITE))

import answer_key  # noqa: E402
import sitedata  # noqa: E402
import test_adversarial as adversarial  # noqa: E402
from legacy_snapshot import snapshot  # noqa: E402

HELDOUT_SEEDS = (101, 102, 103, 104, 105, 106)


def load_golden(rel: str) -> dict:
    return yaml.safe_load((FIX / rel).read_text(encoding="utf-8"))


def assert_equivalent(golden: dict, actual: dict) -> None:
    assert golden["blocked"] == actual["blocked"]
    gfc, afc = golden.get("first_cut"), actual.get("first_cut")
    if gfc is None:
        assert afc is None
    else:
        assert afc is not None
        assert gfc.get("dimension") == afc.get("dimension")
        assert gfc.get("rule") == afc.get("rule")
    assert golden["slot_ids"] == actual["slot_ids"]
    assert golden["cuts_order"] == actual["cuts_order"]
    gnum, anum = golden.get("numbers") or {}, actual.get("numbers") or {}
    assert set(gnum) == set(anum)
    for k, gv in gnum.items():
        av = anum[k]
        if isinstance(gv, (int, float)) and isinstance(av, (int, float)):
            assert float(av) == pytest.approx(float(gv))
        else:
            assert av == gv


ADVERSARIAL_NAMES = sorted(p.stem for p in (FIX / "adversarial").glob("*.yaml"))


@pytest.mark.parametrize("name", ADVERSARIAL_NAMES)
def test_legacy_adversarial(name, tmp_path):
    golden = load_golden(f"adversarial/{name}.yaml")
    ws, cfg, _expect, _want = adversarial.CASES[name](tmp_path)
    actual = snapshot(run(ws, cfg, write=False), ws)
    assert_equivalent(golden, actual)


@pytest.fixture(scope="module")
def heldout_shops(tmp_path_factory):
    out = {}
    for seed in HELDOUT_SEEDS:
        d = tmp_path_factory.mktemp(f"legacy_seed{seed}") / "ws"
        shutil.copytree(
            DEMO / "workspace",
            d,
            ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs", "data"),
        )
        subprocess.run(
            [sys.executable, str(DEMO / "generate.py"), "--seed", str(seed), "--out", str(d)],
            check=True,
            capture_output=True,
        )
        out[seed] = Workspace(d)
    return out


HELDOUT_KEYS = sorted(p.stem for p in (FIX / "heldout").glob("*.yaml"))


@pytest.mark.parametrize("key", HELDOUT_KEYS)
def test_legacy_heldout(heldout_shops, key):
    golden = load_golden(f"heldout/{key}.yaml")
    seed, case = golden["seed"], golden["case"]
    ws = heldout_shops[seed]
    c = answer_key.CASES[case]
    actual = snapshot(run(ws, {**c["run"], "id": case}, write=False), ws)
    assert_equivalent(golden, actual)


DEMO_STORE_CASES = sorted(p.stem for p in (FIX / "demo_store").glob("*.yaml"))
_ws_store = Workspace(DEMO / "workspace")


@pytest.mark.parametrize("case", DEMO_STORE_CASES)
def test_legacy_demo_store(case):
    golden = load_golden(f"demo_store/{case}.yaml")
    c = answer_key.CASES[case]
    actual = snapshot(run(_ws_store, {**c["run"], "id": case}, write=False), _ws_store)
    assert_equivalent(golden, actual)


@pytest.fixture(scope="module")
def public_workspace(tmp_path_factory):
    src = PUBLIC / "data" / "invoices.csv.gz"
    if not src.exists():
        pytest.skip(f"{src} missing; run demo/public/prepare.py")
    answers = yaml.safe_load((PUBLIC / "answers.yaml").read_text(encoding="utf-8"))
    d = tmp_path_factory.mktemp("legacy_public") / "zh"
    d.mkdir(parents=True)
    shutil.copy(src, d / src.name)
    draft.init(d / src.name, d / "ws", lang="zh")
    draft.confirm(d / "ws", answers)
    first = {"metric": "revenue", "current": ["2011-11-28", "2011-12-04"], "base": "pop"}  # the caller names the window
    return Workspace(d / "ws"), first


def test_legacy_demo_public(public_workspace):
    ws, first = public_workspace
    golden = load_golden("demo_public/first_run.yaml")
    actual = snapshot(run(ws, golden["run"], write=False), ws)
    assert_equivalent(golden, actual)


SITE_CASES = sorted(p.stem for p in (FIX / "site").glob("*.yaml"))


@pytest.fixture(scope="module")
def site_workspaces(tmp_path_factory):
    base = tmp_path_factory.mktemp("legacy_site")
    out = {}
    for k in sitedata.CASES:
        out[k] = Workspace(sitedata.copy_ws(base / f"ws_{k}"))
    return out


@pytest.mark.parametrize("case", SITE_CASES)
def test_legacy_site(case, site_workspaces):
    golden = load_golden(f"site/{case}.yaml")
    ws = site_workspaces[case]
    c = answer_key.CASES[case]
    actual = snapshot(
        run(ws, {**c["run"], "id": case, "question": c["question"]}, write=False),
        ws,
    )
    assert_equivalent(golden, actual)


def test_legacy_index_lists_all_fixtures():
    index = yaml.safe_load((FIX / "index.yaml").read_text(encoding="utf-8"))
    keys = {row["key"] for row in index["cases"]}
    on_disk = {str(p.relative_to(FIX)).replace("\\", "/") for p in FIX.rglob("*.yaml") if p.name != "index.yaml"}
    assert keys == on_disk