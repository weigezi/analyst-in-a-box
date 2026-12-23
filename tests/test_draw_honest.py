"""draw: a reconciliation that does not match is written honestly.

Rules pinned here (all names and numbers are made up):
- the target, computed value and gap are copied as given; draw computes nothing;
- a cause sentence is drawn only when its evidence exists in the workspace (the path,
  and the field when one is named); otherwise not one word of the cause is drawn and the
  report says the cause is not established;
- without a tolerance there is no matched / not matched wording, only the gap;
- the basis of the computed value is shown next to it;
- a missing number is written as missing, a null number is written with the reason that
  came with it, never as 0;
- side-by-side figures: every pair of sets gets a basis line, or says it is not stated;
- nothing here stops the report: gaps go to `problems`.
"""

from __future__ import annotations

import html as _html
import json
import os
import re
from pathlib import Path

import pytest

from aib import reportpage

LANGS = ("zh", "en")

W = {
    "zh": {
        "sep": "；",
        "target": "目标值",
        "computed": "算出值",
        "gap": "差值",
        "tol": "容差",
        "tol_none": "容差 未给出",
        "within": "在容差内",
        "yes": "是",
        "no": "否",
        "missing": "缺",
        "none": "无",
        "no_reason": "未附原因",
        "unknown_cause": "原因未查明",
        "basis": "口径",
        "base": "基期值",
        "current": "当期值",
        "rel": "相对差",
        "nobasis": "口径 缺",
        "pair_missing": "这两套数的口径差别未说明",
    },
    "en": {
        "sep": "; ",
        "target": "Target",
        "computed": "Computed",
        "gap": "Gap",
        "tol": "Tolerance",
        "tol_none": "Tolerance not given",
        "within": "within tolerance",
        "yes": "yes",
        "no": "no",
        "missing": "missing",
        "none": "none",
        "no_reason": "no reason given",
        "unknown_cause": "Cause not established",
        "basis": "basis",
        "base": "Base",
        "current": "Current",
        "rel": "Relative gap",
        "nobasis": "basis missing",
        "pair_missing": "Basis difference not stated",
    },
}

CAUSE = {
    "zh": "第三方退款统一记在次月，所以当期多出一块",
    "en": "Refunds from the partner were booked in the next month, so this period is larger",
}
EVIDENCE_FILE = "calc/out.json"
EVIDENCE_DATA = {"summary": {"rows": [{"name": "a", "v": 1}, {"name": "b", "v": 2}]}}


def make_ws(tmp_path: Path, lang_blocks: dict, *, with_evidence: bool = True) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir(parents=True)
    for lang, data in lang_blocks.items():
        (ws / f"report_blocks.{lang}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    if with_evidence:
        (ws / "calc").mkdir()
        (ws / EVIDENCE_FILE).write_text(json.dumps(EVIDENCE_DATA), encoding="utf-8")
    return ws


def blocks(lang: str, *, recon=None, sets=None) -> dict:
    data = {"标题": "Demo" if lang == "en" else "示例", "章节": [{"小标题": "S", "正文": "body"}]}
    if recon is not None:
        data["对账"] = recon
    if sets is not None:
        data["并排数"] = sets
    return data


def run(tmp_path: Path, make, *, with_evidence: bool = True, prepare=None):
    """make(lang) -> report blocks for that language. Returns (md, html, problems) per language.

    prepare(ws), when given, runs after the workspace is made and before draw (links, extra files)."""
    ws = make_ws(tmp_path, {lang: make(lang) for lang in LANGS}, with_evidence=with_evidence)
    if prepare is not None:
        prepare(ws)
    out = tmp_path / "out"
    result = reportpage.draw(ws, "both", out)
    got = {}
    for lang in LANGS:
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        page = (out / f"report.{lang}.html").read_text(encoding="utf-8")
        got[lang] = (md, page, [p for p in result["problems"] if p["lang"] == lang])
    return got, result, out


def line_with(md: str, text: str) -> str:
    lines = [x for x in md.split("\n") if text in x]
    assert lines, f"no line with {text!r}"
    return lines[0]


def page_text(page: str) -> str:
    return _html.unescape(re.sub(r"<[^>]+>", "", page))


def item(label="总额对账", **kw) -> dict:
    row = {"核对项": label, "目标值": 120, "算出值": 128.37, "差值": 8.37, "算出值口径": "yoy_rate"}
    row.update(kw)
    return {k: v for k, v in row.items() if v is not ...}


def expected_line(lang: str, label: str, parts: list[str]) -> str:
    head = f"- **{label}**：" if lang == "zh" else f"- **{label}**: "
    return head + W[lang]["sep"].join(parts)


def base_parts(lang: str, *, target="120", computed="128.37", basis="yoy_rate", gap="8.37") -> list[str]:
    w = W[lang]
    if lang == "zh":
        return [f"{w['target']} {target}", f"{w['computed']} {computed}（{w['basis']}：{basis}）", f"{w['gap']} {gap}"]
    return [f"{w['target']} {target}", f"{w['computed']} {computed} ({w['basis']}: {basis})", f"{w['gap']} {gap}"]


def both_forms(lang: str, line: str, md: str, page: str) -> None:
    assert line in md.split("\n"), line
    plain = line[2:].replace("**", "")
    assert plain in page_text(page), plain


# ---------- reconciliation: numbers as given ----------

@pytest.mark.parametrize("lang", LANGS)
def test_unmatched_numbers_are_copied_and_cause_is_not_established(tmp_path, lang):
    got, result, _out = run(tmp_path, lambda l: blocks(l, recon=[item()]))
    md, page, problems = got[lang]
    w = W[lang]
    parts = base_parts(lang) + [w["tol_none"], w["unknown_cause"]]
    both_forms(lang, expected_line(lang, "总额对账", parts), md, page)
    assert problems == []


@pytest.mark.parametrize("lang", LANGS)
def test_draw_computes_nothing_the_gap_is_the_one_given(tmp_path, lang):
    # target 10, computed 12, but the block says gap 5: the page shows 5 and does not fix it.
    row = item("自相矛盾的一行", 目标值=10, 算出值=12, 差值=5)
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, _p = got[lang]
    parts = base_parts(lang, target="10", computed="12", gap="5") + [W[lang]["tol_none"], W[lang]["unknown_cause"]]
    both_forms(lang, expected_line(lang, "自相矛盾的一行", parts), md, page)
    assert "差值 2" not in md and "Gap 2" not in md


# ---------- the cause: only with evidence that exists ----------

def cause(lang, evidence):
    return {"说明": CAUSE[lang], "证据": evidence}


GOOD_EVIDENCE = [{"路径": EVIDENCE_FILE, "字段": "summary.rows[1].v"}]


@pytest.mark.parametrize("lang", LANGS)
def test_cause_with_existing_evidence_is_drawn_with_its_evidence(tmp_path, lang):
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[item(原因=cause(l, GOOD_EVIDENCE))]))
    md, page, problems = got[lang]
    w = W[lang]
    if lang == "zh":
        tail = f"原因：{CAUSE[lang]}（证据：{EVIDENCE_FILE}，字段 summary.rows[1].v）"
    else:
        tail = f"Cause: {CAUSE[lang]} (evidence: {EVIDENCE_FILE}, field summary.rows[1].v)"
    parts = base_parts(lang) + [w["tol_none"], tail]
    both_forms(lang, expected_line(lang, "总额对账", parts), md, page)
    assert w["unknown_cause"] not in md
    assert problems == []


