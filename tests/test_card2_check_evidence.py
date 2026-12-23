"""Card 2: aib check workspace passes validate.check() evidence through verbatim."""

from __future__ import annotations

import json
from pathlib import Path

from aib import cli, validate


def _minimal_ws(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "project.yaml").write_text("name: north_shop\nlanguage: zh\n", encoding="utf-8")
    (root / "model.yaml").write_text("measures: {}\nmetrics: {}\ndimensions: {}\n", encoding="utf-8")
    (root / "rules.yaml").write_text("params: {}\ntables: []\n", encoding="utf-8")
    (root / "world.yaml").write_text("mechanisms: []\nevents: []\nactions: []\n", encoding="utf-8")
    return root


def test_check_workspace_passes_evidence_verbatim_when_ok(tmp_path, capsys, monkeypatch):
    ws = _minimal_ws(tmp_path / "ws_ok")
    expected = {
        "identities": [{"id": "store_sum", "got": 120.0, "want": 120.0, "gap": 0.0, "closed": True}],
        "note": "raw_evidence",
    }
    monkeypatch.setattr(validate, "check", lambda _ws: {
        "problems": [],
        "provenance": ["model.metrics.sales: no quote"],
        "evidence": expected,
    })
    rc = cli.main(["check", "workspace", "--workspace", str(ws)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["ok"] is True
    assert out["problems"] == []
    assert out["evidence"] == expected


def test_check_workspace_passes_evidence_verbatim_when_problems_exist(tmp_path, capsys, monkeypatch):
    ws = _minimal_ws(tmp_path / "ws_bad")
    expected = {
        "identities": [{"id": "store_sum", "got": 95.0, "want": 100.0, "gap": -5.0, "closed": False}],
    }
    monkeypatch.setattr(validate, "check", lambda _ws: {
        "problems": ["missing column"],
        "provenance": [],
        "evidence": expected,
    })
    rc = cli.main(["check", "workspace", "--workspace", str(ws)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["ok"] is False
    assert out["problems"] == ["missing column"]
    assert out["evidence"] == expected
