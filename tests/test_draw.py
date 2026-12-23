"""`draw`: lay out the report blocks the AI wrote. Layout and drawing only.

These tests call the card 7 drawing functions (render_bar_svg, render_waterfall_svg,
render_daily_svg, render_report_md) through `draw`, so on a branch that does not
have card 7 yet they stay red.

All names and numbers in tests/fixtures/draw are made up.
"""

from __future__ import annotations

import ast
import copy
import json
import re
import shutil
from pathlib import Path

import pytest

from aib import reportpage

FIXTURES = Path(__file__).parent / "fixtures" / "draw"
LANGS = ("zh", "en")
NUMBER = re.compile(r"[−+\-]?\d[\d,]*(?:\.\d+)?%?")
BANNER_WORDS = ["⚠", "阻断", "不能用", "存疑", "blocked", "Blocked", "BLOCKED", "warning", "Warning"]


def load(lang: str) -> dict:
    return json.loads((FIXTURES / f"report_blocks.{lang}.json").read_text(encoding="utf-8"))


def make_ws(tmp_path: Path, *, zh: dict | None = None, en: dict | None = None, name: str = "ws") -> Path:
    ws = tmp_path / name
    ws.mkdir()
    for lang, data in (("zh", zh), ("en", en)):
        if data is not None:
            (ws / f"report_blocks.{lang}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return ws


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def chart_count(data: dict) -> int:
    return sum(len(sec.get("图", [])) for sec in data["章节"])


@pytest.fixture()
def full(tmp_path):
    ws = make_ws(tmp_path, zh=load("zh"), en=load("en"))
    out = tmp_path / "out"
    result = reportpage.draw(ws, "both", out)
    return ws, out, result


# ---------- 1. both languages come out ----------

def test_both_languages_are_written(full):
    ws, out, result = full
    for lang in LANGS:
        assert (out / f"report.{lang}.md").is_file()
        assert (out / f"report.{lang}.html").is_file()
    assert result["problems"] == []
    assert set(result) == {"files", "sections", "charts", "problems"}
    assert result["sections"] == {"zh": 4, "en": 4}
    assert result["charts"] == {"zh": 4, "en": 4}
    for path in result["files"]:
        assert Path(path).is_file()


def test_each_language_uses_its_own_blocks_and_is_not_translated(full):
    _, out, _ = full
    zh, en = load("zh"), load("en")
    assert zh["标题"] in read(out / "report.zh.md") and zh["标题"] in read(out / "report.zh.html")
    assert en["标题"] in read(out / "report.en.md") and en["标题"] in read(out / "report.en.html")
    assert zh["标题"] not in read(out / "report.en.md")
    assert en["标题"] not in read(out / "report.zh.md")
    assert '<html lang="zh">' in read(out / "report.zh.html")
    assert '<html lang="en">' in read(out / "report.en.html")


def test_one_language_only_writes_only_that_language(tmp_path):
    ws = make_ws(tmp_path, zh=load("zh"), en=load("en"))
    out = tmp_path / "out"
    result = reportpage.draw(ws, "en", out)
    assert (out / "report.en.md").is_file() and (out / "report.en.html").is_file()
    assert not (out / "report.zh.md").exists() and not (out / "report.zh.html").exists()
    assert list(result["sections"]) == ["en"] and result["problems"] == []


def test_out_defaults_to_the_workspace(tmp_path):
    ws = make_ws(tmp_path, zh=load("zh"), en=load("en"))
    result = reportpage.draw(ws)
    assert (ws / "report.zh.md").is_file() and (ws / "report.en.html").is_file()
    assert result["sections"] == {"zh": 4, "en": 4}


# ---------- 2. every section is there, in the order of the blocks ----------

def test_sections_are_all_present_in_block_order(full):
    _, out, _ = full
    for lang in LANGS:
        titles = [sec["小标题"] for sec in load(lang)["章节"]]
        md_titles = re.findall(r"^## (.*)$", read(out / f"report.{lang}.md"), flags=re.M)
        assert md_titles[: len(titles)] == titles
        html_titles = re.findall(r"<h3>(.*?)</h3>", read(out / f"report.{lang}.html"))
        assert html_titles == titles


def test_a_reversed_unsorted_block_list_keeps_its_order(tmp_path):
    data = load("zh")
    data["章节"] = list(reversed(data["章节"]))
    data["章节"][0]["图"][0]["行"] = [  # values deliberately not in any order
        {"日期": "周四", "序列": "当期", "数值": 9}, {"日期": "周一", "序列": "当期", "数值": 1},
        {"日期": "周四", "序列": "基期", "数值": 8}, {"日期": "周一", "序列": "基期", "数值": 2},
    ]
    ws = make_ws(tmp_path, zh=data)
    reportpage.draw(ws, "zh", tmp_path / "o")
    md_titles = re.findall(r"^## (.*)$", read(tmp_path / "o" / "report.zh.md"), flags=re.M)
    titles = [sec["小标题"] for sec in data["章节"]]
    assert md_titles[: len(titles)] == titles


# ---------- 3. every chart block is drawn ----------

def test_every_chart_block_is_drawn_and_inlined(full):
    _, out, result = full
    for lang in LANGS:
        md = read(out / f"report.{lang}.md")
        refs = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", md)
        assert len(refs) == chart_count(load(lang)) == 4
        for ref in refs:
            svg = read(out / ref)
            assert svg.lstrip().startswith("<svg") and "</svg>" in svg
        html = read(out / f"report.{lang}.html")
        assert html.count('<figure class="chart"><svg') == 4
        assert "<script" not in html


def test_the_four_chart_types_match_the_card_7_and_card_9_functions(full):
    from aib import report

    _, out, _ = full
    zh = load("zh")
    steps = [{"label": "华东", "value": -42300}, {"label": "华南", "value": -31900},
             {"label": "其余", "value": 8700, "is_residual": True}]
    expect = {
        "s0_c0": report.render_waterfall_svg(steps, base=1200000, current=1134500,
                                             title=zh["章节"][0]["图"][0]["标题"], unit="元", lang="zh")["svg"],
        "s1_c0": report.render_bar_svg(
            [{"label": "门店", "value": -58000, "share": 0.885}, {"label": "线上", "value": -7500, "share": 0.115}],
            title="分渠道的变化", lang="zh")["svg"],
        "s2_c0": report.render_daily_svg(
            [{"day": d, "series": s, "value": v} for s, rows in (
                ("current", [("周一", 170000), ("周二", 168000), ("周三", 161500), ("周四", 160000)]),
                ("base", [("周一", 171000), ("周二", 169500), ("周三", 172000), ("周四", 171800)]))
             for d, v in rows],
            title="每日销售额：本周对比上周", unit="元", lang="zh")["svg"],
        "s3_c0": reportpage.render_range_svg(
            [{"period_label": p, "change": c} for p, c in
             (("W1", 1.4), ("W2", -0.6), ("W3", 2.1), ("W4", -1.2), ("W5", 0.3), ("W6", 0.9))],
            current_change=-5.46, band_low=-1.2, band_high=2.1, unit="%", lang="zh")["svg"],
    }
    for name, svg in expect.items():
        assert read(out / "charts" / "zh" / f"{name}.svg") == svg


# ---------- 4. numbers appear exactly as written ----------

def test_numbers_in_blocks_appear_unchanged_in_md_and_html(full):
    _, out, _ = full
    for lang in LANGS:
        data = load(lang)
        md, html = read(out / f"report.{lang}.md"), read(out / f"report.{lang}.html")
        wanted = []
        for sec in data["章节"]:
            wanted += NUMBER.findall(sec["正文"]) and [m.group(0) for m in NUMBER.finditer(sec["正文"])]
            for table in sec.get("表格", []):
                for row in table["行"]:
                    wanted += [cell for cell in row if NUMBER.fullmatch(cell)]
        assert len(wanted) >= 12
        for number in wanted:
            assert number in md, number
            assert number in html, number
        for check in data["核对证据"]:
            for key in ("期望值", "实算值", "差值"):
                assert str(check[key]) in md and str(check[key]) in html, (lang, key)


def test_a_check_that_does_not_match_is_shown_as_it_is(full):
    _, out, _ = full
    md, html = read(out / "report.zh.md"), read(out / "report.zh.html")
    assert "渠道占比加总" in md and "渠道占比加总" in html
    assert "gap=-0.0123457" in md and "closed=False" in md
    assert "-0.0123457" in html and "没对上" in html
    for text in (md, html):
        assert not any(word in text for word in BANNER_WORDS)


def test_drawing_does_not_change_the_input_files(tmp_path):
    ws = make_ws(tmp_path, zh=load("zh"), en=load("en"))
    before = {p.name: p.read_bytes() for p in ws.iterdir()}
    reportpage.draw(ws, "both", tmp_path / "o")
    assert {p.name: p.read_bytes() for p in ws.iterdir()} == before


# ---------- 5. missing fields: draw what can be drawn, list every gap ----------

def broken_zh() -> dict:
    data = load("zh")
    del data["章节"][1]["正文"]
    del data["章节"][0]["图"][0]["当期"]
    del data["章节"][2]["图"][0]["行"][3]["数值"]
    del data["核对证据"][0]["是否对上"]
    return data


def test_missing_fields_are_listed_and_everything_else_is_written(tmp_path):
    ws = make_ws(tmp_path, zh=broken_zh())
    out = tmp_path / "o"
    result = reportpage.draw(ws, "zh", out)
    file = "report_blocks.zh.json"
    got = {(p["lang"], p["file"], p["block"], p["field"]) for p in result["problems"]}
    assert got == {
        ("zh", file, "章节[1]", "正文"),
        ("zh", file, "章节[0].图[0]", "当期"),
        ("zh", file, "章节[2].图[0]", "行.数值"),
        ("zh", file, "核对证据[0]", "是否对上"),
    }
    assert len(result["problems"]) == 4
    assert all(set(p) == {"lang", "file", "block", "field"} for p in result["problems"])
    assert result["sections"] == {"zh": 4}
    assert result["charts"] == {"zh": 2}  # two of the four charts lack data
    md, html = read(out / "report.zh.md"), read(out / "report.zh.html")
    for sec in load("zh")["章节"]:  # no block is dropped
        assert sec["小标题"] in md and sec["小标题"] in html
    assert md.count("![") == 4  # the charts that could not be drawn keep their place
    assert "从上周的 1,200,000 到本周的 1,134,500" in html


def test_missing_fields_add_no_banner_and_no_extra_sentence(tmp_path):
    ws = make_ws(tmp_path, zh=load("zh"), name="full")
    broken = make_ws(tmp_path, zh=broken_zh(), name="broken")
    reportpage.draw(ws, "zh", tmp_path / "a")
    reportpage.draw(broken, "zh", tmp_path / "b")
    for name in ("report.zh.md", "report.zh.html"):
        full_lines = set(read(tmp_path / "a" / name).splitlines())
        for line in read(tmp_path / "b" / name).splitlines():
            if line in full_lines:
                continue
            assert not any(word in line for word in BANNER_WORDS), line
        assert not any(word in read(tmp_path / "b" / name) for word in BANNER_WORDS)


def test_missing_top_level_fields_are_listed(tmp_path):
    ws = make_ws(tmp_path, zh={"章节": [{"小标题": "只有一节", "正文": "正文 12,345"}]})
    out = tmp_path / "o"
    result = reportpage.draw(ws, "zh", out)
    assert {(p["block"], p["field"]) for p in result["problems"]} == {("报告", "标题")}
    assert "只有一节" in read(out / "report.zh.md") and "12,345" in read(out / "report.zh.html")
    ws2 = make_ws(tmp_path, zh={"标题": "只有标题"}, name="ws2")
    result2 = reportpage.draw(ws2, "zh", tmp_path / "o2")
    assert {(p["block"], p["field"]) for p in result2["problems"]} == {("报告", "章节")}
    assert "只有标题" in read(tmp_path / "o2" / "report.zh.md")


def test_unknown_chart_type_and_bad_numbers_do_not_raise(tmp_path):
    data = load("zh")
    data["章节"][0]["图"][0]["类型"] = "饼图"
    data["章节"][1]["图"][0]["行"][0]["数值"] = "不是数字"
    ws = make_ws(tmp_path, zh=data)
    result = reportpage.draw(ws, "zh", tmp_path / "o")
    got = {(p["block"], p["field"]) for p in result["problems"]}
    assert ("章节[0].图[0]", "类型") in got and ("章节[1].图[0]", "参数格式") in got
    assert result["sections"] == {"zh": 4}


# ---------- 6. missing files, bad files, bad language ----------

def test_a_missing_file_is_a_problem_and_the_other_language_still_comes_out(tmp_path):
    ws = make_ws(tmp_path, zh=load("zh"))
    out = tmp_path / "o"
    result = reportpage.draw(ws, "both", out)
    assert result["problems"] == [{"lang": "en", "file": "report_blocks.en.json", "block": None, "field": None}]
    assert (out / "report.zh.md").is_file() and (out / "report.zh.html").is_file()
    assert not (out / "report.en.md").exists()
    assert result["sections"] == {"zh": 4, "en": 0}


def test_no_files_at_all_lists_both_and_raises_nothing(tmp_path):
    ws = make_ws(tmp_path)
    result = reportpage.draw(ws, "both", tmp_path / "o")
    assert [p["file"] for p in result["problems"]] == ["report_blocks.zh.json", "report_blocks.en.json"]
    assert all(p["block"] is None and p["field"] is None for p in result["problems"])
    assert result["files"] == []


def test_a_file_that_is_not_json_is_a_problem(tmp_path):
    ws = make_ws(tmp_path)
    (ws / "report_blocks.zh.json").write_text("{not json", encoding="utf-8")
    result = reportpage.draw(ws, "zh", tmp_path / "o")
    assert len(result["problems"]) == 1 and result["problems"][0]["file"] == "report_blocks.zh.json"
    assert result["files"] == []


def test_an_unknown_language_is_a_problem_and_not_an_exception(tmp_path):
    ws = make_ws(tmp_path, zh=load("zh"))
    result = reportpage.draw(ws, "fr", tmp_path / "o")
    assert [p["field"] for p in result["problems"]] == ["lang"] and result["files"] == []


# ---------- 7. only the report blocks are read ----------

def test_other_workspace_files_do_not_change_the_output(tmp_path):
    plain = make_ws(tmp_path, zh=load("zh"), en=load("en"), name="plain")
    busy = make_ws(tmp_path, zh=load("zh"), en=load("en"), name="busy")
    for name in ("calc_result.json", "notes.json", "findings.json", "answer.json"):
        (busy / name).write_text('{"标题": "不该出现的内容 999,999", "章节": []}', encoding="utf-8")
    reportpage.draw(plain, "both", tmp_path / "a")
    reportpage.draw(busy, "both", tmp_path / "b")
    for name in ("report.zh.md", "report.zh.html", "report.en.md", "report.en.html"):
        assert read(tmp_path / "a" / name) == read(tmp_path / "b" / name)
        assert "999,999" not in read(tmp_path / "b" / name)


# ---------- 8. the source of draw makes no choices ----------

def draw_functions() -> list[ast.FunctionDef]:
    tree = ast.parse(Path(reportpage.__file__).read_text(encoding="utf-8"))
    found = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and (n.name == "draw" or n.name.startswith("_draw_"))]
    assert {n.name for n in found} >= {"draw", "_draw_chart", "_draw_section", "_draw_one_language"}
    return found