@pytest.mark.parametrize("lang", LANGS)
def test_file_only_evidence_is_enough_when_no_field_is_named(tmp_path, lang):
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[item(原因=cause(l, [{"路径": EVIDENCE_FILE}]))]))
    md, page, problems = got[lang]
    assert CAUSE[lang] in md and CAUSE[lang] in page_text(page)
    assert problems == []


def bad_causes(lang):
    return {
        "no_evidence_key": {"说明": CAUSE[lang]},
        "empty_evidence": {"说明": CAUSE[lang], "证据": []},
        "file_missing": {"说明": CAUSE[lang], "证据": [{"路径": "calc/not_there.json"}]},
        "field_missing": {"说明": CAUSE[lang], "证据": [{"路径": EVIDENCE_FILE, "字段": "summary.rows[5].v"}]},
        "one_good_one_bad": {"说明": CAUSE[lang], "证据": GOOD_EVIDENCE + [{"路径": "calc/not_there.json"}]},
        "outside_workspace": {"说明": CAUSE[lang], "证据": [{"路径": "../outside.json"}]},  # the file exists, one level above
        "cites_the_report_itself": {"说明": CAUSE[lang], "证据": [{"路径": "report_blocks.%s.json" % lang}]},
        "blank_path": {"说明": CAUSE[lang], "证据": [{"路径": "  "}]},
    }


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize(
    "shape",
    [
        "no_evidence_key",
        "empty_evidence",
        "file_missing",
        "field_missing",
        "one_good_one_bad",
        "outside_workspace",
        "cites_the_report_itself",
        "blank_path",
    ],
)
def test_without_valid_evidence_no_word_of_the_cause_is_drawn(tmp_path, lang, shape):
    (tmp_path / "outside.json").write_text("{}", encoding="utf-8")
    got, result, out = run(tmp_path, lambda l: blocks(l, recon=[item(原因=bad_causes(l)[shape])]))
    md, page, problems = got[lang]
    parts = base_parts(lang) + [W[lang]["tol_none"], W[lang]["unknown_cause"]]
    both_forms(lang, expected_line(lang, "总额对账", parts), md, page)
    for text in (md, page, page_text(page)):
        assert CAUSE[lang] not in text
    # not even a piece of it: the first clause of the sentence
    first = re.split(r"[，,]", CAUSE[lang])[0]
    assert first not in md and first not in page_text(page)
    assert problems and all(p["block"] == "对账[0]" for p in problems)
    assert (out / f"report.{lang}.md").is_file()  # the report still comes out


@pytest.mark.parametrize("lang", LANGS)
def test_evidence_without_a_cause_text_says_not_established_and_cites_nothing(tmp_path, lang):
    row = item(原因={"证据": GOOD_EVIDENCE})
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, _p = got[lang]
    parts = base_parts(lang) + [W[lang]["tol_none"], W[lang]["unknown_cause"]]
    both_forms(lang, expected_line(lang, "总额对账", parts), md, page)
    assert EVIDENCE_FILE not in md and EVIDENCE_FILE not in page_text(page)


