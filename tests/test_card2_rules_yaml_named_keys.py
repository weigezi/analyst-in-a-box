"""Card 2 (characterization, green on arrival): none of the 19 removed quality_* keys, listed by name, appears in
any skills/**/rules.yaml or any demo workspace rules.yaml.

Complements test_card2_rules_yaml_no_quality.py, which scans by the quality_ prefix; this one pins the exact names so a
renamed prefix cannot hide a removed key. It was never red: the removal commit (e947100) already made it true.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

REMOVED_KEYS = (
    "quality_missing_days_max",
    "quality_duplicate_key_max_share",
    "quality_jump_high",
    "quality_jump_low",
    "quality_value_jump",
    "quality_jump_lookback_weeks",
    "quality_row_ratio_max",
    "quality_row_ratio_block",
    "quality_single_row_max_share",
    "quality_single_row_fail_share",
    "quality_top_rows",
    "quality_top_rows_note_share",
    "quality_extreme_row_times",
    "quality_check_levels",
    "quality_new_value_min_share",
    "quality_blank_note_min_share",
    "quality_zero_note_min_share",
    "quality_stock_min_entities",
    "quality_stock_min_share",
)

RULES_FILES = sorted(set(REPO_ROOT.glob("demo/*/workspace/rules.yaml")) | set((REPO_ROOT / "skills").rglob("rules.yaml")))
_PAT = re.compile(r"\b(" + "|".join(REMOVED_KEYS) + r")\b")


def test_there_are_nineteen_distinct_names_and_both_demo_rules_files_are_scanned():
    assert len(set(REMOVED_KEYS)) == 19
    rel = {str(p.relative_to(REPO_ROOT)) for p in RULES_FILES}
    assert {"demo/store/workspace/rules.yaml", "demo/intake/workspace/rules.yaml"} <= rel


def test_no_removed_key_name_appears_in_any_rules_yaml():
    hits = []
    for path in RULES_FILES:
        found = sorted(set(_PAT.findall(path.read_text(encoding="utf-8"))))
        if found:
            hits.append((str(path.relative_to(REPO_ROOT)), found))
    assert hits == []