def test_draw_source_has_no_picking_sorting_thresholds_or_arithmetic():
    banned_calls = {"sorted", "min", "max", "sum", "round", "abs", "float", "int", "filter", "reversed", "any", "all"}
    banned_methods = {"sort", "reverse", "pop", "remove", "insert", "setdefault"}
    for fn in draw_functions():
        for node in ast.walk(fn):
            if isinstance(node, ast.Call):
                f = node.func
                assert not (isinstance(f, ast.Name) and f.id in banned_calls), (fn.name, f.id)
                assert not (isinstance(f, ast.Attribute) and f.attr in banned_methods), (fn.name, f.attr)
            if isinstance(node, ast.Compare):
                assert not any(isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in node.ops), fn.name
            if isinstance(node, ast.BinOp):
                assert isinstance(node.op, ast.Add), (fn.name, type(node.op).__name__)
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
                raise AssertionError(f"{fn.name} slices a list: that would drop items")
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int):
                raise AssertionError(f"{fn.name} takes an item by position")


def test_draw_source_reads_only_the_report_block_files():
    for fn in draw_functions():
        for node in ast.walk(fn):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and ".json" in node.value:
                if node.value == ast.get_docstring(fn, clean=False):
                    continue
                assert node.value == ".json" or node.value.startswith("report_blocks."), (fn.name, node.value)
            if isinstance(node, ast.Attribute):
                assert node.attr not in {"iterdir", "glob", "rglob", "listdir"}, (fn.name, node.attr)