@pytest.mark.parametrize("lang", LANGS)
def test_problem_names_the_evidence_that_does_not_exist(tmp_path, lang):
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[item(原因=bad_causes(l)["file_missing"])]))
    assert got[lang][2] == [
        {"lang": lang, "file": f"report_blocks.{lang}.json", "block": "对账[0]", "field": "原因.证据[0].路径"}
    ]
    got, *_ = run(tmp_path / "b", lambda l: blocks(l, recon=[item(原因=bad_causes(l)["field_missing"])]))
    assert got[lang][2] == [
        {"lang": lang, "file": f"report_blocks.{lang}.json", "block": "对账[0]", "field": "原因.证据[0].字段"}
    ]


@pytest.mark.parametrize("lang", LANGS)
def test_the_cause_text_is_not_leaked_as_an_extra_field(tmp_path, lang):
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[item(原因=bad_causes(l)["no_evidence_key"], 备注="x")]))
    md, page, _p = got[lang]
    assert "备注=x" in md  # other fields are still shown as written
    assert CAUSE[lang] not in md and CAUSE[lang] not in page_text(page)


# ---------- missing and null numbers ----------

@pytest.mark.parametrize("lang", LANGS)
def test_only_one_of_the_three_numbers_is_given(tmp_path, lang):
    row = {"核对项": "只给了目标", "目标值": 120}
    got, result, _ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, problems = got[lang]
    w = W[lang]
    parts = [f"{w['target']} 120", f"{w['computed']} {w['missing']}", f"{w['gap']} {w['missing']}", w["tol_none"]]
    both_forms(lang, expected_line(lang, "只给了目标", parts), md, page)
    assert sorted(p["field"] for p in problems if p["block"] == "对账[0]") == sorted(["算出值", "差值", "算出值口径"])
    # nothing was worked out from the one number that exists: 120 is the only number in the line
    line = line_with(md, "只给了目标")
    assert re.findall(r"\d+(?:\.\d+)?", line) == ["120"]


@pytest.mark.parametrize("lang", LANGS)
def test_computed_missing_is_not_computed_from_the_others(tmp_path, lang):
    row = {"核对项": "缺算出值", "目标值": 100, "差值": 5, "算出值口径": "yoy_diff"}
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, problems = got[lang]
    assert f"{W[lang]['computed']} {W[lang]['missing']}" in md
    assert "105" not in md and "105" not in page_text(page)
    assert [p["field"] for p in problems] == ["算出值"]


@pytest.mark.parametrize("lang", LANGS)
def test_null_computed_copies_the_reason_and_is_never_zero(tmp_path, lang):
    reasons = {"zh": "分母为 0，没有定义", "en": "the base is 0, so it is undefined"}
    reason = reasons[lang]
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[item("没算出来", 算出值=None, 差值=None, 未定义原因={"computed": reasons[l]})]))
    md, page, _p = got[lang]
    w = W[lang]
    line = line_with(md, "没算出来")
    if lang == "zh":
        assert f"{w['computed']} {w['none']}（{reason}）" in line
    else:
        assert f"{w['computed']} {w['none']} ({reason})" in line
    assert f"{w['computed']} 0" not in line and f"{w['computed']} 0.0" not in line
    assert reason in page_text(page)


@pytest.mark.parametrize("lang", LANGS)
def test_null_computed_without_a_reason_says_so_instead_of_zero(tmp_path, lang):
    row = item("没算出来", 算出值=None, 差值=None)
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    line = line_with(got[lang][0], "没算出来")
    w = W[lang]
    assert w["no_reason"] in line and f"{w['computed']} 0" not in line


@pytest.mark.parametrize("lang", LANGS)
def test_null_relative_gap_copies_the_reason_and_is_never_zero(tmp_path, lang):
    reason = {"zh": "目标是 0，相对差没有定义", "en": "the target is 0, so a relative gap is undefined"}
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[item("目标为零", 目标值=0, 相对差=None, 未定义原因={"relative_gap": reason[l]})]))
    md, page, _p = got[lang]
    line = line_with(md, "目标为零")
    w = W[lang]
    assert f"{w['rel']} {w['none']}" in line and reason[lang] in line
    assert f"{w['rel']} 0" not in line
    assert reason[lang] in page_text(page)


@pytest.mark.parametrize("lang", LANGS)
def test_base_current_and_relative_gap_are_shown_when_given(tmp_path, lang):
    row = item("带基期", 基期值=100, 当期值=535, 相对差=0.0263)
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, _p = got[lang]
    w = W[lang]
    line = line_with(md, "带基期")
    for piece in (f"{w['base']} 100", f"{w['current']} 535", f"{w['rel']} 0.0263"):
        assert piece in line and piece in page_text(page)


# ---------- tolerance ----------

