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
    # 3) Recommended source labels (not a hard reject gate) — see dedicated test
    assert "user_confirmed" in text
    assert re.search(r"(^|[^a-z_])material([^a-z_]|$)", text, re.I) or "material" in text
    assert "data_inferred" in text
    # 4) Unconfirmed conventions stay transparently marked
    assert re.search(r"unconfirmed|未确认|透明", text, re.I)


@pytest.mark.parametrize("path", [LANDING_EN, LANDING_ZH])
def test_source_labels_are_recommended_not_a_reject_gate(path):
    """Recommended tags exist; other label spellings still record and present — never reject/drop/block."""
    text = _read(path)
    assert "user_confirmed" in text
    assert "material" in text
    assert "data_inferred" in text
    assert re.search(r"recommend|推荐写法|推荐", text, re.I)
    assert re.search(
        r"still (record|keep|accept|present)|other (label|tag|spelling|wording)|"
        r"不得.*(拒收|丢掉|阻断)|do not (reject|drop|block)|never (reject|drop|block)|"
        r"照样记入|仍可记录|仍记入",
        text,
        re.I,
    )
    # Must not hard-require exactly one of three as a reject gate
    assert not re.search(r"must carry exactly one|exactly one of three sources|必标三选一", text, re.I)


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
    assert "landing.json" in en
    assert "landing.json" in zh
    assert re.search(r"continuous landing", en, re.I)
    assert re.search(r"持续\s*landing", zh)
    assert re.search(r"without landing\.json", en)
    assert re.search(r"没有 landing\.json|无 landing\.json", zh)
    # Workflow stages — each language checked on its own
    for stage_en, stage_zh in [
        (r"register", r"登记"),
        (r"research", r"调研"),
        (r"ask", r"提问"),
        (r"dossier|knowledge", r"档案"),
        (r"parameter", r"参数|执行"),
    ]:
        assert re.search(stage_en, en, re.I), f"EN missing workflow marker: {stage_en}"
        assert re.search(stage_zh, zh), f"ZH missing workflow marker: {stage_zh}"


# ----- skill entry points -----


def test_skill_entry_points_link_language_matched_landing():
    en, zh = _read(SKILL_EN), _read(SKILL_ZH)
    assert "references/landing.md" in en
    assert "references/landing.zh.md" in zh
    assert "landing.json" in en and "landing.json" in zh
    # English skill must not point at the Chinese landing file as the primary ref
    assert not re.search(r"references/landing\.zh\.md", en)
    # Chinese skill must not cite the English landing file as its reference link
    assert not re.search(r"references/landing\.md", zh.replace("references/landing.zh.md", ""))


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
    # Only assert landing / intake / SKILL bilingual pairs are clean (ignore unrelated fixtures).
    for name in ("landing.md", "landing.zh.md", "SKILL.md", "SKILL.zh.md", "intake.md", "intake.zh.md"):
        assert name not in proc.stdout, f"bilingual problem in {name}:\n{proc.stdout}"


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


# ----- tiny unrelated secondary tables → open (defer); linked/needed → still research -----


def test_tiny_unrelated_secondary_tables_deferred_to_open_bilingual():
    """Positive: both languages defer tiny, non-overlapping secondary tables into open."""
    en, zh = _read(LANDING_EN), _read(LANDING_ZH)
    # English — generic rule, no domain-specific table hardcoding required in the deferral wording
    assert re.search(r"tiny|very small|minimal", en, re.I)
    assert re.search(r"secondary", en, re.I)
    assert re.search(r"no (overlap|intersection)|without (an )?intersection|disjoint|no shared", en, re.I)
    assert re.search(r"core table", en, re.I)
    assert re.search(r"\bopen\b", en, re.I)
    assert re.search(
        r"defer|later|when .+ question|not (in )?the first round|need not ask|do not (have to |force-)?ask",
        en,
        re.I,
    )
    # Chinese
    assert re.search(r"极小样本|很小样本", zh)
    assert "次要表" in zh
    assert re.search(r"无交集|没有交集|不相交", zh)
    assert re.search(r"核心表", zh)
    assert re.search(r"记入\s*open|\bopen\b", zh)
    assert re.search(r"不必.*首轮|首轮.*不必|待做.*再问|相关题.*再问", zh)
    # Deferral wording stays generic: no backtick-quoted concrete table ids in those sentences
    for label, text in (("en", en), ("zh", zh)):
        defer_lines = [
            ln
            for ln in text.splitlines()
            if re.search(r"open|次要|secondary|极小样本|tiny|defer|首轮|无交集|intersection", ln, re.I)
        ]
        joined = "\n".join(defer_lines)
        assert not re.search(r"`[a-z][a-z0-9_]+`", joined), (
            f"{label} deferral lines must not hardcode backtick table names: {joined!r}"
        )


def test_linked_or_needed_secondary_tables_still_researched_bilingual():
    """Boundary: if linked to core tables or the current question needs it, still research — never skip all."""
    en, zh = _read(LANDING_EN), _read(LANDING_ZH)
    assert re.search(
        r"(link|join|related|associat).{0,120}(research|still)|(still|do) research|research as usual",
        en,
        re.I,
    )
    assert re.search(r"current (analysis )?question|needed by (the )?current|directly need", en, re.I)
    assert re.search(r"not .+skip (all|every|wholesale)|do not skip|must not skip|never skip all", en, re.I)
    assert re.search(r"关联|有关", zh)
    assert re.search(r"当前.*(题|分析)|直接需要", zh)
    assert re.search(r"照常调研|仍需调研|不得一概跳过|不要一概跳过|不能一概跳过|不一概跳过", zh)
    # Deferral is reading advice, not a hard always-skip rule
    assert re.search(r"reading (advice|guide|suggestion)|advice|建议|阅读建议", en + zh, re.I)
    assert not re.search(r"always skip|一律跳过|必须跳过", en + zh, re.I)


@pytest.mark.parametrize("path", [LANDING_EN, LANDING_ZH])
def test_landing_does_not_substitute_date_or_ratio_blocking_rules(path):
    """Guide must not tell a program to decide dates by field name/unit/format, nor block on ratio > 100%."""
    text = _read(path)
    assert not re.search(
        r"(field name|column name|字段名).{0,40}(date|日期)|(unit|单位).{0,40}(date|日期)|"
        r"(fixed format|固定格式).{0,30}(date|日期)|按字段名.{0,30}日期",
        text,
        re.I,
    )
    assert not re.search(
        r"(ratio|比率|占比).{0,30}100\s*%.{0,30}(block|阻断|reject|拒)|"
        r"100\s*%.{0,20}(block|阻断)|超过\s*100\s*%.{0,20}(阻断|block)",
        text,
        re.I,
    )
