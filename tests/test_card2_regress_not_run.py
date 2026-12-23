"""Card 2: retired run-state expectations in evolve.check / regress must be marked not_run, never passed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from aib import cli, evolve
from aib.workspace import Workspace


def _minimal_ws(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "project.yaml").write_text("name: north_shop\nlanguage: zh\n", encoding="utf-8")
    (root / "model.yaml").write_text("measures: {}\nmetrics: {}\ndimensions: {}\n", encoding="utf-8")
    (root / "rules.yaml").write_text(
        yaml.safe_dump({"params": {"sample_param": {"value": 0.5, "status": "confirmed"}}, "tables": []}),
        encoding="utf-8",
    )
    (root / "world.yaml").write_text("mechanisms: []\nevents: []\nactions: []\n", encoding="utf-8")
    return root


@pytest.mark.parametrize("expectation", [
    {"slot": "region=north", "cites": "ev_1"},
    {"first_cut": "region"},
    {"actions_include": "check_north"},
])
def test_evolve_check_retired_expectation_never_returns_true(tmp_path, expectation):
    ws = Workspace(_minimal_ws(tmp_path / "ws_chk"))
    ok, detail = evolve.check(ws, None, expectation)
    assert ok is not True
    assert "not_run" in detail.lower()


def test_evolve_regress_marks_retired_expectation_not_run_and_keeps_valid_pass(tmp_path):
    root = _minimal_ws(tmp_path / "ws_reg")
    reg_dir = root / "regressions"
    reg_dir.mkdir()
    (reg_dir / "01_mixed.yaml").write_text(
        yaml.safe_dump({
            "id": "01_mixed",
            "expect": [
                {"param": "sample_param", "equals": 0.5},
                {"first_cut": "region"},
            ],
        }),
        encoding="utf-8",
    )
    rows = evolve.regress(root)
    assert len(rows) == 2
    valid_row = next(r for r in rows if "param" in r["expect"])
    retired_row = next(r for r in rows if "first_cut" in r["expect"])
    assert valid_row["pass"] is True
    assert valid_row["status"] == "pass"
    assert retired_row["pass"] is False
    assert retired_row["status"] == "not_run"


def test_cli_regress_does_not_count_not_run_as_passed(tmp_path, capsys):
    root = _minimal_ws(tmp_path / "ws_cli")
    reg_dir = root / "regressions"
    reg_dir.mkdir()
    (reg_dir / "01_retired.yaml").write_text(
        yaml.safe_dump({"id": "01_retired", "expect": [{"slot": "store=A", "cites": "m1"}]}),
        encoding="utf-8",
    )
    rc = cli.main(["regress", "--workspace", str(root)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["passed"] == 0
    assert out["not_run"] == 1
    assert out["rows"][0]["status"] == "not_run"
    assert out["rows"][0]["pass"] is False