TOLERANCE_WORDS = ["对上", "没对上", "在容差内", "within tolerance", "closed", "matched", "not matched", "match"]


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("flag", [True, False, ...])
def test_no_tolerance_means_no_verdict_only_the_gap(tmp_path, lang, flag):
    row = item("无容差", 容差=None, 是否在容差内=flag)
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, _p = got[lang]
    line = line_with(md, "无容差")
    assert W[lang]["tol_none"] in line
    for text in (md.replace(W[lang]["tol_none"], ""), page_text(page).replace(W[lang]["tol_none"], "")):
        for word in TOLERANCE_WORDS:
            assert word not in text, word
    assert f"{W[lang]['gap']} 8.37" in line and f"{W[lang]['gap']} 8.37" in page_text(page)


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("flag,word", [(True, "yes"), (False, "no")])
def test_with_a_tolerance_the_flag_is_copied(tmp_path, lang, flag, word):
    row = item("有容差", 容差=0.5, 是否在容差内=flag)
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, _p = got[lang]
    w = W[lang]
    line = line_with(md, "有容差")
    verdict = w["yes"] if flag else w["no"]
    if lang == "zh":
        assert f"{w['tol']} 0.5" in line and f"{w['within']}：{verdict}" in line
    else:
        assert f"{w['tol']} 0.5" in line and f"{w['within']}: {verdict}" in line


# ---------- basis of the computed value ----------

@pytest.mark.parametrize("lang", LANGS)
def test_basis_is_written_next_to_the_computed_value(tmp_path, lang):
    rows = [item("增速", 算出值口径="yoy_rate"), item("差值型", 算出值口径="yoy_diff")]
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=rows))
    md, page, _p = got[lang]
    w = W[lang]
    for label, basis in (("增速", "yoy_rate"), ("差值型", "yoy_diff")):
        line = line_with(md, f"**{label}**")
        if lang == "zh":
            assert f"{w['computed']} 128.37（{w['basis']}：{basis}）" in line
        else:
            assert f"{w['computed']} 128.37 ({w['basis']}: {basis})" in line


@pytest.mark.parametrize("lang", LANGS)
def test_missing_basis_is_written_as_missing_and_listed(tmp_path, lang):
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[item(算出值口径=...)]))
    md, page, problems = got[lang]
    line = line_with(md, "总额对账")
    assert W[lang]["nobasis"] in line
    assert [p["field"] for p in problems] == ["算出值口径"]


# ---------- side-by-side figures ----------

def three_sets(lang):
    names = {"zh": ("口径甲", "口径乙", "口径丙"), "en": ("Set A", "Set B", "Set C")}[lang]
    return [
        {"编号": "a", "标签": names[0], "数值": 100},
        {"编号": "b", "标签": names[1], "数值": 98.5},
        {"编号": "c", "标签": names[2], "数值": 97},
    ]


def diff(lang, a, b, text=None):
    return {"甲": a, "乙": b, "说明": text or f"{a}-{b} {'differ in the day range' if lang == 'en' else '差在日期范围'}"}


def pair_line(lang, left, right, text):
    return f"- {left} 与 {right}：{text}" if lang == "zh" else f"- {left} vs {right}: {text}"


@pytest.mark.parametrize("lang", LANGS)
def test_every_pair_has_its_basis_line(tmp_path, lang):
    names = [s["标签"] for s in three_sets(lang)]
    diffs = [diff(lang, "a", "b"), diff(lang, "b", "c"), diff(lang, "a", "c")]
    got, *_ = run(tmp_path, lambda l: blocks(l, sets=[{"数集": three_sets(l), "口径差别": [diff(l, d["甲"], d["乙"]) for d in diffs]}]))
    md, page, problems = got[lang]
    for (i, j), d in zip(((0, 1), (1, 2), (0, 2)), diffs):
        both_forms(lang, pair_line(lang, names[i], names[j], diff(lang, d["甲"], d["乙"])["说明"]), md, page)
    assert W[lang]["pair_missing"] not in md
    assert problems == []
    for text in ("100", "98.5", "97"):
        assert text in md and text in page_text(page)


@pytest.mark.parametrize("lang", LANGS)
def test_a_pair_without_a_basis_line_says_not_stated(tmp_path, lang):
    names = [s["标签"] for s in three_sets(lang)]
    diffs = [diff(lang, "a", "b"), diff(lang, "a", "c")]  # b-c is missing
    got, *_ = run(tmp_path, lambda l: blocks(l, sets=[{"数集": three_sets(l), "口径差别": [diff(l, d["甲"], d["乙"]) for d in diffs]}]))
    md, page, problems = got[lang]
    both_forms(lang, pair_line(lang, names[1], names[2], W[lang]["pair_missing"]), md, page)
    assert md.count(W[lang]["pair_missing"]) == 1
    assert [p["field"] for p in problems] == ["口径差别.b-c"]
    assert all(p["block"] == "并排数[0]" for p in problems)


@pytest.mark.parametrize("lang", LANGS)
def test_pair_may_be_written_in_either_order(tmp_path, lang):
    names = [s["标签"] for s in three_sets(lang)]
    got, *_ = run(tmp_path, lambda l: blocks(l, sets=[{"数集": three_sets(l)[:2], "口径差别": [diff(l, "b", "a", "x")]}]))
    md, page, problems = got[lang]
    both_forms(lang, pair_line(lang, names[0], names[1], "x"), md, page)
    assert problems == []


@pytest.mark.parametrize("lang", LANGS)
def test_no_basis_lines_at_all_lists_every_pair_as_not_stated(tmp_path, lang):
    got, *_ = run(tmp_path, lambda l: blocks(l, sets=[{"数集": three_sets(l)}]))
    md, page, problems = got[lang]
    assert md.count(W[lang]["pair_missing"]) == 3
    assert sorted(p["field"] for p in problems) == ["口径差别.a-b", "口径差别.a-c", "口径差别.b-c"]