def test_draw_source_has_no_words_that_judge_or_block():
    for fn in draw_functions():
        text = ast.get_source_segment(Path(reportpage.__file__).read_text(encoding="utf-8"), fn) or ""
        code_only = re.sub(r'"""[\s\S]*?"""', "", text)
        for word in ("threshold", "banner", "block_", "unusual", "verdict", "warn"):
            assert word not in code_only.lower(), (fn.name, word)


def test_the_fixture_is_copied_into_a_workspace_like_an_ai_would(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    for lang in LANGS:
        shutil.copy(FIXTURES / f"report_blocks.{lang}.json", ws)
    result = reportpage.draw(ws, "both")
    assert result["problems"] == [] and result["sections"] == {"zh": 4, "en": 4}
    assert result["charts"] == {"zh": 4, "en": 4}
    assert sorted(Path(p).name for p in result["files"] if p.endswith((".md", ".html"))) == [
        "report.en.html", "report.en.md", "report.zh.html", "report.zh.md"]


def test_the_input_blocks_are_deep_equal_after_loading_twice(tmp_path):
    a = copy.deepcopy(load("zh"))
    ws = make_ws(tmp_path, zh=a)
    r1 = reportpage.draw(ws, "zh", tmp_path / "o1")
    r2 = reportpage.draw(ws, "zh", tmp_path / "o2")
    assert read(tmp_path / "o1" / "report.zh.md") == read(tmp_path / "o2" / "report.zh.md")
    assert r1["sections"] == r2["sections"] and a == load("zh")


# ---------- check evidence field names (lead's decision: the card 2 check output names) ----------

def test_check_evidence_uses_the_card_2_field_names_in_one_constant():
    cols = reportpage._DRAW_CHECK_COLS
    assert cols["期望值"] == "want" and cols["实算值"] == "got"
    assert cols["差值"] == "gap" and cols["是否对上"] == "closed"
    assert set(cols) == {"核对项", "期望值", "实算值", "差值", "是否对上"}
    # no second key set and no synonym list in the block mapping
    assert not {"expected", "actual", "diff", "matched"} & set(cols.values())


def test_old_check_field_names_appear_only_in_the_hand_over_to_the_layout_functions():
    source = Path(reportpage.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    old = {"expected", "actual", "diff", "matched"}
    for fn in draw_functions():
        for node in ast.walk(fn):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value not in old, (fn.name, node.value)
    holders = [
        n.targets[0].id for n in tree.body
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
        and isinstance(n.value, ast.Dict)
        and {k.value for k in n.value.keys if isinstance(k, ast.Constant)} & {"got", "want", "gap", "closed"}
        and {v.value for v in n.value.values if isinstance(v, ast.Constant)} & old
    ]
    assert holders == []  # the rename layer is gone


# ---------- check evidence in the card 2 shape: check / got / want / gap / closed ----------

CHECK_KEYS = {"核对项": "check", "期望值": "want", "实算值": "got", "差值": "gap", "是否对上": "closed"}


def with_checks(rows: list) -> dict:
    data = load("zh")
    data["核对证据"] = rows
    return data


def test_main_chart_and_segments_add_up_rows_keep_their_extra_keys(tmp_path, monkeypatch):
    from aib import report

    rows = [
        {"核对项": "main-chart", "期望值": -65500.0, "实算值": -65500.0, "差值": 0.0, "是否对上": True,
         "labels": ["华东", "华南"], "sum_base": 1200000.0},
        {"核对项": "segments-add-up", "期望值": 1.0, "实算值": 0.9876543, "差值": -0.0123457, "是否对上": False,
         "closed_base": True},
    ]
    seen = []
    real = report.render_report_md

    def spy(*args, **kwargs):
        seen.append(kwargs.get("checks"))
        return real(*args, **kwargs)

    monkeypatch.setattr(report, "render_report_md", spy)
    ws = make_ws(tmp_path, zh=with_checks(rows))
    out = tmp_path / "o"
    result = reportpage.draw(ws, "zh", out)
    assert result["problems"] == []
    md, html = read(out / "report.zh.md"), read(out / "report.zh.html")
    for name in ("main-chart", "segments-add-up", "-65500.0", "0.9876543", "-0.0123457"):
        assert name in md and name in html, name
    checks = [c for c in seen if c]  # the call that carries the checks
    assert checks and checks[0][0]["labels"] == ["华东", "华南"] and checks[0][0]["sum_base"] == 1200000.0
    assert checks[0][1]["closed_base"] is True
    assert "sum_base=1200000.0" in md and "closed_base=True" in md  # shown as written, in card 7 output


def test_each_of_the_five_check_fields_is_listed_when_missing(tmp_path):
    base = {"核对项": "main-chart", "期望值": 1.0, "实算值": 1.0, "差值": 0.0, "是否对上": True}
    for chinese in CHECK_KEYS:
        row = {k: v for k, v in base.items() if k != chinese}
        ws = make_ws(tmp_path, zh=with_checks([row]), name=f"ws_{CHECK_KEYS[chinese]}")
        result = reportpage.draw(ws, "zh", tmp_path / f"o_{CHECK_KEYS[chinese]}")
        assert {(p["block"], p["field"]) for p in result["problems"]} == {("核对证据[0]", chinese)}, chinese
    ok = make_ws(tmp_path, zh=with_checks([dict(base, labels=["x"])]), name="ws_ok")
    assert reportpage.draw(ok, "zh", tmp_path / "o_ok")["problems"] == []


def test_nan_is_read_and_shown_as_NaN_and_is_not_a_missing_field(tmp_path):
    row = {"核对项": "main-chart", "期望值": 5.0, "实算值": float("nan"), "差值": float("nan"), "是否对上": False}
    ws = make_ws(tmp_path, zh=with_checks([row]))
    assert "NaN" in (ws / "report_blocks.zh.json").read_text(encoding="utf-8")  # the file holds a bare NaN
    out = tmp_path / "o"
    result = reportpage.draw(ws, "zh", out)
    assert result["problems"] == []
    md, html = read(out / "report.zh.md"), read(out / "report.zh.html")
    assert "got=NaN" in md and "gap=NaN" in md and "want=5.0" in md
    assert html.count('<td class="r">NaN</td>') == 2
    assert not re.search(r"\bnan\b", md) and not re.search(r"\bnan\b", html)  # never the lower-case Python spelling


def test_html_check_table_shows_extra_keys_as_written_and_no_old_field_names(tmp_path):
    rows = [
        {"核对项": "main-chart", "期望值": -65500.0, "实算值": -65500.0, "差值": 0.0, "是否对上": True,
         "labels": "华东|华南", "sum_base": 1200000.0},
        {"核对项": "segments-add-up", "期望值": 1.0, "实算值": 0.9876543, "差值": -0.0123457, "是否对上": False,
         "closed_base": True},
    ]
    ws = make_ws(tmp_path, zh=with_checks(rows))
    out = tmp_path / "o"
    result = reportpage.draw(ws, "zh", out)
    assert result["problems"] == []
    html = read(out / "report.zh.html")
    assert html.count('<section class="checks">') == 1
    for shown in ("main-chart", "segments-add-up", "labels=华东|华南", "sum_base=1200000.0", "closed_base=True",
                  "-0.0123457", "0.9876543"):
        assert shown in html, shown
    assert not re.search(r"\b(expected|actual|diff|matched|check_name)\b", html)
