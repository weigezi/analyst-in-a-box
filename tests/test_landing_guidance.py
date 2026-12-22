"""Positive/negative checks for continuous-landing research guidance (docs only).

Positive: bilingual landing references exist and cover the five cognitive goals,
four material-reading methods, four hard guardrails, and retired questionnaire
rules; SKILL entry points link the matching language files; bilingual_check is clean.

Negative: landing guidance must not reintroduce hard questionnaire demands such as
"must ask which table is the main one" or "only one default date"; workspaces without
landing.json keep the existing intake path (docs + marker files unchanged here).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "analyst-in-a-box"
REF = SKILL / "references"
LANDING_EN = REF / "landing.md"
LANDING_ZH = REF / "landing.zh.md"
SKILL_EN = SKILL / "SKILL.md"
SKILL_ZH = SKILL / "SKILL.zh.md"
INTAKE_EN = REF / "intake.md"
INTAKE_ZH = REF / "intake.zh.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ----- files exist -----


def test_landing_guidance_files_exist():
    assert LANDING_EN.is_file(), f"missing {LANDING_EN.relative_to(ROOT)}"
    assert LANDING_ZH.is_file(), f"missing {LANDING_ZH.relative_to(ROOT)}"


# ----- five cognitive goals -----


@pytest.mark.parametrize(
    "path,markers",
    [
        (
            LANDING_EN,
            [
                "table role",
                "grain",
                "date",
                "metric",
                "dimension",
                "threshold",
            ],
        ),
        (
            LANDING_ZH,
            [
                "表角色",
                "粒度",
                "日期",
                "指标",
                "维度",
                "阈值",
            ],
        ),
    ],
)
def test_five_cognitive_goals_covered(path, markers):
    hay = _read(path)
    if path == LANDING_EN:
        hay = hay.lower()
    for m in markers:
        needle = m.lower() if path == LANDING_EN else m
        assert needle in hay, f"{path.name} missing cognitive-goal marker: {m!r}"


def test_cognitive_goals_are_research_guide_not_fixed_questionnaire():
    en, zh = _read(LANDING_EN), _read(LANDING_ZH)
    assert re.search(r"research|reading guide|not .+fixed questionnaire|not a fixed", en, re.I)
    assert "调研" in zh or "阅读指南" in zh
    assert "固定问卷" in zh or "不再作为固定问卷" in zh
    # Write what you can read; ask only when materials conflict or are silent
    assert re.search(r"ask .+only|only .+ask|conflict", en, re.I)
    assert "问" in zh and ("冲突" in zh or "读不出" in zh or "打架" in zh)


# ----- four material reading methods -----


@pytest.mark.parametrize("path", [LANDING_EN, LANDING_ZH])
def test_four_material_reading_methods(path):
    text = _read(path)
    # Warehouse / Hive: metadata, partitions, naming, comments; no full export
    assert re.search(r"Hive|warehouse|数仓", text, re.I)
    assert re.search(r"dt=|p_date=", text)
    assert re.search(r"net_|_yoy|_cnt", text)
    assert re.search(r"comment|注释|说明", text, re.I)
    assert re.search(
        r"not .+full[- ]table|without .+full[- ]table|不靠全表|不要全表|不.*全表导出",
        text,
        re.I,
    )
    # Local samples
    assert re.search(r"CSV|Excel", text, re.I)
    # Historical SQL clauses
    assert "FROM" in text and "JOIN" in text and "WHERE" in text
    assert "SELECT" in text and "GROUP BY" in text
    # Business docs / past reports
    assert re.search(r"document|report|文档|报告", text, re.I)


# ----- four hard guardrails + retirements -----


@pytest.mark.parametrize("path", [LANDING_EN, LANDING_ZH])
def test_four_hard_guardrails(path):
    text = _read(path)
    # 1) Do not ask what you can look up
    assert re.search(r"do not ask|don't ask|不问人|自己能查清", text, re.I)
    # 2) Every question carries workspace evidence; do not re-ask confirmed items
    assert re.search(r"evidence|证据", text, re.I)
    assert re.search(r"confirm|已确认|不重复", text, re.I)
    # 3) Every knowledge item has one of three sources
    assert re.search(r"user confirm|用户确认|原话", text, re.I)
    assert re.search(r"material|材料提取|出处", text, re.I)
    assert re.search(r"infer|推断|待确认", text, re.I)
    # 4) Unconfirmed conventions stay transparently marked
    assert re.search(r"unconfirmed|未确认|透明", text, re.I)


@pytest.mark.parametrize("path", [LANDING_EN, LANDING_ZH])
def test_retires_fixed_questionnaire_main_table_single_date(path):
    text = _read(path)
    assert re.search(r"49|fixed questionnaire|固定.?49|固定问卷", text, re.I)
    assert re.search(r"main table|主表", text, re.I)
    assert re.search(r"retir|废弃|不再|do not (force|require)|不必|不强", text, re.I)
    assert re.search(r"single .+date|one default date|单.?日期|强迫.*日期", text, re.I)


# ----- positioning / workflow / landing.json routing -----


def test_landing_json_routes_continuous_landing_legacy_unchanged():
    en, zh = _read(LANDING_EN), _read(LANDING_ZH)
    assert "landing.json" in en and "landing.json" in zh
    assert re.search(r"continuous landing|持续\s*landing", en + zh, re.I)
    assert re.search(r"without landing\.json|无 landing\.json|没有 landing\.json|无 landing\.json", en + zh)
    # Workflow stages
    for stage in [
        r"register|登记",
        r"research|调研",
        r"ask|提问",
        r"dossier|档案|knowledge",
        r"parameter|参数|执行",
    ]:
        assert re.search(stage, en, re.I) or re.search(stage, zh)


# ----- skill entry points -----


def test_skill_entry_points_link_language_matched_landing():
    en, zh = _read(SKILL_EN), _read(SKILL_ZH)
    assert "references/landing.md" in en
    assert "references/landing.zh.md" in zh
    assert "landing.json" in en and "landing.json" in zh
    # English skill must not point only at the Chinese landing file as the primary ref
    assert not re.search(r"references/landing\.zh\.md", en)
    assert not re.search(r"(?<!\.zh)references/landing\.md", zh) or "landing.zh.md" in zh


def test_intake_routing_mentions_landing_when_present():
    """Short fork: landing.json → continuous landing; else keep intake as-is."""
    en, zh = _read(INTAKE_EN), _read(INTAKE_ZH)
    assert "landing.json" in en and "landing.json" in zh
    assert "landing.md" in en or "landing.zh.md" in en
    assert "landing.zh.md" in zh or "landing.md" in zh


# ----- bilingual_check -----


def test_bilingual_check_clean_with_landing_pair():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "bilingual_check.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "0 problems" in proc.stdout


# ----- negative: no revived hard questionnaire rules in landing guidance -----


# Hard questionnaire demands (not retirement language that names the same topics).
_FORBIDDEN_EN = [
    r"must (first )?ask which (table )?is the main table",
    r"you must ask .+main table",
    r"only (one|a single) default date (is allowed|may be chosen)",
    r"must (pick|choose|select) (only )?one default date",
]
_FORBIDDEN_ZH = [
    r"必须先问哪张是主表",
    r"只能选一个默认日期",
    r"必须只选一个默认日期",
]


@pytest.mark.parametrize("path", [LANDING_EN, LANDING_ZH])
def test_landing_docs_forbid_old_questionnaire_hard_rules(path):
    text = _read(path)
    patterns = _FORBIDDEN_EN + _FORBIDDEN_ZH
    for pat in patterns:
        assert not re.search(pat, text, re.I), f"{path.name} revives forbidden rule: {pat}"


# ----- legacy workspace (no landing.json) path stays documented -----


def test_legacy_workspace_without_landing_json_keeps_intake_questionnaire():
    """Old workspaces keep the existing intake questionnaire (including main_table)."""
    en, zh = _read(INTAKE_EN), _read(INTAKE_ZH)
    assert "`main_table`" in en or "main_table" in en
    assert "main_table" in zh
    # Landing guidance must say the old path is unchanged
    landing = _read(LANDING_EN) + _read(LANDING_ZH)
    assert re.search(r"unchanged|keep|既有|保持|原样|不变", landing, re.I)


def test_landing_guidance_does_not_alter_python_modules():
    """This change is documentation-only; L1/L2 scripts stay as they are on disk."""
    scripts = SKILL / "scripts" / "aib"
    assert scripts.is_dir()
    # Sanity: intake still defines main_table in the legacy path surface
    intake_py = scripts / "intake.py"
    assert intake_py.is_file()
    body = intake_py.read_text(encoding="utf-8")
    assert "main_table" in body