@pytest.mark.parametrize("lang", LANGS)
def test_blank_basis_text_counts_as_not_stated(tmp_path, lang):
    got, *_ = run(tmp_path, lambda l: blocks(l, sets=[{"数集": three_sets(l)[:2], "口径差别": [{"甲": "a", "乙": "b", "说明": "  "}]}]))
    assert got[lang][0].count(W[lang]["pair_missing"]) == 1


@pytest.mark.parametrize("lang", LANGS)
def test_a_basis_line_for_an_unknown_set_is_listed_and_not_drawn(tmp_path, lang):
    got, *_ = run(
        tmp_path,
        lambda l: blocks(l, sets=[{"数集": three_sets(l)[:2], "口径差别": [diff(l, "a", "b", "ok-text"), diff(l, "a", "zzz", "ghost-text")]}]),
    )
    md, page, problems = got[lang]
    assert "ghost-text" not in md and "ghost-text" not in page_text(page)
    assert [p["field"] for p in problems] == ["口径差别[1].乙"]
    assert md.count(W[lang]["pair_missing"]) == 0


@pytest.mark.parametrize("lang", LANGS)
def test_text_may_be_given_in_both_languages_and_the_right_one_is_used(tmp_path, lang):
    def make(l):
        sets = [
            {"编号": "a", "标签": {"zh": "甲套", "en": "Set A"}, "数值": 1},
            {"编号": "b", "标签": {"zh": "乙套", "en": "Set B"}, "数值": 2},
        ]
        return blocks(l, sets=[{"数集": sets, "口径差别": [{"甲": "a", "乙": "b", "说明": {"zh": "只差一个过滤条件", "en": "one filter differs"}}]}])

    got, *_ = run(tmp_path, make)
    md, _page, problems = got[lang]
    assert (pair_line(lang, "甲套", "乙套", "只差一个过滤条件") if lang == "zh" else pair_line(lang, "Set A", "Set B", "one filter differs")) in md.split("\n")
    assert problems == []


# ---------- nothing else changes ----------

@pytest.mark.parametrize("lang", LANGS)
def test_without_the_new_blocks_the_report_has_no_new_section(tmp_path, lang):
    got, *_ = run(tmp_path, lambda l: blocks(l))
    md, page, problems = got[lang]
    for word in ("对账", "并排数", "Reconciliation", "Side-by-side"):
        assert word not in md and word not in page
    assert problems == []


# ---------- calc reconcile's own output can be pasted in (its English names are read) ----------

def calc_output(**kw) -> dict:
    out = {
        "computed_basis": "yoy_rate",
        "base": 200,
        "current": 226,
        "computed": 0.13,
        "target": 0.12,
        "gap": 0.01,
        "relative_gap": 0.0833333,
        "tolerance": 0.1,
        "tolerance_kind": "relative_gap",
        "within_tolerance": True,
        "undefined_reasons": {},
        "rows_used": 12,
    }
    out.update(kw)
    if out["within_tolerance"] is True:  # the fixture must agree with itself
        assert out["relative_gap"] <= out["tolerance"]
    return out


@pytest.mark.parametrize("lang", LANGS)
def test_calc_reconcile_output_is_read_as_it_is(tmp_path, lang):
    row = dict(calc_output(), check="同比对账")
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, problems = got[lang]
    w = W[lang]
    if lang == "zh":
        parts = [
            "目标值 0.12", "算出值 0.13（口径：yoy_rate）", "差值 0.01", "容差 0.1（类型：relative_gap）", "在容差内：是",
            "基期值 200", "当期值 226", "相对差 0.0833333", "rows_used=12", "原因未查明",
        ]
    else:
        parts = [
            "Target 0.12", "Computed 0.13 (basis: yoy_rate)", "Gap 0.01", "Tolerance 0.1 (kind: relative_gap)",
            "within tolerance: yes", "Base 200", "Current 226", "Relative gap 0.0833333", "rows_used=12", "Cause not established",
        ]
    both_forms(lang, expected_line(lang, "同比对账", parts), md, page)
    assert problems == []


@pytest.mark.parametrize("lang", LANGS)
def test_calc_reconcile_nulls_come_with_their_reasons_copied(tmp_path, lang):
    reasons = {
        "computed": "基期为 0，变化率没有值",
        "gap": "算出值没有值，差没有值",
        "relative_gap": "算出值没有值，相对差没有值",
        "within_tolerance": "差没有值，无法和容差比较",
    }
    row = dict(
        calc_output(computed=None, gap=None, relative_gap=None, within_tolerance=None, undefined_reasons=reasons),
        check="基期为零",
    )
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, problems = got[lang]
    line = line_with(md, "基期为零")
    w = W[lang]
    open_, close = ("（", "）") if lang == "zh" else (" (", ")")
    for name, logical in (("computed", "computed"), ("gap", "gap"), ("rel", "relative_gap"), ("within", "within_tolerance")):
        shown = {"computed": w["computed"], "gap": w["gap"], "rel": w["rel"], "within": w["within"]}[name]
        assert f"{shown} {w['none']}{open_}{reasons[logical]}{close}" in line, (name, line)
        assert reasons[logical] in page_text(page)
    assert f"{w['computed']} 0" not in line and f"{w['gap']} 0" not in line and f"{w['rel']} 0" not in line
    assert w["unknown_cause"] not in line  # no gap number, so no cause line
    assert problems == []


