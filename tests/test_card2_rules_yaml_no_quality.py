"""Card 2: rules.yaml files in the repo carry no quality_* threshold (the judging thresholds were removed from defaults.py).

Scope: every demo workspace rules.yaml and every yaml under skills/. references/*.md wording is out of scope here
(owned by the report-wording round).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
YAML_FILES = sorted(set(REPO_ROOT.glob("demo/*/workspace/rules.yaml")) | set((REPO_ROOT / "skills").rglob("*.yaml")))


def _quality_keys(node, path=""):
    hits = []
    if isinstance(node, dict):
        for k, v in node.items():
            if str(k).startswith("quality_"):
                hits.append(f"{path}/{k}")
            hits += _quality_keys(v, f"{path}/{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            hits += _quality_keys(v, f"{path}[{i}]")
    return hits


def test_scan_covers_both_demo_rules_files_and_the_skill_templates():
    rel = {str(p.relative_to(REPO_ROOT)) for p in YAML_FILES}
    assert "demo/store/workspace/rules.yaml" in rel
    assert "demo/intake/workspace/rules.yaml" in rel
    assert any(r.startswith("skills/") for r in rel)


@pytest.mark.parametrize("path", YAML_FILES, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_yaml_has_no_quality_threshold_key(path):
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    assert _quality_keys(data) == []
