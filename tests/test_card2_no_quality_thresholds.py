"""Card 2: quality_* dead thresholds and block/warn level table are removed from defaults.py."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from aib import defaults

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"
QUALITY_PY = SKILLS_DIR / "analyst-in-a-box" / "scripts" / "aib" / "quality.py"

REMOVED_QUALITY_PARAMS = (
    "quality_missing_days_max",
    "quality_duplicate_key_max_share",
    "quality_jump_high",
    "quality_jump_low",
    "quality_value_jump",
    "quality_jump_lookback_weeks",
    "quality_row_ratio_max",
    "quality_single_row_max_share",
    "quality_single_row_fail_share",
    "quality_top_rows",
    "quality_top_rows_note_share",
    "quality_extreme_row_times",
    "quality_check_levels",
    "quality_blank_note_min_share",
    "quality_zero_note_min_share",
    "quality_stock_min_entities",
    "quality_stock_min_share",
)

_PAT = re.compile(r"\b(" + "|".join(re.escape(k) for k in REMOVED_QUALITY_PARAMS) + r")\b")


def _quality_py_still_pre_card3() -> bool:
    return QUALITY_PY.exists() and "quality_check_levels" in QUALITY_PY.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", REMOVED_QUALITY_PARAMS)
def test_defaults_has_no_quality_threshold(name):
    assert name not in defaults.PARAMS
    assert name not in defaults.rules()["params"]


def test_defaults_source_has_no_quality_block_warn_table():
    src = (SKILLS_DIR / "analyst-in-a-box" / "scripts" / "aib" / "defaults.py").read_text(encoding="utf-8")
    assert not _PAT.search(src)
    assert '"block"' not in src and '"warn"' not in src


def test_skills_python_has_no_quality_threshold_readers_outside_card3_quality():
    """No Python file under skills/ (excluding card 3's quality.py) references any removed quality_* param."""
    hits = []
    for path in sorted(SKILLS_DIR.rglob("*.py")):
        if path == QUALITY_PY:
            continue
        text = path.read_text(encoding="utf-8")
        found = sorted(set(_PAT.findall(text)))
        if found:
            hits.append((str(path.relative_to(REPO_ROOT)), found))
    assert hits == []


@pytest.mark.skipif(
    _quality_py_still_pre_card3(),
    reason="quality.py 读取方由卡 3 删除，集成后生效",
)
def test_skills_all_python_has_no_quality_threshold_readers_after_integration():
    """Integration check: once card 3 is merged, zero Python files under skills/ read removed quality_* params."""
    hits = []
    for path in sorted(SKILLS_DIR.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        found = sorted(set(_PAT.findall(text)))
        if found:
            hits.append((str(path.relative_to(REPO_ROOT)), found))
    assert hits == []