@pytest.mark.parametrize("lang", LANGS)
def test_a_null_number_without_a_reason_in_the_dict_says_no_reason_given(tmp_path, lang):
    row = dict(calc_output(computed=None, gap=None, undefined_reasons={"relative_gap": "x"}), check="缺原因")
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    line = line_with(got[lang][0], "缺原因")
    w = W[lang]
    open_, close = ("（", "）") if lang == "zh" else (" (", ")")
    assert f"{w['computed']} {w['none']}{open_}{w['no_reason']}{close}" in line
    assert f"{w['gap']} {w['none']}{open_}{w['no_reason']}{close}" in line


@pytest.mark.parametrize("lang", LANGS)
def test_pasted_calc_output_without_tolerance_still_has_no_verdict(tmp_path, lang):
    row = dict(calc_output(tolerance=None, tolerance_kind=None, within_tolerance=None), check="无容差粘贴")
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, _p = got[lang]
    line = line_with(md, "无容差粘贴")
    assert W[lang]["tol_none"] in line
    for text in (md.replace(W[lang]["tol_none"], ""), page_text(page).replace(W[lang]["tol_none"], "")):
        for word in TOLERANCE_WORDS:
            assert word not in text, word
    assert "relative_gap" not in line and "tolerance_kind" not in line


@pytest.mark.parametrize("lang", LANGS)
def test_cause_in_the_english_shape_needs_evidence_too(tmp_path, lang):
    good = {"zh": CAUSE["zh"], "en": CAUSE["en"], "evidence": [{"path": EVIDENCE_FILE, "field": "summary.rows[0].name"}]}
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[dict(calc_output(gap=3), check="甲", cause=good)]))
    md, page, problems = got[lang]
    assert CAUSE[lang] in md and CAUSE[lang] in page_text(page)
    assert EVIDENCE_FILE in md and "summary.rows[0].name" in md
    assert problems == []
    bad = {"zh": CAUSE["zh"], "en": CAUSE["en"], "evidence": [{"path": EVIDENCE_FILE, "field": "summary.rows[9].name"}]}
    got, *_ = run(tmp_path / "b", lambda l: blocks(l, recon=[dict(calc_output(gap=3), check="甲", cause=bad)]))
    md, page, problems = got[lang]
    assert CAUSE[lang] not in md and CAUSE[lang] not in page_text(page) and W[lang]["unknown_cause"] in md
    assert [p["field"] for p in problems] == ["原因.证据[0].字段"]


@pytest.mark.parametrize("lang", LANGS)
def test_english_shaped_side_by_side_block_is_read(tmp_path, lang):
    def make(l):
        sets = [
            {"id": "a", "label_zh": "甲套", "label_en": "Set A", "value": 1},
            {"id": "b", "label_zh": "乙套", "label_en": "Set B", "value": 2},
        ]
        diffs = [{"a": "b", "b": "a", "basis_zh": "差一个过滤条件", "basis_en": "one filter differs"}]
        data = blocks(l)
        data["compare_sets"] = [{"sets": sets, "diffs": diffs}]
        data["reconcile"] = [dict(calc_output(), check="x")]
        return data

    got, *_ = run(tmp_path, make)
    md, page, problems = got[lang]
    expected = pair_line(lang, "甲套", "乙套", "差一个过滤条件") if lang == "zh" else pair_line(lang, "Set A", "Set B", "one filter differs")
    assert expected in md.split("\n")
    assert problems == []


# ---------- the report block is recognised by being the same file, not by its name ----------
#
# The box is a case-sensitive Linux file system: the upper-case-name case below is checked
# there only. What a case-insensitive disk does with it cannot be verified on this box.

def cite(lang, path, field=None):
    entry = {"路径": path}
    if field is not None:
        entry["字段"] = field
    return {"说明": CAUSE[lang], "证据": [entry]}


def link_cases(tmp_path):
    """name -> (prepare(ws, lang), the path to cite). All of them must NOT draw the cause."""

    def outside_dir():
        d = tmp_path / "outside_dir"
        d.mkdir(exist_ok=True)
        (d / "out.json").write_text("{}", encoding="utf-8")
        return d

    def symlink_outside(ws, lang):
        (tmp_path / "outside.json").write_text("{}", encoding="utf-8")
        (ws / "calc" / "ext.json").symlink_to(tmp_path / "outside.json")

    def symlink_to_block(ws, lang):
        (ws / "calc" / "blocks.json").symlink_to(ws / f"report_blocks.{lang}.json")

    def symlink_to_other_language_block(ws, lang):
        other = "en" if lang == "zh" else "zh"
        (ws / "calc" / "blocks.json").symlink_to(ws / f"report_blocks.{other}.json")

    def hardlink_to_block(ws, lang):
        os.link(ws / f"report_blocks.{lang}.json", ws / "calc" / "copy.json")

    def hardlink_to_other_language_block(ws, lang):
        other = "en" if lang == "zh" else "zh"
        os.link(ws / f"report_blocks.{other}.json", ws / "calc" / "copy.json")

    def hardlink_in_the_root(ws, lang):
        os.link(ws / f"report_blocks.{lang}.json", ws / "renamed.json")

    def dir_symlink_outside(ws, lang):
        (ws / "linkdir").symlink_to(outside_dir(), target_is_directory=True)

    def dir_symlink_to_workspace_root(ws, lang):
        (ws / "rootlink").symlink_to(ws, target_is_directory=True)

    def dir_symlink_itself(ws, lang):
        (ws / "dirlink").symlink_to(ws / "calc", target_is_directory=True)

    def nothing(ws, lang):
        pass

    return {
        "symlink_to_file_outside_workspace": (symlink_outside, lambda lang: "calc/ext.json"),
        "symlink_to_report_block": (symlink_to_block, lambda lang: "calc/blocks.json"),
        "symlink_to_other_language_block": (symlink_to_other_language_block, lambda lang: "calc/blocks.json"),
        "hardlink_to_report_block": (hardlink_to_block, lambda lang: "calc/copy.json"),
        "hardlink_to_other_language_block": (hardlink_to_other_language_block, lambda lang: "calc/copy.json"),
        "hardlink_to_report_block_in_the_root": (hardlink_in_the_root, lambda lang: "renamed.json"),
        "dir_symlink_leading_outside": (dir_symlink_outside, lambda lang: "linkdir/out.json"),
        "dir_symlink_back_to_the_root": (dir_symlink_to_workspace_root, lambda lang: f"rootlink/report_blocks.{lang}.json"),
        "dir_symlink_cited_itself": (dir_symlink_itself, lambda lang: "dirlink"),
        "dot_segments_to_report_block": (nothing, lambda lang: f"calc/../report_blocks.{lang}.json"),
        "upper_case_name_of_report_block": (nothing, lambda lang: f"REPORT_BLOCKS.{lang.upper()}.JSON"),
    }


LINK_SHAPES = [
    "symlink_to_file_outside_workspace",
    "symlink_to_report_block",
    "symlink_to_other_language_block",
    "hardlink_to_report_block",
    "hardlink_to_other_language_block",
    "hardlink_to_report_block_in_the_root",
    "dir_symlink_leading_outside",
    "dir_symlink_back_to_the_root",
    "dir_symlink_cited_itself",
    "dot_segments_to_report_block",
    "upper_case_name_of_report_block",
]


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("shape", LINK_SHAPES)
def test_a_link_or_other_name_for_the_report_or_for_a_file_outside_is_no_evidence(tmp_path, lang, shape):
    prepare, path_of = link_cases(tmp_path)[shape]
    got, result, out = run(
        tmp_path,
        lambda l: blocks(l, recon=[item(原因=cite(l, path_of(l)))]),
        prepare=lambda ws: prepare(ws, lang),
    )
    md, page, problems = got[lang]
    parts = base_parts(lang) + [W[lang]["tol_none"], W[lang]["unknown_cause"]]
    both_forms(lang, expected_line(lang, "总额对账", parts), md, page)
    first = re.split(r"[，,]", CAUSE[lang])[0]
    for text in (md, page, page_text(page)):
        assert CAUSE[lang] not in text and first not in text
    assert [p["field"] for p in problems] == ["原因.证据[0].路径"]
    assert (out / f"report.{lang}.md").is_file()


def test_the_link_cases_are_not_vacuous_the_cited_path_really_exists(tmp_path):
    # every case except the upper-case name points at something that really is there, and the
    # links are the kind the case says (so a pass of the cases above is not a pass for a missing file)
    for name, (prepare, path_of) in link_cases(tmp_path).items():
        ws = make_ws(tmp_path / name, {l: blocks(l) for l in LANGS})
        prepare(ws, "zh")
        target = ws / path_of("zh")
        if name == "upper_case_name_of_report_block":
            assert not target.exists()  # a case-sensitive file system: only this box's behaviour is checked
            continue
        assert target.exists(), name
        if name.startswith("hardlink_to_report_block"):
            assert os.path.samefile(target, ws / "report_blocks.zh.json") and not target.is_symlink()
        if name == "hardlink_to_other_language_block":
            assert os.path.samefile(target, ws / "report_blocks.en.json")
        if name.startswith(("symlink", "dir_symlink")):
            assert any(p.is_symlink() for p in [target, *target.parents] if ws in p.parents or p == target)
        if name == "symlink_to_report_block":
            assert os.path.samefile(target, ws / "report_blocks.zh.json")


def good_links(ws, lang):
    (ws / "calc" / "evidence_link.json").symlink_to(ws / "calc" / "out.json")  # a symlink that stays inside
    os.link(ws / "calc" / "out.json", ws / "calc" / "evidence_copy.json")  # a hard link to ordinary evidence
    (ws / "calc" / f"report_blocks.{lang}.json").write_text(json.dumps(EVIDENCE_DATA), encoding="utf-8")  # same name, other file
    (ws / "dirlink").symlink_to(ws / "calc", target_is_directory=True)  # a directory link that stays inside


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize(
    "path_of",
    [
        lambda lang: "calc/evidence_link.json",
        lambda lang: "calc/evidence_copy.json",
        lambda lang: f"calc/report_blocks.{lang}.json",
        lambda lang: "dirlink/out.json",
    ],
    ids=["symlink_inside", "hardlink_to_ordinary_evidence", "same_name_other_file", "dir_symlink_inside"],
)
def test_links_that_stay_inside_and_lead_to_real_evidence_are_still_evidence(tmp_path, lang, path_of):
    got, *_ = run(
        tmp_path,
        lambda l: blocks(l, recon=[item(原因=cite(l, path_of(l), "summary.rows[1].v"))]),
        prepare=lambda ws: good_links(ws, lang),
    )
    md, page, problems = got[lang]
    assert CAUSE[lang] in md and CAUSE[lang] in page_text(page)
    assert W[lang]["unknown_cause"] not in md
    assert problems == []


# ---------- the per-row detail of calc reconcile is drawn row by row, never as Python text ----------

def scan_row(n, **kw) -> dict:
    row = {"row": n, "check": f"row {n}", "target": 10 * n, "computed": 10 * n, "gap": 0,
           "computed_basis": "sum"}
    row.update(kw)
    return row


def body_text(page: str) -> str:
    """The text of the page without its style and script contents (they have braces of their own)."""
    return page_text(re.sub(r"<(style|script)\b.*?</\1>", "", page, flags=re.S))


def no_python_text(text: str) -> None:
    for bad in ("{'", "'}", "[{", "}]", "{\"", "None", "True", "False"):
        assert bad not in text, (bad, text)
    assert "{" not in text and "}" not in text


@pytest.mark.parametrize("lang", LANGS)
def test_rows_of_a_pasted_result_each_get_their_own_line(tmp_path, lang):
    rows = [scan_row(1), scan_row(2, target=20, computed=21, gap=1, original=None), scan_row(3, label=None)]
    row = dict(calc_output(), check="汇总核对", rows=rows)
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, problems = got[lang]
    w = W[lang]
    lines = [x for x in md.split("\n") if x.startswith("- **")]
    assert [x.split("**")[1] for x in lines] == ["汇总核对", "row 1", "row 2", "row 3"]
    assert "rows=" not in lines[0] and "rows[" not in lines[0]
    assert f"{w['target']} 10" in lines[1] and f"{w['computed']} 10" in lines[1] and "row=1" in lines[1]
    assert f"{w['target']} 20" in lines[2] and f"{w['computed']} 21" in lines[2] and f"{w['gap']} 1" in lines[2]
    assert f"original={w['none']}" in lines[2] and f"label={w['none']}" in lines[3]
    no_python_text(md)
    no_python_text(body_text(page))
    assert problems == []


@pytest.mark.parametrize("lang", LANGS)
def test_an_entry_that_is_only_rows_has_no_line_of_its_own(tmp_path, lang):
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[{"rows": [scan_row(1), scan_row(2)]}]))
    md, page, problems = got[lang]
    assert [x.split("**")[1] for x in md.split("\n") if x.startswith("- **")] == ["row 1", "row 2"]
    assert problems == []


@pytest.mark.parametrize("lang", LANGS)
def test_a_row_without_a_name_is_listed_in_problems_with_its_place(tmp_path, lang):
    nameless = {k: v for k, v in scan_row(2).items() if k != "check"}
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[dict(calc_output(), check="汇总", rows=[scan_row(1), nameless, "oops"])]))
    md, page, problems = got[lang]
    assert sorted((p["block"], p["field"]) for p in problems) == [
        ("对账[0].rows[1]", "核对项"),
        ("对账[0].rows[2]", "对账内容"),
    ]
    assert len([x for x in md.split("\n") if x.startswith("- **")]) == 3  # parent, row 1, the nameless row
    no_python_text(md)


@pytest.mark.parametrize("lang", LANGS)
def test_rows_that_are_not_dicts_are_not_split_but_still_not_python_text(tmp_path, lang):
    row = dict(calc_output(), check="标量行", rows=[1, 2])
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, problems = got[lang]
    line = line_with(md, "标量行")
    assert "rows[0]=1" in line and "rows[1]=2" in line
    no_python_text(md)
    assert problems == []


@pytest.mark.parametrize("lang", LANGS)
def test_nested_extra_fields_are_written_by_path_and_never_as_python_text(tmp_path, lang):
    row = dict(calc_output(), check="嵌套", scan={"rows_used": 3, "by": {"a": 1, "b": [2, None]}}, empty={}, tags=["x", "y"])
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, problems = got[lang]
    line = line_with(md, "嵌套")
    w = W[lang]
    for piece in ("scan.rows_used=3", "scan.by.a=1", "scan.by.b[0]=2", f"scan.by.b[1]={w['none']}", f"empty={w['none']}", "tags[0]=x", "tags[1]=y"):
        assert piece in line, piece
    no_python_text(md)
    no_python_text(body_text(page))
    assert problems == []


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("key", ["目标值", "算出值", "差值", "容差", "基期值", "当期值", "相对差"])
def test_a_structure_where_a_number_belongs_is_not_written_as_python_text(tmp_path, lang, key):
    row = item("结构当数", **{key: {"x": 1, "y": [2]}})
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[row]))
    md, page, _p = got[lang]
    assert "x=1, y[0]=2" in line_with(md, "结构当数")
    no_python_text(md)
    no_python_text(body_text(page))


@pytest.mark.parametrize("lang", LANGS)
def test_a_known_key_pasted_with_the_same_numbers_still_draws_as_before(tmp_path, lang):
    # the guard for the row split: an entry whose "rows" is absent is drawn exactly as one line
    got, *_ = run(tmp_path, lambda l: blocks(l, recon=[item()]))
    md, page, problems = got[lang]
    assert len([x for x in md.split("\n") if x.startswith("- **")]) == 1
    assert problems == []
