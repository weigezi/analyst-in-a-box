"""One analysis run as one self-contained HTML page (offline: no script, font, image or link leaves the file).

`aib run` writes record.json, report.<lang>.md and, through this module, report.<lang>.html. The page has two layers:

- the case layer (this question): what moved, whether it is unusual, the stages the question went through, the trace of each
  stage and the source of every number;
- the structure layer (the workspace): what the workspace has already saved and every question reuses.

Every number on the page is shown through `Nums`, which records the file and the field path it came from, so the
"Sources" tab can list them and a reader can click any number to see where it comes from. This module formats and
links; it does no business arithmetic. Counts of checks and of cells are counted, not computed, and say so.
"""

from __future__ import annotations

import html
import json
import math
import re
import shlex
from pathlib import Path

from . import netpage, report
from .explain import World, entry_text
from .report import PUNCT, T, bar_svg, daily_svg, fmt, pct, pp, waterfall_svg
from .workspace import Workspace, label

TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "report"

STAGE_IDS = ("intake", "p0", "p1", "p2", "p3", "p4", "p5")
PHASE_OF = {"intake": None, "p0": "P0", "p1": "P1", "p2": "P2", "p3": "P3", "p4": "P4", "p5": "P5"}

UI = {
    "zh": {
        "page_suffix": "分析报告",
        "tab_sum": "本次结论", "tab_full": "报告全文", "tab_grid": "格子/环节", "tab_trace": "过程与 trace",
        "tab_src": "出处", "tab_struct": "工作区已沉淀",
        "layer_case": "案例层 · 这一次的问答", "layer_struct": "结构层 · 工作区里沉淀的，每次复用",
        "headline": "一句话结论", "num_hint": "带虚线的数字可以点开，看它来自哪个文件的哪个字段。",
        "full_note": "这是 report.zh.md 的全文，图嵌在原位；只是换成网页排版，文字没改。",
        "stage_intake": "录入", "stage_p0": "问清问题", "stage_p1": "数据体检", "stage_p2": "数学拆解",
        "stage_p3": "对上现实", "stage_p4": "动作和责任方", "stage_p5": "出报告",
        "stage_sub_intake": "建工作区（一次，复用）", "stage_sub_p0": "问的是什么、跟谁比", "stage_sub_p1": "这些数能不能信",
        "stage_sub_p2": "哪一块变了（脚本算）", "stage_sub_p3": "现实里发生了什么", "stage_sub_p4": "谁该做什么", "stage_sub_p5": "交付与自检",
        "st_done": "完成", "st_part": "有缺口", "st_bad": "有问题", "st_empty": "没产出", "st_ref": "来自结构层",
        "pop_title": "出处", "pop_more": "到出处表看", "how_count": "数出来的：{how}",
        "blocked_banner": "交付前自检没通过，下面的数还不是发现：",
        "base_empty_banner": "基期没有数据，无法比较。",
        "current_empty_banner": "本期没有数据，无法比较。",
        "both_empty_banner": "基期和本期都没有数据，无法比较。",
        "data_banner": "数据存疑：{items}", "note_banner": "数据说明：{items}",
        "per_day_banner": "两期天数不同（本期 {cur} 天、基期 {base} 天），按日均比较。",
        "k_change": "变化", "k_levels": "基期 → 本期", "k_unusual": "算不算异常", "k_quality": "数据体检",
        "k_wrong": "算错档（不过即拦）", "k_data_tier": "数据档（不过标存疑）",
        "k_evidence": "证据档（参考）", "k_coverage": "覆盖度", "k_fp": "报告指纹", "k_writes": "写入工作区",
        "cov_none": "只说了在哪，没说为什么", "cov_note": "{e}/{n} 处变化有记录可引", "cov_suspect": "（数据存疑，先不算覆盖）",
        "ok_all": "全部通过", "n_of": "{a}/{b} 通过", "fp_same": "重新算一遍：一致", "fp_diff": "重新算一遍：不一致，record.json 被改过",
        "writes_zero": "0 处", "writes_note": "这次提问只读工作区；纠正才会写入。",
        "v_unusual_low": "明显偏低", "v_unusual_high": "明显偏高", "v_within": "在通常范围内", "v_none": "判断不了",
        "z_note": "稳健 z 值 {z}", "no_history": "历史太短，判断不了。",
        "three": "三句话", "where": "变化在哪", "nature": "算不算异常", "clues": "线索",
        "blocked_none": "自检没通过，不下结论。", "base_none": "基期没有数据。",
        "range_title": "过去各期的变化，和这一期落在哪",
        "range_note": "灰柱是过去各期同口径的变化，绿带是中间一半的范围，红虚线是异常门槛，蓝/红柱是这一期。",
        "range_now": "本期", "range_usual": "通常范围", "range_line": "异常线", "range_short": "历史太短，画不出范围。",
        "charts_title": "拆解的图", "who_title": "谁该做什么", "confirm_title": "待你确认", "checks_title": "没通过的检查",
        "grid_title": "这道题走过的每一步", "grid_note": "点格子跳到那一步的 trace。绿框是有产出，橙框是有缺口，红框是有问题，灰虚线是没产出，青框来自结构层。",
        "wsbar": "工作区（结构层）", "wsbar_body": "每一步都读它；这次提问写回 {n} 处。", "wsbar_link": "看已沉淀了什么 →",
        "cells_title": "拆过的格子", "c_dim": "维度", "c_scope": "范围", "c_top": "最大一组", "c_share": "占变动幅度", "c_rule": "停还是接着切",
        "gaps_title": "缺口汇总", "gap_phase": "环节", "gap_text": "缺口", "gap_src": "记录在", "gap_kind": "来源",
        "gap_script": "脚本", "gap_human": "人工", "no_gaps": "没有缺口。",
        "trace_sum": "trace：命令 · 输入 · 输出 · 决定 · 检查 · 出处", "raw": "原始 JSON", "raw_cut": "（只显示前 {n} 个字符）",
        "t_item": "项", "t_content": "内容", "t_steps": "环节里的步骤", "t_command": "命令", "t_inputs": "输入", "t_outputs": "关键输出",
        "t_decisions": "决定", "t_checks": "检查", "t_prov": "出处", "t_none": "没有",
        "src_title": "出处一览", "src_note": "页面上每个带虚线的数字都在这里登记：显示的值、来自哪个文件、字段路径，以及页面生成时有没有和 record.json 对上。",
        "src_val": "显示的值", "src_file": "文件", "src_path": "字段路径", "src_check": "核对", "src_used": "出现次数",
        "chk_match": "和 record.json 一致", "chk_mismatch": "不一致", "chk_count": "数出来的", "chk_other": "来自工作区文件，没有逐项核对",
        "src_files": "这次运行留下的文件", "src_defs": "口径版本",
        "stage_empty_p3": "没产出：没有哪一处变化集中到需要解释，或者工作区里还没有可引的原因。",
        "stage_empty_p4": "没产出：工作区里还没有登记这些地方的负责人和动作。",
        "stage_empty_p1": "没跑：工作区的设置有问题，数据体检没有做。",
        "i_body": "{a} 个数据来源 · {b} 个指标 · {c} 个维度，沉淀在工作区里，这次提问没有重做，也没有改。",
        "p0_body": "指标 {m}，本期 {cur}，对比 {base}（{rule}）。", "p0_rule_given": "你给定的窗口",
        "win_previous_window": "上一期同长窗口", "win_same_weekdays_364_days": "去年同周（364 天）",
        "win_calendar_month_last_year": "去年同月", "win_calendar_month": "上一自然月",
        "win_month_to_date": "上月同日累计", "win_same_weekday_last_week": "上周同星期",
        "p0_gap_ask": "没有记录你确认过这个理解（指标、对比期），问题原话是工具外给的。",
        "p0_gap_none": "没有记下问题原话，也没有记录你确认过指标和对比期。",
        "p0_gap_adjust": "工具调整过窗口：{what}。",
        "p1_body": "{a}/{b} 项体检通过。", "p1_none": "体检没跑。",
        "p2_body": "变化 {chg}，{verdict}（稳健 z {z}）；{h} 个公式拆，{c} 刀切分。",
        "p2_gap_nobreak": "没有算出拆解：{why}。", "p2_gap_err": "有维度没算出来：{what}。",
        "p3_body": "{n} 处变化要解释：{e} 处有可引的原因，{h} 处只有待确认的推测，{g} 处没有原因，{d} 处数据存疑。",
        "p3_gap_h": "{h} 处原因还没有人确认。", "p3_gap_g": "{g} 处变化没有记录的原因。", "p3_gap_d": "数据存疑，原因先不下结论。",
        "p4_body": "{n} 个动作，涉及 {o}。", "p4_gap": "有 {n} 处变化没有登记动作。",
        "p5_body": "体检 {q} · 算错 {w} · 数据 {d} · 证据 {e}；写入工作区 {wr} 处。",
        "p5_gap_blocked": "交付前自检没通过：{items}。", "p5_gap_flag": "标存疑：{items}。", "p5_gap_confirm": "还有 {n} 项等你确认，确认之后才会沉淀进工作区。",
        "cmd_note": "从问清问题到出报告是同一条 run 命令里的六段。", "cmd_intake": "aib init / aib confirm（一次，建好工作区）",
        "in_config": "run 配置", "in_files": "读了这些工作区文件",
        "o_levels": "基期 / 本期", "o_verdict": "判断", "o_market": "大盘判断", "o_factor": "公式拆 {i}：最大一项 {f}，占 {s}",
        "o_cut": "第 {i} 刀 {d}：最大一组 {k}，占变动幅度 {s}", "o_slot": "{s}：{st}", "o_no": "（无）",
        "o_cites": "{n} 条引用", "o_actions": "动作",
        "d_none": "这一环节没有走判断表。", "prov_record": "record.json 里的 {p}",
        "slot_explained": "有可引的原因", "slot_hypothesis": "待确认的推测", "slot_gap": "没有原因", "slot_data_suspect": "数据存疑",
        "tier_label": "可信度", "tier_fact": "事实", "tier_confirm": "待确认", "tier_inference": "AI 推断", "tier_data": "数据已验证",
        "cause_label": "你可能还不知道", "cause_possible": "可能的原因（待确认）", "cause_gap": "还没有可引的原因",
        "meta": "运行 {rid} · 指标 {m} · 本期 {cur} 对比 {base} · 生成于 {at}",
        "lang_link": "English", "graph_title": "业务知识图谱", "graph_note": "可拖动、可点开看出处；和 knowledge.html 是同一张图。",
        "graph_label": "业务知识图谱",
        "in_range": "在通常范围内", "empty_dash": "—",
        "how_keys_sources": "数 project.yaml 里 sources 下的键", "how_keys_metrics": "数 model.yaml 里 metrics 下的键",
        "how_keys_dimensions": "数 model.yaml 里 dimensions 下的键",
        "how_qc_ok": "quality.checks 里 status 为 ok 的条数", "how_qc_n": "quality.checks 条数",
        "how_wrong_ok": "checks 里 tier=wrong 且 pass 的条数", "how_wrong_n": "checks 里 tier=wrong 的条数",
        "how_data_ok": "checks 里 tier=data 且 pass 的条数", "how_data_n": "checks 里 tier=data 的条数",
        "how_evid_ok": "checks 里 tier=evidence 且 pass 的条数", "how_evid_n": "checks 里 tier=evidence 的条数",
        "how_writes": "这次提问写入工作区的条数（为 0）", "how_count_generic": "从多条字段数出来的",
        "how_horiz": "公式拆的条数", "how_cuts": "切分刀数",
        "how_cov_null": "record 里 coverage.share 为空，页面按 0% 显示",
        "clue_none": "没有",
    },
    "en": {
        "page_suffix": "Analysis report",
        "tab_sum": "This conclusion", "tab_full": "Full report", "tab_grid": "Cells / stages", "tab_trace": "Process & trace",
        "tab_src": "Sources", "tab_struct": "Saved in workspace",
        "layer_case": "Case layer · this question", "layer_struct": "Structure layer · saved in the workspace, reused every time",
        "headline": "In one sentence", "num_hint": "Dashed numbers open: they say which file and field they come from.",
        "full_note": "The full text of report.en.md with the charts in place; same words, laid out as a page.",
        "stage_intake": "Intake", "stage_p0": "Clarify the question", "stage_p1": "Data health check", "stage_p2": "Break it down",
        "stage_p3": "Reality check", "stage_p4": "Actions & owners", "stage_p5": "Report",
        "stage_sub_intake": "build the workspace (once, reused)", "stage_sub_p0": "what, against what", "stage_sub_p1": "can the numbers be trusted",
        "stage_sub_p2": "which slice moved (by script)", "stage_sub_p3": "what happened in reality", "stage_sub_p4": "who does what", "stage_sub_p5": "deliver and self-check",
        "st_done": "done", "st_part": "has a gap", "st_bad": "has a problem", "st_empty": "no output", "st_ref": "from structure",
        "pop_title": "Source", "pop_more": "see in Sources", "how_count": "counted: {how}",
        "blocked_banner": "A pre-delivery check failed; none of the numbers below is a finding yet:",
        "base_empty_banner": "The base period has no data; cannot compare.",
        "current_empty_banner": "The current period has no data; cannot compare.",
        "both_empty_banner": "Base and current periods both have no data; cannot compare.",
        "data_banner": "Data in doubt: {items}", "note_banner": "Data note: {items}",
        "per_day_banner": "The two periods have different lengths (current {cur} days, base {base} days); comparing daily averages.",
        "k_change": "Change", "k_levels": "Base → current", "k_unusual": "Is it unusual", "k_quality": "Data health",
        "k_wrong": "Arithmetic (blocks if failed)", "k_data_tier": "Data (marks suspect)",
        "k_evidence": "Evidence (reference only)", "k_coverage": "Coverage", "k_fp": "Report fingerprint", "k_writes": "Written to the workspace",
        "cov_none": "Says where it moved, not why", "cov_note": "{e} of {n} changes have a record to cite", "cov_suspect": "(data in doubt; coverage not counted)",
        "ok_all": "all pass", "n_of": "{a}/{b} pass", "fp_same": "recomputed: same", "fp_diff": "recomputed: different; record.json was changed",
        "writes_zero": "0", "writes_note": "A question only reads the workspace; only a correction writes to it.",
        "v_unusual_low": "clearly low", "v_unusual_high": "clearly high", "v_within": "within the usual range", "v_none": "cannot tell",
        "z_note": "robust z {z}", "no_history": "History is too short to tell.",
        "three": "Three lines", "where": "Where it moved", "nature": "Is it unusual", "clues": "Clues",
        "blocked_none": "A check failed; no conclusion is drawn.", "base_none": "The base period has no data.",
        "range_title": "Past periods' change, and where this one falls",
        "range_note": "Grey bars: past periods on the same basis. Green band: the middle half. Red dashed: the unusual lines. Blue or red bar: this period.",
        "range_now": "now", "range_usual": "usual range", "range_line": "unusual line", "range_short": "History is too short to draw a range.",
        "charts_title": "Breakdown charts", "who_title": "Who does what", "confirm_title": "To confirm", "checks_title": "Checks that failed",
        "grid_title": "Every step this question went through", "grid_note": "Click a cell to jump to that step's trace. Green: output; amber: has a gap; red: has a problem; grey dashed: no output; teal: from the structure layer.",
        "wsbar": "Workspace (structure layer)", "wsbar_body": "Every step reads it; this question wrote {n} things back.", "wsbar_link": "See what is saved →",
        "cells_title": "Cells that were cut", "c_dim": "Dimension", "c_scope": "Scope", "c_top": "Largest group", "c_share": "Share of all movement", "c_rule": "Stop or go on",
        "gaps_title": "Gaps", "gap_phase": "Stage", "gap_text": "Gap", "gap_src": "Recorded in", "gap_kind": "Source",
        "gap_script": "script", "gap_human": "human", "no_gaps": "No gaps.",
        "trace_sum": "trace: command · inputs · outputs · decisions · checks · sources", "raw": "Raw JSON", "raw_cut": "(first {n} characters only)",
        "t_item": "Item", "t_content": "Content", "t_steps": "Steps in this stage", "t_command": "Command", "t_inputs": "Inputs", "t_outputs": "Key outputs",
        "t_decisions": "Decisions", "t_checks": "Checks", "t_prov": "Sources", "t_none": "none",
        "src_title": "Where each number comes from", "src_note": "Every dashed number on the page is listed here: the value shown, the file and field path it came from, and whether it matched record.json when the page was written.",
        "src_val": "Value shown", "src_file": "File", "src_path": "Field path", "src_check": "Check", "src_used": "Times shown",
        "chk_match": "matches record.json", "chk_mismatch": "does not match", "chk_count": "counted", "chk_other": "from a workspace file; not checked item by item",
        "src_files": "Files this run left", "src_defs": "Definition versions",
        "stage_empty_p3": "No output: no change was concentrated enough to explain, or the workspace has no cause on record to cite.",
        "stage_empty_p4": "No output: no owner or action is recorded for these places in the workspace.",
        "stage_empty_p1": "Not run: the workspace has problems, so data health was not checked.",
        "i_body": "{a} data sources · {b} metrics · {c} dimensions, saved in the workspace; this question did not redo or change them.",
        "p0_body": "Metric {m}, current {cur}, against {base} ({rule}).", "p0_rule_given": "window you gave",
        "win_previous_window": "previous window of the same length", "win_same_weekdays_364_days": "same weekdays 364 days earlier",
        "win_calendar_month_last_year": "same calendar month last year", "win_calendar_month": "previous calendar month",
        "win_month_to_date": "month-to-date last month", "win_same_weekday_last_week": "same weekday last week",
        "p0_gap_ask": "Nothing records that you confirmed this reading (metric, comparison); the question was given outside the tool.",
        "p0_gap_none": "The question was not recorded in your words, and nothing records that you confirmed the metric and the comparison.",
        "p0_gap_adjust": "The tool adjusted the windows: {what}.",
        "p1_body": "{a} of {b} health checks pass.", "p1_none": "Health checks were not run.",
        "p2_body": "Change {chg}, {verdict} (robust z {z}); {h} formula splits, {c} cuts.",
        "p2_gap_nobreak": "No breakdown was computed: {why}.", "p2_gap_err": "A dimension could not be computed: {what}.",
        "p3_body": "{n} changes to explain: {e} with a cause to cite, {h} with only a hypothesis to confirm, {g} with no cause, {d} in doubt.",
        "p3_gap_h": "{h} causes are not confirmed by anyone yet.", "p3_gap_g": "{g} changes have no recorded cause.", "p3_gap_d": "Data in doubt; no cause is concluded for now.",
        "p4_body": "{n} actions, owners: {o}.", "p4_gap": "{n} changes have no recorded action.",
        "p5_body": "health {q} · arithmetic {w} · data {d} · evidence {e}; written to the workspace: {wr}.",
        "p5_gap_blocked": "A pre-delivery check failed: {items}.", "p5_gap_flag": "Flagged in doubt: {items}.", "p5_gap_confirm": "{n} items wait for you; only after you confirm do they settle into the workspace.",
        "cmd_note": "From Clarify the question to Report are six segments of the one run command.", "cmd_intake": "aib init / aib confirm (once, builds the workspace)",
        "in_config": "run config", "in_files": "workspace files read",
        "o_levels": "base / current", "o_verdict": "verdict", "o_market": "market verdict", "o_factor": "formula split {i}: largest term {f}, {s}",
        "o_cut": "cut {i} {d}: largest group {k}, {s} of all movement", "o_slot": "{s}: {st}", "o_no": "(none)",
        "o_cites": "{n} citations", "o_actions": "actions",
        "d_none": "No decision table was used in this stage.", "prov_record": "{p} in record.json",
        "slot_explained": "has a cause to cite", "slot_hypothesis": "hypothesis to confirm", "slot_gap": "no cause", "slot_data_suspect": "data in doubt",
        "tier_label": "Trust", "tier_fact": "fact", "tier_confirm": "to confirm", "tier_inference": "AI inference", "tier_data": "data-verified",
        "cause_label": "You may not know", "cause_possible": "Possible cause (to confirm)", "cause_gap": "No cause to cite yet",
        "meta": "Run {rid} · metric {m} · current {cur} vs {base} · written {at}",
        "lang_link": "中文", "graph_title": "Business knowledge graph", "graph_note": "Drag, click for sources; the same graph as knowledge.html.",
        "graph_label": "Business knowledge graph",
        "in_range": "within the usual range", "empty_dash": "—",
        "how_keys_sources": "count of keys under sources in project.yaml", "how_keys_metrics": "count of keys under metrics in model.yaml",
        "how_keys_dimensions": "count of keys under dimensions in model.yaml",
        "how_qc_ok": "quality.checks with status ok", "how_qc_n": "number of quality.checks",
        "how_wrong_ok": "checks with tier=wrong that pass", "how_wrong_n": "checks with tier=wrong",
        "how_data_ok": "checks with tier=data that pass", "how_data_n": "checks with tier=data",
        "how_evid_ok": "checks with tier=evidence that pass", "how_evid_n": "checks with tier=evidence",
        "how_writes": "rows this question wrote into the workspace (none)", "how_count_generic": "counted from several fields",
        "how_horiz": "number of formula splits", "how_cuts": "number of cuts",
        "how_cov_null": "coverage.share is null in the record; shown as 0%",
        "clue_none": "none",
    },
}


# ---------- provenance of every displayed number ----------

def _e(x) -> str:
    return html.escape(str(x), quote=True)


def _plain(v):
    """A value as plain JSON data."""
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if v is None or isinstance(v, (bool, int, str)):
        return v
    return str(v)


_MISSING = object()


def resolve(state, path: str):
    """The value at a path like `cuts[0].result.top1_abs_share`; `_MISSING` when the record has no such field."""
    cur = state
    for key, idx in re.findall(r"([^.\[\]]+)|\[(\d+)\]", path):
        try:
            cur = cur[int(idx)] if idx else cur[key]
        except (KeyError, IndexError, TypeError):
            return _MISSING
    return cur


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    return a == b or str(a) == str(b)


class Nums:
    """Every number the page shows goes through `n`: it comes back as a span with a popup naming its file and field path,
    and the row is kept for the Sources tab. `how` marks a number that was counted from several fields, not read from one."""

    def __init__(self, lang: str = "zh", state: dict | None = None):
        self.lang, self.ui, self.state = lang, UI[lang], state
        self.rows: list[dict] = []
        self._index: dict = {}
        self._tokens: list[str] = []

    def _text(self, value, text):
        if text is not None:
            return text
        if value is None:
            return "—"
        if isinstance(value, bool):
            return str(value).lower()
        if isinstance(value, int):
            return f"{value:,}"
        if isinstance(value, float):
            if value.is_integer() and abs(value) < 1e12:
                return f"{int(value):,}"
            return fmt(value)
        return str(value)

    def n(self, value, path: str, file: str = "record.json", text: str | None = None, how: str | None = None) -> str:
        shown = self._text(value, text)
        key = (file, path, shown)
        if key not in self._index:
            self._index[key] = len(self.rows)
            self.rows.append({"id": f"src-{len(self.rows) + 1}", "value": shown, "raw": _plain(value), "file": file, "path": path,
                              "how": how, "used": 0})
        row = self.rows[self._index[key]]
        row["used"] += 1
        pop = (f'<span class="pop"><b>{_e(self.ui["pop_title"])}</b>{_e(file)} · <code>{_e(path)}</code> '
               f'<a href="#{row["id"]}" data-go="src" data-anchor="{row["id"]}">{_e(self.ui["pop_more"])}</a></span>')
        return f'<span class="num" tabindex="0">{_e(shown)}{pop}</span>'

    def mark(self, text_html: str, shown: str, value, path: str, file: str = "record.json", how: str | None = None) -> str:
        """Turn the first appearance of `shown` inside already-escaped HTML into a registered number (done once the text is
        complete, by `expand`). Text that does not contain it is left as it is and nothing is registered."""
        needle = _e(shown)
        if not needle or needle not in text_html:
            return text_html
        self._tokens.append(self.n(value, path, file, text=shown, how=how))
        return text_html.replace(needle, f"\x00{len(self._tokens) - 1}\x00", 1)

    def expand(self, text_html: str) -> str:
        return re.sub(r"\x00(\d+)\x00", lambda m: self._tokens[int(m.group(1))], text_html)

    def check(self, row: dict) -> str:
        """match / mismatch / count / other: did this number match record.json when the page was written."""
        if row["how"]:
            return "count"
        if row["file"] != "record.json" or self.state is None:
            return "other"
        got = resolve(self.state, row["path"])
        if got is _MISSING:
            return "mismatch"
        return "match" if _same(_plain(got), row["raw"]) else "mismatch"


# ---------- a small markdown converter: the subset report.render writes ----------

def _svg_inline(svg: str) -> str:
    """An SVG file as inline HTML: no XML header and no namespace URL (HTML does not need it, and the page carries no URL)."""
    svg = re.sub(r"<\?xml[^>]*\?>", "", svg)
    svg = re.sub(r"\s+xmlns(:\w+)?=\"[^\"]*\"", "", svg)
    return svg.strip()


def _inline(text: str) -> str:
    out = []
    for part in re.split(r"(`[^`]+`)", text):
        if len(part) > 1 and part.startswith("`") and part.endswith("`"):
            out.append(f"<code>{_e(part[1:-1])}</code>")
        else:
            out.append(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", _e(part)))
    return "".join(out)


def _figure(alt: str, rel: str, out_dir: Path | None) -> str:
    """A chart the report links, embedded as inline SVG from out_dir/charts. A name that is not a chart file is never read."""
    if out_dir is not None and re.fullmatch(r"charts/[\w.\-]+\.svg", rel) and (Path(out_dir) / rel).is_file():
        svg = _svg_inline((Path(out_dir) / rel).read_text(encoding="utf-8"))
        return f'<figure class="chart">{svg}<figcaption>{_e(alt)}</figcaption></figure>'
    return f'<p class="note">{_e(alt)}</p>'


_NUMERIC = re.compile(r"[−+\-]?[\d,]+(\.\d+)?(%|pp)?|—")


def _table(rows: list) -> str:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows if not re.fullmatch(r"\|?[\s|:\-]+\|?", r.strip())]
    if not cells:
        return ""
    head, body = cells[0], cells[1:]
    th = "".join(("<th class=\"r\">" if i else "<th>") + _inline(c) + "</th>" for i, c in enumerate(head))
    trs = "".join("<tr>" + "".join(("<td class=\"r\">" if _NUMERIC.fullmatch(c) else "<td>") + _inline(c) + "</td>" for c in r) + "</tr>"
                  for r in body)
    return f'<div class="tw"><table><tr>{th}</tr>{trs}</table></div>'


def _list(items: list) -> str:
    """items: (depth, text); two spaces of indent in the markdown is one level."""
    out, depth = [], -1
    for d, text in items:
        d = min(d, depth + 1)
        if d > depth:
            out.append("<ul>")
            depth += 1
        else:
            out.append("</li>")
            while depth > d:
                out.append("</ul></li>")
                depth -= 1
        out.append(f"<li>{_inline(text)}")
    out.append("</li>" + "</ul></li>" * depth + "</ul>")
    return "".join(out)


def md_to_html(md: str, out_dir: Path | None = None) -> str:
    """Headings, tables, lists, bold, inline code and images; nothing else is in a report. Anything else is shown as text."""
    lines = md.split("\n")
    out, i = [], 0
    starts_block = lambda ln: bool(re.match(r"(#{1,4} |\||>|\s*- |!\[)", ln))  # noqa: E731
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
        elif (m := re.match(r"(#{1,4}) (.*)", ln)):
            out.append(f"<h{len(m.group(1)) + 2}>{_inline(m.group(2))}</h{len(m.group(1)) + 2}>")
            i += 1
        elif ln.startswith("|"):
            j = i
            while j < len(lines) and lines[j].startswith("|"):
                j += 1
            out.append(_table(lines[i:j]))
            i = j
        elif re.match(r"\s*- ", ln):
            items = []
            while i < len(lines) and re.match(r"\s*- ", lines[i]):
                m = re.match(r"(\s*)- (.*)", lines[i])
                items.append((len(m.group(1)) // 2, m.group(2)))
                i += 1
            out.append(_list(items))
        elif ln.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].startswith(">"):
                buf.append(_inline(lines[i][1:].strip()))
                i += 1
            out.append("<blockquote><p>" + "<br>".join(buf) + "</p></blockquote>")
        elif (m := re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", ln.strip())):
            out.append(_figure(m.group(1), m.group(2), out_dir))
            i += 1
        else:
            buf = []
            while i < len(lines) and lines[i].strip() and not (buf and starts_block(lines[i])):
                buf.append(_inline(lines[i]))
                i += 1
            out.append("<p>" + "<br>".join(buf) + "</p>")
    return "\n".join(out)


# ---------- the range chart, in pure SVG ----------

def range_svg(rng: dict, ui: dict, value_text, below_clipped: bool = False) -> str:
    """Each past period's change as a bar, the usual band, the two unusual lines, and this period's bar on the right.
    The numbers drawn are the ones in charts.range; nothing is recomputed.
    When unusual_below was clipped below −100%, do not draw that line."""
    hist = [h for h in reversed(rng.get("history") or []) if h.get("change") is not None]
    cur = rng.get("current_change")
    usual = rng.get("usual_range")
    below = None if below_clipped else rng.get("unusual_below")
    above = rng.get("unusual_above")
    if not hist or cur is None:
        return ""
    W, H, left, right, top, bottom = 720, 250, 56, 150, 24, 40
    vals = [h["change"] for h in hist] + [cur, 0.0] + [x for x in (below, above) if x is not None] + list(usual or [])
    lo, hi = min(vals), max(vals)
    pad = ((hi - lo) or 1.0) * 0.06
    lo, hi = lo - pad, hi + pad
    y = lambda v: top + (H - top - bottom) * (1 - (v - lo) / (hi - lo))  # noqa: E731
    n = len(hist) + 1
    bw = (W - left - right) / n
    out = [f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="sans-serif" font-size="12" role="img" '
           f'aria-label="{_e(ui["range_title"])}">']
    if usual:
        a, b = sorted((y(usual[0]), y(usual[1])))
        out.append(f'<rect x="{left}" y="{a:.1f}" width="{W - left - right}" height="{max(b - a, 1):.1f}" fill="#dafbe1"/>')
        out.append(f'<text x="{W - right + 6}" y="{(a + b) / 2 + 4:.1f}" fill="#1a7f37">{_e(ui["range_usual"])} '
                   f'{_e(value_text(usual[0]))}~{_e(value_text(usual[1]))}</text>')
    for thr in (below, above):
        if thr is not None:
            out.append(f'<line x1="{left}" y1="{y(thr):.1f}" x2="{W - right}" y2="{y(thr):.1f}" stroke="#cf222e" stroke-dasharray="5,4" stroke-width="1.5"/>')
            out.append(f'<text x="{W - right + 6}" y="{y(thr) + 4:.1f}" fill="#cf222e">{_e(ui["range_line"])} {_e(value_text(thr))}</text>')
    for i, h in enumerate(hist):
        a, b = sorted((y(0), y(h["change"])))
        x = left + i * bw + bw * 0.18
        w0 = h["window"]
        out.append(f'<rect x="{x:.1f}" y="{a:.1f}" width="{bw * 0.64:.1f}" height="{max(b - a, 1):.1f}" fill="#8c959f">'
                   f'<title>{_e(w0[0])}~{_e(w0[1])}: {_e(value_text(h["change"]))}</title></rect>')
    outside = (below is not None and cur < below) or (above is not None and cur > above)
    a, b = sorted((y(0), y(cur)))
    x = left + len(hist) * bw + bw * 0.18
    out.append(f'<rect x="{x:.1f}" y="{a:.1f}" width="{bw * 0.64:.1f}" height="{max(b - a, 1):.1f}" fill="{"#cf222e" if outside else "#1f4e79"}"/>')
    out.append(f'<text x="{x + bw * 0.32:.1f}" y="{(a - 5) if cur >= 0 else (b + 13):.1f}" text-anchor="middle" font-weight="bold">{_e(value_text(cur))}</text>')
    out.append(f'<text x="{x + bw * 0.32:.1f}" y="{H - 8}" text-anchor="middle" font-weight="bold">{_e(ui["range_now"])}</text>')
    out.append(f'<line x1="{left}" y1="{y(0):.1f}" x2="{W - right}" y2="{y(0):.1f}" stroke="#555"/>')
    out.append(f'<text x="{left - 6}" y="{y(0) + 4:.1f}" text-anchor="end" fill="#555">0</text>')
    first, last = hist[0]["window"], hist[-1]["window"]
    out.append(f'<text x="{left + bw * 0.5:.1f}" y="{H - 22}" text-anchor="middle" fill="#57606a">{_e(first[1][5:])}</text>')
    out.append(f'<text x="{left + (len(hist) - 0.5) * bw:.1f}" y="{H - 22}" text-anchor="middle" fill="#57606a">{_e(last[1][5:])}</text>')
    out.append("</svg>")
    return "\n".join(out)


# ---------- counts, labels and small facts read from the record ----------

def check_counts(s: dict) -> dict:
    """How many checks pass in each group. Counted from the record, not computed.

    Delivery checks stay in three tiers: wrong (blocks), data (marks suspect), evidence (reference).
    """
    qc = (s.get("quality") or {}).get("checks") or []
    wrong = [c for c in s.get("checks") or [] if c.get("tier") == "wrong"]
    data = [c for c in s.get("checks") or [] if c.get("tier") == "data"]
    evid = [c for c in s.get("checks") or [] if c.get("tier") == "evidence"]
    return {"q_ok": sum(1 for c in qc if c.get("status") == "ok"), "q_n": len(qc),
            "w_ok": sum(1 for c in wrong if c.get("pass")), "w_n": len(wrong),
            "d_ok": sum(1 for c in data if c.get("pass")), "d_n": len(data),
            "e_ok": sum(1 for c in evid if c.get("pass")), "e_n": len(evid),
            # legacy aliases used by older callers
            "s_ok": sum(1 for c in wrong + data if c.get("pass")), "s_n": len(wrong) + len(data)}


def _leaf_slots(s: dict) -> list:
    return [x for x in s.get("slots") or [] if x.get("leaf", True)]


def _slot_counts(s: dict) -> dict:
    out = {"explained": 0, "hypothesis": 0, "gap": 0, "data_suspect": 0}
    for x in _leaf_slots(s):
        out[x.get("status")] = out.get(x.get("status"), 0) + 1
    return out


def _states(ws, s) -> dict:
    """The few yes/no facts the page depends on, worked out once the way report.render works them out."""
    hard_block = bool(s.get("blocked"))
    base_empty = any(c["check"] == "base_has_data" and not c["pass"] for c in s.get("checks", []))
    q = s.get("quality") or {}
    return {"hard_block": hard_block, "base_empty": base_empty, "blocked": hard_block or base_empty,
            "data_suspect": bool(s.get("data_suspect")), "quality_suspect": bool(q.get("suspect"))}


def _verdict_key(s: dict) -> str:
    v = ((s.get("verdict_unusual") or {}).get("then") or {}).get("verdict")
    return {"unusual_low": "v_unusual_low", "unusual_high": "v_unusual_high"}.get(v, "v_within" if v else "v_none")


def _tier_text(ui, entry) -> str:
    return ui["tier_" + netpage.tier_of(entry)]


def _owner_names(ws, s, lang) -> str:
    acts = {a["id"]: a for a in ws.world.get("actions", [])}
    return ", ".join(dict.fromkeys(label(acts[a]["owner"], lang) for a in s.get("actions") or [] if a in acts))


def _command(s: dict) -> str:
    c = s.get("config") or {}
    bits = ["aib", "run", "--workspace", "<workspace>"]
    if c.get("metric"):
        bits += ["--metric", str(c["metric"])]
    if c.get("current"):
        bits += ["--current", *map(str, c["current"])]
    base = c.get("base", "yoy")
    bits += ["--base", *(map(str, base) if isinstance(base, (list, tuple)) else [str(base)])]
    if c.get("compare"):
        bits += ["--compare", str(c["compare"])]
    if c.get("previous"):
        bits += ["--previous"]
    if c.get("previous_window"):
        bits += ["--previous-window", *map(str, c["previous_window"])]
    if c.get("dimensions"):
        bits += ["--dimensions", ",".join(c["dimensions"])]
    for k, v in (c.get("filters") or {}).items():
        bits += ["--filter", f"{k}={v}"]
    if c.get("question"):
        bits += ["--question", label(c["question"], "zh") if isinstance(c["question"], dict) else str(c["question"])]
    return " ".join(shlex.quote(b) for b in bits)


# ---------- the seven stages ----------

def _stages(ws, s, lang, nums: Nums, writes: int) -> list:
    """One dict per cell: id, klass (done / part / bad / empty / ref), pill, body (HTML), gaps (list of HTML)."""
    ui, t, p = UI[lang], T[lang], PUNCT[lang]
    st = _states(ws, s)
    cfg, q = s.get("config") or {}, s.get("quality") or {}
    cc = check_counts(s)
    leaf = _slot_counts(s)
    n_leaf = len(_leaf_slots(s))
    cells = []

    def cell(sid, klass, body, gaps=()):
        cells.append({"id": sid, "klass": klass, "body": body, "gaps": list(gaps),
                      "title": ui["stage_" + sid], "sub": ui["stage_sub_" + sid],
                      "pill": ui["st_" + {"done": "done", "part": "part", "bad": "bad", "empty": "empty", "ref": "ref"}[klass]]})

    # intake: the workspace, built once; this question only reads it
    a = nums.n(len(ws.project.get("sources") or {}), "sources", "project.yaml", how=ui["how_keys_sources"])
    b = nums.n(len(ws.metrics), "metrics", "model.yaml", how=ui["how_keys_metrics"])
    c = nums.n(len(ws.dimensions), "dimensions", "model.yaml", how=ui["how_keys_dimensions"])
    cell("intake", "ref", _fill(ui["i_body"], a=a, b=b, c=c))

    # P0: the question as framed, and whether anyone confirmed the framing
    mlab = label(ws.metrics[s["metric"]].get("label", s["metric"]), lang) if s.get("metric") in ws.metrics else str(s.get("metric"))
    rule_raw = next((n["window"] for n in s.get("notes") or [] if isinstance(n, dict) and "window" in n), None)
    rule = ui.get(f"win_{rule_raw}", rule_raw) if rule_raw else ui["p0_rule_given"]
    body = ui["p0_body"].format(m=_e(mlab), cur=_e(f"{s['current'][0]}~{s['current'][1]}"), base=_e(f"{s['base'][0]}~{s['base'][1]}"),
                                rule=_e(rule))
    gaps = []
    adjusted = [n for n in s.get("notes") or [] if isinstance(n, dict) and ("holiday" in n or "per_day" in n)]
    if cfg.get("confirmed"):
        klass = "done"
    else:
        klass = "part"
        gaps.append(_e(ui["p0_gap_ask" if cfg.get("question") else "p0_gap_none"]))
    if adjusted:
        what = p["semi"].join(str(v) for n in adjusted for v in n.values() if not isinstance(v, (int, float)))
        gaps.append(_e(ui["p0_gap_adjust"].format(what=what)))
        klass = "part"
    if s.get("problems"):
        klass = "bad"
        gaps.extend(_e(x) for x in s["problems"][:3])
    cell("p0", klass, body, gaps)

    # P1: data health
    qn = nums.n(cc["q_ok"], "quality.checks[status==ok]", text=str(cc["q_ok"]), how=ui["how_qc_ok"])
    qt = nums.n(cc["q_n"], "quality.checks", text=str(cc["q_n"]), how=ui["how_qc_n"])
    if q.get("status") == "not_checked":
        cell("p1", "empty", _e(ui["stage_empty_p1"]))
    else:
        gaps = []
        klass = "done"
        failed = [c for c in q.get("checks") or [] if c.get("status") == "fail"]
        if q.get("suspect"):
            klass = "bad"
            gaps.append(_inline(t["suspect"].format(items=report._quality_items(s, lang))))
        elif failed:
            klass = "part"
            gaps.append(_inline(report._quality_items(s, lang, [c["check"] for c in failed])))
        notes = report._data_notes(s, lang)
        if notes:
            klass = klass if klass == "bad" else "part"
            gaps.append(_inline(notes))
        cell("p1", klass, _fill(ui["p1_body"], a=qn, b=qt), gaps)

    # P2: the maths
    qq = s.get("qualify") or {}
    unit = ws.metrics.get(s.get("metric"), {}).get("unit")
    ratio = ws.metrics.get(s.get("metric"), {}).get("kind") == "ratio"
    chg = qq.get("current_change")
    chg_txt = fmt(chg, unit, True) if ratio else pct(chg)
    z = qq.get("robust_z")
    z_txt = "—" if z is None else report._m(f"{z:.2f}")
    gaps = []
    if st["base_empty"]:
        cell("p2", "empty", _e(ui["base_none"]))
    else:
        klass = "done"
        if s.get("errors"):
            klass = "part"
            gaps.append(_e(ui["p2_gap_err"].format(what=p["semi"].join(f"{e.get('dimension')}: {report._error_text(t, e['error'], lang)}" for e in s["errors"][:2]))))
        if not s.get("cuts") and not s.get("horizontal"):
            klass = "part"
            gaps.append(_e(ui["p2_gap_nobreak"].format(why=t["no_breakdown_dims"].lstrip("：: ") if not ws.metric_dimensions(s["metric"]) else ui["t_none"])))
        for line in report.skipped_source_lines(s, lang):
            klass = klass if klass == "bad" else "part"
            gaps.append(_e(line))
        rb = (s.get("narrative") or {}).get("rebound")
        if rb:
            gaps.append(_inline(t["rebound_line"].format(change="\x01", base=f"{rb['base_window'][0]}~{rb['base_window'][1]}")).replace(
                "\x01", nums.n(rb["base_change"], "narrative.rebound.base_change", text=pct(rb["base_change"]))))
        body = ui["p2_body"].format(
            chg=nums.n(chg, "qualify.current_change", text=chg_txt), verdict=_e(ui[_verdict_key(s)]),
            z=nums.n(z, "qualify.robust_z", text=z_txt),
            h=nums.n(len(s.get("horizontal") or []), "horizontal", text=str(len(s.get("horizontal") or [])), how=ui["how_horiz"]),
            c=nums.n(len(s.get("cuts") or []), "cuts", text=str(len(s.get("cuts") or [])), how=ui["how_cuts"]))
        cell("p2", klass, body, gaps)

    # P3: real causes
    if st["blocked"]:
        cell("p3", "empty", _e(t["blocked_why"] if st["hard_block"] else report._empty_windows_lead(s, lang, see=True)))
    elif not n_leaf:
        cell("p3", "empty", _e(ui["stage_empty_p3"]))
    else:
        gaps = []
        if leaf["hypothesis"]:
            gaps.append(_e(ui["p3_gap_h"].format(h=leaf["hypothesis"])))
        if leaf["gap"]:
            gaps.append(_e(ui["p3_gap_g"].format(g=leaf["gap"])))
        if leaf["data_suspect"]:
            gaps.append(_e(ui["p3_gap_d"]))
        cnt = lambda k, v: nums.n(v, f"slots[status=={k}]", text=str(v), how=f"slots whose status is {k}")  # noqa: E731
        body = ui["p3_body"].format(n=nums.n(n_leaf, "slots", text=str(n_leaf), how="number of leaf slots"),
                                    e=cnt("explained", leaf["explained"]), h=cnt("hypothesis", leaf["hypothesis"]),
                                    g=cnt("gap", leaf["gap"]), d=cnt("data_suspect", leaf["data_suspect"]))
        cell("p3", "bad" if leaf["data_suspect"] else ("part" if gaps else "done"), body, gaps)

    # P4: who does what
    if st["blocked"]:
        cell("p4", "empty", _e(t["blocked_who"] if st["hard_block"] else report._empty_windows_lead(s, lang, see=True)))
    elif not s.get("actions"):
        cell("p4", "empty", _e(ui["stage_empty_p4"]))
    else:
        bare = sum(1 for x in _leaf_slots(s) if x.get("status") in ("explained", "hypothesis") and not x.get("actions"))
        cell("p4", "part" if bare else "done",
             ui["p4_body"].format(n=nums.n(len(s["actions"]), "actions", text=str(len(s["actions"])), how="number of actions"),
                                  o=_e(_owner_names(ws, s, lang) or ui["t_none"])),
             [_e(ui["p4_gap"].format(n=bare))] if bare else [])

    # P5: delivery and what is stored; this question writes nothing
    gaps = []
    failed_gate = [c for c in s.get("checks") or [] if not c["pass"] and c.get("tier") in ("wrong",)]
    failed_other = [c for c in s.get("checks") or [] if not c["pass"] and c.get("tier") != "wrong"]
    if failed_gate:
        gaps.append(_e(ui["p5_gap_blocked"].format(items=p["semi"].join(report._check_label(t, c["check"], True) for c in failed_gate))))
    if failed_other:
        gaps.append(_e(ui["p5_gap_flag"].format(items=p["semi"].join(report._check_label(t, c["check"], True) for c in failed_other))))
    pending = len({c["id"] for c in s.get("to_confirm") or []}) + len(s.get("gaps") or [])
    if pending and not st["blocked"]:
        gaps.append(_e(ui["p5_gap_confirm"].format(n=pending)))
    klass = "bad" if failed_gate else ("part" if gaps else "done")
    body = ui["p5_body"].format(
        q=nums.n(cc["q_ok"], "quality.checks[status==ok]", text=f"{cc['q_ok']}/{cc['q_n']}", how=ui["how_qc_ok"]),
        w=nums.n(cc["w_ok"], "checks[tier==wrong & pass]", text=f"{cc['w_ok']}/{cc['w_n']}", how=ui["how_wrong_ok"]),
        d=nums.n(cc["d_ok"], "checks[tier==data & pass]", text=f"{cc['d_ok']}/{cc['d_n']}", how=ui["how_data_ok"]),
        e=nums.n(cc["e_ok"], "checks[tier==evidence & pass]", text=f"{cc['e_ok']}/{cc['e_n']}", how=ui["how_evid_ok"]),
        wr=nums.n(writes, "writes", text=str(writes), how=ui["how_writes"]))
    cell("p5", klass, body, gaps)
    return cells


def _fill(template: str, **parts) -> str:
    """A UI sentence whose placeholders take ready-made HTML; the rest of the sentence is escaped."""
    out, last = [], 0
    for m in re.finditer(r"\{(\w+)\}", template):
        out.append(_e(template[last:m.start()]))
        out.append(str(parts[m.group(1)]) if m.group(1) in parts else _e(m.group(0)))
        last = m.end()
    out.append(_e(template[last:]))
    return "".join(out)


# ---------- the summary tab ----------

def _say(nums: Nums, template: str, marks=(), **kw) -> str:
    """A report sentence as HTML, worded exactly as report.render words it, with the listed numbers registered."""
    out = _inline(template.format(**kw))
    for shown, value, path, *file in marks:
        out = nums.mark(out, shown, value, path, *file)
    return out


def _delta_source(s: dict):
    """The record field that holds the whole change (current minus base), when one does; else None."""
    q = s["qualify"]
    tb, tc = q.get("total_base"), q.get("total_cur")
    if tb is None or tc is None:
        return None
    want = tc - tb
    cands = [("horizontal[0].y_delta", (s.get("horizontal") or [{}])[0].get("y_delta"))]
    if s.get("cuts") and s["cuts"][0]["result"].get("operator") == "additive":
        cands.append(("cuts[0].result.total_delta", s["cuts"][0]["result"].get("total_delta")))
    for path, v in cands:
        if isinstance(v, (int, float)) and math.isclose(v, want, rel_tol=1e-6, abs_tol=1e-6):
            return path, v
    return None


def _units(ws, s):
    m = ws.metrics.get(s.get("metric"), {})
    return m.get("unit"), m.get("kind") == "ratio"


def _headline_html(ws, s, lang, nums: Nums) -> str:
    t, p = T[lang], PUNCT[lang]
    m = s["metric"]
    unit, ratio = _units(ws, s)
    mlab = label(ws.metrics[m].get("label", m), lang)
    period = f"{s['current'][0]}~{s['current'][1]} {t['vs']} {s['base'][0]}~{s['base'][1]}"
    q = s["qualify"]
    base, cur = q.get("total_base"), q.get("total_cur")
    out = _inline(report._headline(t, p, mlab, period, unit, ratio, base, cur))
    marks = [(fmt(base, unit), base, "qualify.total_base"), (fmt(cur, unit), cur, "qualify.total_cur")]
    if base is None or cur is None:
        for shown, value, path in marks:
            out = nums.mark(out, shown, value, path)
        return out
    d = cur - base
    src = _delta_source(s)
    if ratio:
        if isinstance(q.get("current_change"), (int, float)) and math.isclose(q["current_change"], d, rel_tol=1e-6, abs_tol=1e-9):
            marks.append((fmt(d, unit, True), q["current_change"], "qualify.current_change"))
    else:
        if src:
            marks.append((fmt(abs(d), "count" if abs(d) >= 0.5 else unit), src[1], src[0]))
        if base and isinstance(q.get("current_change"), (int, float)) and math.isclose(q["current_change"], cur / base - 1, rel_tol=1e-6, abs_tol=1e-9):
            marks.append((pct(cur / base - 1), q["current_change"], "qualify.current_change"))
    for shown, value, path in marks:
        out = nums.mark(out, shown, value, path)
    return out


def _banners(ws, s, lang, nums: Nums, st: dict) -> list:
    ui, t, p = UI[lang], T[lang], PUNCT[lang]
    out = []
    if st["hard_block"]:
        items = "".join("<li>" + _inline(x[2:] if x.startswith("- ") else x) + "</li>" for x in report._blocked_items(s, lang))
        out.append(("bad", f'<b>{_e(ui["blocked_banner"])}</b><ul>{items}</ul>'))
    elif st["base_empty"]:
        wins = {w.get("window") for w in (s.get("empty_windows") or [])}
        if "current" in wins and "base" in wins:
            banner = ui["both_empty_banner"]
        elif "current" in wins and "base" not in wins:
            banner = ui["current_empty_banner"]
        else:
            banner = ui["base_empty_banner"]
        out.append(("warn", _e(banner)))
        if st["quality_suspect"]:
            # Same data-quality sentence the markdown report keeps when the base is empty.
            qi = report._quality_items(s, lang).replace(" → ", " / ")
            out.append(("bad", _e(ui["data_banner"].format(items=qi))))
    auto = next((n for n in s.get("notes", []) if isinstance(n, dict) and str(n.get("per_day", "")).startswith("automatic")), None)
    if auto and not st["blocked"]:
        n_cur, n_base = (s.get("window_days") or [0, 0])[:2]
        out.append(("warn", _e(ui["per_day_banner"].format(cur=n_cur, base=n_base))))
    if not st["blocked"] and (st["data_suspect"] or st["quality_suspect"]):
        failed = [c for c in s["checks"] if not c["pass"] and c.get("tier") == "data"]
        items = p["semi"].join(report._check_label(t, c["check"], failed=True) for c in failed)
        if st["quality_suspect"]:
            items = p["semi"].join(x for x in [report._quality_items(s, lang), items] if x)
        out.append(("bad", _e(ui["data_banner"].format(items=items or t["check_data_quality"]))))
    q = s.get("quality") or {}
    warn = [n for n in q.get("warned", []) if next((c for c in q.get("checks", []) if c["check"] == n), {}).get("status") == "fail"]
    if warn:
        out.append(("warn", _e(ui["data_banner"].format(items=report._quality_items(s, lang, warn)))))
    notes = report._data_notes(s, lang)
    cut_notes = report._cut_errors_notes(s, lang)
    note_items = p["semi"].join(x for x in (notes, cut_notes) if x)
    if note_items:
        out.append(("warn", _e(ui["note_banner"].format(items=note_items))))
    return out


def _card(k: str, v: str, klass: str = "", sub: str = "", big: bool = False) -> str:
    return (f'<div class="kv {klass}"><div class="k">{_e(k)}</div><div class="v{" big" if big else ""}">{v}</div>'
            + (f'<div class="sub">{sub}</div>' if sub else "") + "</div>")


def _cause_lines(ws, s, lang, nums: Nums, top: dict) -> list:
    """What the record says about why, with the trust tier of each line. Same choice as report.render makes."""
    ui, t, p = UI[lang], T[lang], PUNCT[lang]
    if s.get("data_suspect") or (s.get("quality") or {}).get("suspect"):
        return [_e(t["data_suspect_slot"])]
    solid = [c for c in top["citations"] if c.get("explains", "change") == "change"
             and (c["checks"]["status"] == "supported" if c.get("external") else c.get("status") == "confirmed")]
    solid.sort(key=lambda c: c["kind"] != "event")

    def tier(c, entry):
        return ui["tier_data"] if c.get("external") and c["checks"]["status"] == "supported" else _tier_text(ui, entry)

    if solid:
        e = report.find_entry(ws, solid[0]["id"])
        return [f'<b>{_e(ui["cause_label"])}</b>{_e(p["colon"])}{_e(entry_text(e, lang))} <span class="pill ok">{_e(tier(solid[0], e))}</span>']
    out = []
    if top.get("pending_confirmation"):
        for cid in top["pending_confirmation"][:2]:
            e = report.find_entry(ws, cid)
            src = e.get("source") or {}
            where = (t["from_document"] if src.get("kind") == "document" else t["from_system_record"]).format(ref=src.get("ref", ""))
            out.append(f'<b>{_e(ui["cause_possible"])}</b>{_e(p["colon"])}{_e(entry_text(e, lang))}{_e(p["open"])}{_e(where)}{_e(p["close"])} '
                       f'<span class="pill warn">{_e(_tier_text(ui, e))}</span>')
        out.append(_e(t["pending_line"]))
    elif top["status"] == "gap":
        seg = report.slot_label(ws, World(ws), top, lang)
        out.append(_e(t["gap_mix" if top.get("dominant_term") == "structure" else "gap"].format(seg=seg)))
    return out


def _three_lines(ws, s, lang, nums: Nums) -> dict:
    ui, t, p = UI[lang], T[lang], PUNCT[lang]
    world = World(ws)
    unit, ratio = _units(ws, s)
    q = s["qualify"]
    n = s.get("narrative") or {}
    where, clues = [], []
    top = report.leaf_slot(s)
    if n.get("general_change") or not n.get("main"):
        top = None
    # Cite the P2 accounting sentence; do not re-select or re-judge key members here.
    sent = n.get("decomposition_sentence") or {}
    sent_text = sent.get(lang) or sent.get("en") or sent.get("zh")
    if sent_text:
        where.append(_e(sent_text))
        if n.get("residual_concentrated_note"):
            where.append(_e(t["residual_concentrated_note"]))
    if n.get("general_change") and not report.conclusion_names_a_cause(ws, s):
        where.append(_e(t["general_change"]))
        dist = n.get("distribution") or []
        dim = (n.get("explanation") or {}).get("dimension") or ((s.get("cuts") or [{}])[0].get("dimension"))
        if dist and dim:
            items = p["comma"].join(
                f"{report.seg_label(ws, world, dim, d['key'], lang)} {fmt(d['value'], unit, True)}"
                for d in dist if d.get("key") is not None)
            if items:
                where.append(_e(t["general_change_dist"].format(items=items)))
        res = n.get("residual") or {}
        if res:
            where.append(_say(nums, t["general_change_residual"],
                              [(fmt(res.get("value"), unit, True), res.get("value"), "narrative.residual.value"),
                               (pct(res.get("contribution"), False), res.get("contribution"), "narrative.residual.contribution")],
                              n=res.get("n_groups") or 0, v=fmt(res.get("value"), unit, True),
                              p=pct(res.get("contribution"), False)))
    elif top and not top.get("merged_from") and n.get("main"):
        cut = s["cuts"][top["cut"]]
        r = cut["result"]
        k = next(i for i, x in enumerate(r["segments"]) if x["key"] == top["value"])
        vf = report._cut_value(cut)
        val = r["segments"][k][vf]
        segname = report.slot_label(ws, world, top, lang)
        vpath = f"cuts[{top['cut']}].result.segments[{k}].{vf}"
        rest = n.get("rest")
        if r["operator"] == "additive" and rest:
            where.append(_say(nums, t["main_amount"], [(fmt(val, unit, True), val, vpath), (pct(rest["top_change"]), rest["top_change"], "narrative.rest.top_change")],
                              seg=segname, v=fmt(val, unit, True), g=pct(rest["top_change"])))
        elif r["operator"] in ("additive", "divisive"):
            where.append(_say(nums, t["main_rate"], [(fmt(val, unit, True), val, vpath)], seg=segname, v=fmt(val, unit, True)))
        else:
            sh = r.get("top1_abs_share")
            shown = report._delta_text(val, unit) if ratio and r["operator"] != "second_order_sides" else pp(val)
            where.append(_say(nums, t["main_abs"], [(shown, val, vpath), (pct(sh, False), sh, f"cuts[{top['cut']}].result.top1_abs_share")],
                              seg=segname, v=shown, p=pct(sh, False)))
        if n.get("offsets"):
            items = p["comma"].join(f"{report.seg_label(ws, world, o['dimension'], o['key'], lang)} {fmt(o['value'], unit, True)}" for o in n["offsets"])
            where.append(_say(nums, t["offsets"], [(fmt(o["value"], unit, True), o["value"], f"narrative.offsets[{i}].value") for i, o in enumerate(n["offsets"])],
                              items=items))
        if rest and rest.get("rest_usual_change") is not None:
            f_ = (lambda x: fmt(x, unit, True)) if rest["kind"] == "rate_difference" else pct
            judge = t[{"as_usual": "rest_same", "better": "rest_better", "worse": "rest_worse"}.get(rest["rest_verdict"], "rest_same")]
            clues.append(_say(nums, t["rest_line"], [(f_(rest["rest_change"]), rest["rest_change"], "narrative.rest.rest_change"),
                                                     (f_(rest["rest_usual_change"]), rest["rest_usual_change"], "narrative.rest.rest_usual_change")],
                              r=f_(rest["rest_change"]), u=f_(rest["rest_usual_change"]), judge=judge))
        on = n.get("onset")
        if on and on.get("found"):
            clues.append(_say(nums, t["onset_line"], d=on["start"]))
        for line in _cause_lines(ws, s, lang, nums, top):
            clues.append(line)
        ro = report._ruled_out(ws, s, n, lang, unit)
        if ro:
            clues.append(_inline(t["ruled_out"].format(items=p["semi"].join(ro))))
    elif s.get("cuts"):
        line = report.visible_stop_line(ws, s, s["cuts"][0], lang)
        if line:
            where.append(_inline(line))
    else:
        where.append(_e(t["no_breakdown_why"]))
    mark_unconfirmed = report.no_business_hypothesis(ws)
    for line in report.skipped_source_lines(s, lang):
        where.append(_e(line))
    for line in report.structural_group_lines(ws, s, lang, unit):
        where.append(_e(line))
    for combo in report.shown_combinations(ws, s):
        line = report.combination_landing_line(ws, world, combo, lang, mark_unconfirmed)
        if line:
            where.append(_inline(line))

    nature = []
    z = q.get("robust_z")
    if z is None:
        nature.append(_e(t["flat_history"].format(n=q["history_n"]) if q.get("z_missing_reason") == "flat_history"
                         else t["short_history"].format(n=q.get("history_n", 0))))
    else:
        v = (s.get("verdict_unusual") or {}).get("then", {}).get("verdict")
        key = {"unusual_low": "unusual_low", "unusual_high": "unusual_high"}.get(v, "within")
        pname = "unusual_z_low" if key == "unusual_low" else "unusual_z"
        thr = ws.params.get(pname, {}).get("value")
        zt, tt = report._m(f"{z:.2f}"), report._m(str(thr))
        marks = [(zt, z, "qualify.robust_z"), (str(q["history_n"]), q["history_n"], "qualify.history_n")]
        if thr is not None and key != "within":
            marks.append((tt, thr, f"params.{pname}.value", "rules.yaml"))
        nature.append(_say(nums, t[key], marks, n=q["history_n"], z=zt, t=tt))
    if q.get("own_part_usual") is not None:
        d = q["total_cur"] - q["total_base"]
        nature.append(_say(nums, t["market_usual"], [
            (pct(q["market_growth"]), q["market_growth"], "qualify.market_growth"), (pp(q["usual_gap"]), q["usual_gap"], "qualify.usual_gap"),
            (fmt(q["expected_part"], unit, True), q["expected_part"], "qualify.expected_part"),
            (fmt(q["own_part_usual"], unit, True), q["own_part_usual"], "qualify.own_part_usual"),
            (fmt(q["own_part"], unit, True), q["own_part"], "qualify.own_part")],
            mg=pct(q["market_growth"]), gap=pp(q["usual_gap"]), ep=fmt(q["expected_part"], unit, True), d=fmt(d, unit, True),
            op=fmt(q["own_part_usual"], unit, True), plain=fmt(q["own_part"], unit, True)))
    elif q.get("market_growth") is not None:
        mv = (s.get("verdict_market") or {}).get("then", {}).get("verdict")
        d = q["total_cur"] - q["total_base"]
        nature.append(_say(nums, t["market_own2" if mv == "own" else "market_market2"], [
            (pct(q["market_growth"]), q["market_growth"], "qualify.market_growth"), (fmt(q["market_part"], unit, True), q["market_part"], "qualify.market_part"),
            (fmt(q["own_part"], unit, True), q["own_part"], "qualify.own_part")],
            mg=pct(q["market_growth"]), mp=fmt(q["market_part"], unit, True), d=fmt(d, unit, True), op=fmt(q["own_part"], unit, True),
            os=pct(q["own_share"], False), ms=pct(q["market_share"], False)))
    # R1 / R2 clues from scripts (even when no leaf slot / P3 empty)
    rb = n.get("rebound") if isinstance(n, dict) else None
    if rb:
        clues.append(_say(nums, t["rebound_line"],
                          [(pct(rb["base_change"]), rb["base_change"], "narrative.rebound.base_change")],
                          change=pct(rb["base_change"]),
                          base=f"{rb['base_window'][0]}~{rb['base_window'][1]}"))
    for note in (s.get("quality") or {}).get("notes") or []:
        if note.get("note") == "top_rows_concentrated":
            clues.append(_inline(report._data_notes({"quality": {"notes": [note]}}, lang)))
    if not clues:
        clues.append(_e(ui["clue_none"]))
    return {"where": where, "nature": nature, "clues": clues}


def _confirm_items(ws, s, lang) -> list:
    t = T[lang]
    world = World(ws)
    out = []
    for g in s.get("gaps", []):
        slot = next(x for x in s["slots"] if x["id"] == g["slot"])
        out.append(t["gap_mix" if g.get("dominant_term") == "structure" else "gap"].format(seg=report.slot_label(ws, world, slot, lang)))
    seen = set()
    for c in s.get("to_confirm", []):
        if c["id"] in seen:
            continue
        seen.add(c["id"])
        what = entry_text(report.find_entry(ws, c["id"]), lang)
        slot = next(x for x in s["slots"] if x["id"] == c["slot"])
        cite = next(x for x in slot["citations"] if x["id"] == c["id"])
        out.append(t["confirm_external"].format(what=what, st=t[cite["checks"]["status"]]) if cite.get("external")
                   else t["confirm_proposed"].format(what=what))
    return out


def _fingerprint_state(s: dict) -> bool:
    from .run import fingerprint
    return fingerprint(s) == s.get("fingerprint")


def _summary(ws, s, lang, nums: Nums, out_dir, writes: int) -> str:
    ui, t, p = UI[lang], T[lang], PUNCT[lang]
    st = _states(ws, s)
    unit, ratio = _units(ws, s)
    q = s["qualify"]
    cc = check_counts(s)
    parts = [f'<div class="layer case">{_e(ui["layer_case"])}</div>']
    banners = _banners(ws, s, lang, nums, st)
    if banners:
        parts.append('<div class="banners">' + "".join(f'<div class="kv {k}"><div class="v">{v}</div></div>' for k, v in banners) + "</div>")
    opening = report.new_route_opening_lines(ws, s, lang)
    if opening:
        body = []
        items = []
        for line in opening:
            if line.startswith("## "):
                body.append(f'<h3>{_e(line[3:])}</h3>')
            elif line.startswith("- "):
                items.append(f'<li>{_e(line[2:])}</li>')
        parts.append('<div class="sec">' + "".join(body) + "<ul>" + "".join(items) + "</ul></div>")
    extra = report.new_route_conclusion_lines(ws, s, lang)
    extra_html = "".join(f"<p>{_e(line)}</p>" for line in extra)
    if not st["base_empty"]:
        head = _headline_html(ws, s, lang, nums)
        if st["hard_block"]:
            head += "<br>" + _inline(t["blocked_head"])
        if extra_html:
            head += extra_html
        parts.append(f'<div class="hero"><div class="hk">{_e(ui["headline"])}</div><div class="hv">{head}</div><div class="hn">{_e(ui["num_hint"])}</div></div>')
    elif extra_html:
        parts.append(f'<div class="sec">{extra_html}</div>')

    # change, levels, unusual
    cards = []
    src = _delta_source(s)
    base, cur = q.get("total_base"), q.get("total_cur")
    chg = q.get("current_change")
    if ratio:
        big = nums.n(chg, "qualify.current_change", text=fmt(chg, unit, True)) if chg is not None else "—"
        sub = ""
    elif base is None or cur is None:
        big, sub = "—", ""
    else:
        d = cur - base
        big = nums.n(src[1], src[0], text=fmt(d, "count" if abs(d) >= 0.5 else unit, True)) if src else "—"
        sub = nums.n(chg, "qualify.current_change", text=pct(chg)) if chg is not None else ""
    cards.append(_card(ui["k_change"], big, "miss", sub, True))
    cards.append(_card(ui["k_levels"], f'{nums.n(base, "qualify.total_base", text=fmt(base, unit))} → {nums.n(cur, "qualify.total_cur", text=fmt(cur, unit))}', "miss"))
    vk = _verdict_key(s)
    z = q.get("robust_z")
    zt = nums.n(z, "qualify.robust_z", text=report._m(f"{z:.2f}")) if z is not None else _e(ui["no_history"])
    cards.append(_card(ui["k_unusual"], f'<span class="pill {"bad" if vk in ("v_unusual_low", "v_unusual_high") else "ok" if vk == "v_within" else "skip"}">{_e(ui[vk])}</span> '
                       + (_fill(ui["z_note"], z=zt) if z is not None else zt),
                       "bad" if vk in ("v_unusual_low", "v_unusual_high") else ("" if vk == "v_within" else "miss")))
    parts.append('<div class="cards">' + "".join(cards) + "</div>")

    # data health + three delivery tiers, counted from the record
    def count_card(name, ok, n_, path, how, klass_fail):
        txt = f"{ok}/{n_}" if n_ else "—"
        v = nums.n(ok, path, text=txt, how=how) if n_ else "—"
        return _card(name, v + (f' <span class="sub">{_e(ui["ok_all"])}</span>' if n_ and ok == n_ else ""),
                     "miss" if not n_ else ("" if ok == n_ else klass_fail), big=True)
    gate_bad = any(not c["pass"] and c.get("tier") == "wrong" for c in s.get("checks", []))
    data_bad = any(not c["pass"] and c.get("tier") == "data" for c in s.get("checks", []))
    qstat = (s.get("quality") or {}).get("status")
    checks = [
        count_card(ui["k_quality"], cc["q_ok"], cc["q_n"], "quality.checks[status==ok]", ui["how_qc_ok"],
                   "bad" if (s.get("quality") or {}).get("suspect") else "warn") if qstat != "not_checked" else _card(ui["k_quality"], "—", "miss", big=True),
        count_card(ui["k_wrong"], cc["w_ok"], cc["w_n"], "checks[tier==wrong & pass]", ui["how_wrong_ok"], "bad" if gate_bad else "warn"),
        count_card(ui["k_data_tier"], cc["d_ok"], cc["d_n"], "checks[tier==data & pass]", ui["how_data_ok"], "warn" if data_bad else ""),
        count_card(ui["k_evidence"], cc["e_ok"], cc["e_n"], "checks[tier==evidence & pass]", ui["how_evid_ok"], "warn"),
    ]
    parts.append('<div class="cards c4">' + "".join(checks) + "</div>")

    # coverage, fingerprint, writes
    cov = s.get("coverage") or {}
    if cov.get("share") is None:
        cv = nums.n(cov.get("share"), "coverage.share", text=pct(0.0, False), how=ui["how_cov_null"])
        sub = _e(ui["cov_none"]) + (" " + _e(ui["cov_suspect"]) if cov.get("data_suspect") else "")
        klass = "warn"
    else:
        cv = nums.n(cov["share"], "coverage.share", text=pct(cov["share"], False))
        sub = _e(ui["cov_note"].format(e=cov["explained"], n=cov["slots"]))
        klass = "" if cov["share"] >= 1 else "warn"
    same = _fingerprint_state(s)
    fp = _card(ui["k_fp"], f'<code>{_e(s.get("fingerprint", ""))}</code>', "miss", _e(ui["fp_same" if same else "fp_diff"]))
    wr = _card(ui["k_writes"], nums.n(writes, "writes", text=ui["writes_zero"] if not writes else str(writes), how=ui["how_writes"]),
               "struct", _e(ui["writes_note"]), True)
    parts.append('<div class="cards">' + _card(ui["k_coverage"], cv, klass, sub, True) + fp + wr + "</div>")

    if not st["blocked"]:
        tl = _three_lines(ws, s, lang, nums)
        rows = "".join(f'<li><b>{_e(ui[k])}</b>{_e(p["colon"])}' + "<br>".join(tl[k] or [_e(ui["t_none"])]) + "</li>" for k in ("where", "nature", "clues"))
        parts.append(f'<div class="sec"><h3>{_e(ui["three"])}</h3><ol class="pyr">{rows}</ol></div>')
    elif st["hard_block"]:
        parts.append(f'<div class="sec"><p>{_e(ui["blocked_none"])}</p></div>')

    # range chart
    rng = (s.get("charts") or {}).get("range") or {}
    if not st["blocked"]:
        vt = (lambda x: fmt(x, unit, True)) if ratio else pct
        clipped = bool(q.get("unusual_below_clipped"))
        svg = range_svg(rng, ui, vt, below_clipped=clipped)
        cap = ""
        if svg and rng.get("usual_range") and (rng.get("unusual_below") is not None or rng.get("unusual_above") is not None):
            key_ = "range_line_high_only" if clipped else "range_line"
            lo, hi = rng["usual_range"]
            marks = [(vt(lo), lo, "charts.range.usual_range[0]"), (vt(hi), hi, "charts.range.usual_range[1]")]
            if rng.get("unusual_below") is not None:
                marks.append((vt(rng["unusual_below"]), rng["unusual_below"], "charts.range.unusual_below"))
            if rng.get("unusual_above") is not None:
                marks.append((vt(rng["unusual_above"]), rng["unusual_above"], "charts.range.unusual_above"))
            cap = _say(nums, t[key_], marks,
                       n=q["history_n"], lo=vt(lo), hi=vt(hi),
                       below=vt(rng.get("unusual_below")), above=vt(rng.get("unusual_above")))
        body = (f'<figure class="chart">{svg}</figure><p class="note">{_e(ui["range_note"])}</p>' + (f'<p>{cap}</p>' if cap else "")) if svg \
            else f'<p class="note">{_e(ui["range_short"])}</p>'
        parts.append(f'<div class="sec"><h3>{_e(ui["range_title"])}</h3>{body}</div>')

    # Main cross-dimension waterfall + day by day. Per-dimension charts stay in details only.
    ch = s.get("charts") or {}
    if not st["hard_block"] and not st["base_empty"] and (ch.get("waterfall") or ch.get("daily")):
        figs = []
        if ch.get("waterfall"):
            figs.append(f'<figure class="chart">{_svg_inline(waterfall_svg(ws, World(ws), ch["waterfall"], lang))}</figure>')
        if ch.get("daily"):
            figs.append(f'<figure class="chart">{_svg_inline(daily_svg(ch["daily"], lang, unit))}</figure>')
        parts.append(f'<div class="sec"><h3>{_e(ui["charts_title"])}</h3><div class="g2">{"".join(figs)}</div></div>')
        details = ch.get("waterfall_details") or []
        if details:
            dfigs = []
            for detail in details:
                dfigs.append(f'<figure class="chart">{_svg_inline(waterfall_svg(ws, World(ws), detail, lang))}</figure>')
            parts.append(
                f'<div class="sec"><h3>{_e(t["waterfall_details_title"])}</h3>'
                f'<div class="g2">{"".join(dfigs)}</div></div>')
    elif not st["hard_block"] and not st["base_empty"] and ch.get("waterfall_skip"):
        skip_sent = ((s.get("narrative") or {}).get("decomposition_sentence") or {})
        skip_text = skip_sent.get(lang) or skip_sent.get("en") or skip_sent.get("zh")
        if skip_text:
            parts.append(f'<div class="sec"><h3>{_e(ui["charts_title"])}</h3><p>{_e(skip_text)}</p></div>')

    # who does what
    if not st["blocked"]:
        acts = {a["id"]: a for a in ws.world.get("actions", [])}
        lines = [f'<li><b>{_e(label(acts[a]["owner"], lang))}</b>{_e(p["colon"])}{_e(label(acts[a]["action"], lang))}</li>'
                 for a in s.get("actions") or [] if a in acts]
        body = f'<ul>{"".join(lines)}</ul>' if lines else f'<p>{_inline(report._no_owner_line(ws, World(ws), s, unit, lang))}</p>'
        parts.append(f'<div class="sec"><h3>{_e(ui["who_title"])}</h3>{body}</div>')
        todo = _confirm_items(ws, s, lang)
        if todo:
            parts.append(f'<div class="sec"><h3>{_e(ui["confirm_title"])}</h3><ul>{"".join("<li>" + _inline(x) + "</li>" for x in todo)}</ul></div>')
    failed = [c for c in s.get("checks", []) if not c["pass"]]
    if failed:
        def _detail(c):
            d = c.get("detail")
            if not d:
                return ""
            return " · " + _e(report._error_text(t, d, lang) if isinstance(d, str) else d)
        li = "".join(f'<li><b>{_e(report._check_label(t, c["check"], True))}</b> · {_e(report._check_status(t, c, st["hard_block"]))}'
                     + _detail(c) + "</li>" for c in failed)
        parts.append(f'<div class="sec"><h3>{_e(ui["checks_title"])}</h3><ul>{li}</ul></div>')
    return "\n".join(parts)


# ---------- the cells tab ----------

RECORDED_IN = {"intake": "project.yaml · model.yaml · rules.yaml · world.yaml", "p0": "record.json · config, notes, problems",
               "p1": "record.json · quality", "p2": "record.json · qualify, horizontal, cuts, narrative", "p3": "record.json · slots, coverage",
               "p4": "record.json · actions", "p5": "record.json · checks, to_confirm, gaps"}


def _grid(ws, s, lang, nums: Nums, stages: list, writes: int) -> str:
    ui, t, p = UI[lang], T[lang], PUNCT[lang]
    world = World(ws)
    unit, _ = _units(ws, s)
    cells = []
    for c in stages:
        gap = "".join(f'<p class="cg">{g}</p>' for g in c["gaps"]) or '<p class="cg none">&nbsp;</p>'
        cells.append(
            f'<div class="cell {c["klass"]}" role="link" tabindex="0" data-go="trace" data-anchor="{c["id"]}">'
            f'<div class="ch"><b>{_e(c["title"])}</b><span class="pill {_PILL[c["klass"]]}">{_e(c["pill"])}</span></div>'
            f'<div class="cs">{_e(c["sub"])}</div><p>{c["body"]}</p>{gap}</div>')
    wsbar = (f'<div class="wsbar"><b>{_e(ui["wsbar"])}</b> {_e(ui["wsbar_body"].format(n=writes))} '
             f'<a href="#t-struct" data-go="struct">{_e(ui["wsbar_link"])}</a></div>')
    parts = [f'<div class="layer case">{_e(ui["layer_case"])}</div>',
             f'<div class="sec"><h3>{_e(ui["grid_title"])}</h3><p class="note">{_e(ui["grid_note"])}</p><div class="flow">{"".join(cells)}</div>{wsbar}</div>']

    rows = []
    for i, cut in enumerate(s.get("cuts") or []):
        r = cut["result"]
        dl = label(ws.dimensions[cut["dimension"]].get("label", cut["dimension"]), lang)
        scope = " / ".join(f"{label(ws.dimensions[k].get('label', k), lang)}={report.seg_label(ws, world, k, v, lang)}" for k, v in cut["filters"].items())
        share = r.get("top1_abs_share")
        top = report.seg_label(ws, world, cut["dimension"], r["top1_key"], lang) if r.get("top1_key") is not None else "—"
        dec = (cut.get("decision") or {}).get("then")
        rows.append(f"<tr><td class=\"r\">{i + 1}</td><td>{_e(dl)}</td><td>{_e(scope or '—')}</td><td>{_e(top)}</td>"
                    f"<td class=\"r\">{nums.n(share, f'cuts[{i}].result.top1_abs_share', text=pct(share, False)) if share is not None else '—'}</td>"
                    f"<td>{_e(report._decision_text({'then': dec}, lang) if dec else '—')}</td></tr>")
    if rows:
        head = "".join(f"<th>{_e(ui[k])}</th>" for k in ("c_dim", "c_scope", "c_top", "c_share", "c_rule"))
        parts.append(f'<div class="sec"><h3>{_e(ui["cells_title"])}</h3><div class="tw"><table><tr><th class="r">#</th>{head}</tr>{"".join(rows)}</table></div></div>')

    g = [(c["title"], x, RECORDED_IN[c["id"]], ui["gap_script"]) for c in stages for x in c["gaps"]]
    body = (f'<div class="tw"><table><colgroup><col style="width:110px"><col style="width:auto"><col style="width:200px"><col style="width:70px"></colgroup>'
            f'<tr><th>{_e(ui["gap_phase"])}</th><th>{_e(ui["gap_text"])}</th><th>{_e(ui["gap_src"])}</th><th>{_e(ui["gap_kind"])}</th></tr>'
            + "".join(f"<tr><td>{_e(a)}</td><td>{b}</td><td><code class=\"wrap\">{_e(c)}</code></td><td>{_e(k)}</td></tr>" for a, b, c, k in g) + "</table></div>") \
        if g else f'<p class="note">{_e(ui["no_gaps"])}</p>'
    parts.append(f'<div class="sec"><h3>{_e(ui["gaps_title"])}</h3>{body}</div>')
    return "\n".join(parts)


_PILL = {"done": "ok", "part": "warn", "bad": "bad", "empty": "skip", "ref": "struct"}


# ---------- the trace tab ----------

def _raw(obj, ui, limit: int = 6000) -> str:
    text = json.dumps(_plain(obj), ensure_ascii=False, indent=1, default=str)
    cut = len(text) > limit
    return (f'<details class="raw"><summary>{_e(ui["raw"])}' + (f' {_e(ui["raw_cut"].format(n=limit))}' if cut else "")
            + f"</summary><pre>{_e(text[:limit])}</pre></details>")


def _stage_block(c: dict, rows: list, raw, ui) -> str:
    trs = "".join(f"<tr><td><b>{_e(k)}</b></td><td>{v}</td></tr>" for k, v in rows)
    gaps = "".join(f'<p class="cg">{g}</p>' for g in c["gaps"])
    return (f'<section id="{c["id"]}" class="stage"><h3>{_e(c["title"])} <span class="pill {_PILL[c["klass"]]}">{_e(c["pill"])}</span></h3>'
            f'<p>{c["body"]}</p>{f"<div class=gaps>{gaps}</div>" if gaps else ""}'
            f'<details class="trace"><summary>{_e(ui["trace_sum"])}</summary>'
            f'<div class="tw"><table class="kvt"><colgroup><col style="width:130px"><col style="width:auto"></colgroup>'
            f'<tr><th>{_e(ui["t_item"])}</th><th>{_e(ui["t_content"])}</th></tr>{trs}</table></div>{_raw(raw, ui)}</details></section>')


def _check_rows(t, s, tiers=None, names=None) -> str:
    items = []
    for c in s.get("checks") or []:
        if (tiers and c.get("tier") not in tiers) or (names and c["check"] not in names):
            continue
        skipped = c.get("status") == "skipped"
        if skipped:
            mark, glyph = "warn", t.get("skipped", "skipped")
        elif c["pass"]:
            mark, glyph = "ok", "✓"
        else:
            mark, glyph = ("bad" if c.get("tier") == "wrong" else "warn"), "✗"
        items.append(
            f'<li><span class="pill {mark}">{_e(glyph)}</span> '
            f'{_e(report._check_label(t, c["check"], (not c["pass"]) and not skipped))} '
            f'<span class="sub">({_e(c.get("tier"))}; <code>{_e(c["check"])}</code>)</span></li>')
    return f'<ul>{"".join(items)}</ul>' if items else "—"


def _decision_rows(s, lang, ui) -> str:
    items = [f"<li><code>{_e(d['table'])}</code> row {_e(d['row'])} → {_e(report._decision_text(d, lang))}</li>" for d in s.get("decisions") or []]
    return f'<ul>{"".join(items)}</ul>' if items else _e(ui["d_none"])


def _notes_rows(s, ui) -> str:
    items = [f"<li><code>{_e(k)}</code> {_e(json.dumps(_plain(v), ensure_ascii=False))}</li>"
             for n in s.get("notes") or [] if isinstance(n, dict) for k, v in n.items()]
    return f'<ul>{"".join(items)}</ul>' if items else _e(ui["d_none"])


def _steps_of(s, phase) -> str:
    names = [x["step"] for x in s.get("steps") or [] if x.get("phase") == phase]
    return " → ".join(f"<code>{_e(n)}</code>" for n in names) if names else "—"


def _trace(ws, s, lang, nums: Nums, stages: list, writes: int) -> str:
    ui, t, p = UI[lang], T[lang], PUNCT[lang]
    world = World(ws)
    by = {c["id"]: c for c in stages}
    unit, ratio = _units(ws, s)
    q, qq = s.get("quality") or {}, s.get("qualify") or {}
    prov = lambda *paths: " · ".join(f"<code>{_e(x)}</code>" for x in paths)  # noqa: E731
    out = []
    defs = s.get("definitions") or {}

    out.append(_stage_block(by["intake"], [
        (ui["t_command"], f"<code>{_e(ui['cmd_intake'])}</code>"),
        (ui["t_inputs"], _e(ui["in_files"]) + ": " + " ".join(f"<code>{_e(k)}</code>" for k in defs)),
        (ui["t_outputs"], by["intake"]["body"]),
        (ui["t_decisions"], _e(ui["d_none"])),
        (ui["t_checks"], _check_rows(t, s, names={"workspace_valid"})),
        (ui["t_prov"], prov(*(f"{k} {v}" for k, v in defs.items())) + " · " + prov("record.json · definitions")),
    ], defs, ui))

    cfg = s.get("config") or {}
    wd = s.get("window_days") or [None, None]
    out.append(_stage_block(by["p0"], [
        (ui["t_steps"], _steps_of(s, "P0")),
        (ui["t_command"], f"<code class=\"wrap\">{_e(_command(s))}</code>"),
        (ui["t_inputs"], f"<code class=\"wrap\">{_e(json.dumps(_plain(cfg), ensure_ascii=False))}</code>"),
        (ui["t_outputs"], _e(f"{s['current'][0]}~{s['current'][1]} / {s['base'][0]}~{s['base'][1]} · ") +
         _fill("{a} / {b}", a=nums.n(wd[0], "window_days[0]", text=str(wd[0])), b=nums.n(wd[1], "window_days[1]", text=str(wd[1])))
         + _e(f" · order={s.get('order')} · per_day={s.get('per_day')}")),
        (ui["t_decisions"], _notes_rows(s, ui)),
        (ui["t_checks"], _check_rows(t, s, names={"workspace_valid", "windows_same_length"})),
        (ui["t_prov"], prov("config", "current", "base", "window_days", "notes", "problems")),
    ], {k: s.get(k) for k in ("config", "current", "base", "window_days", "days_compared", "per_day", "order", "filters", "notes", "problems")}, ui))

    qrows = "".join(f'<li>{_e(report._dq_name(t, c["check"]))}: <span class="pill {"ok" if c.get("status") == "ok" else "warn"}">{_e(c.get("status"))}</span> '
                    f'<span class="sub">({_e(c.get("level"))})</span></li>' for c in q.get("checks") or [])
    out.append(_stage_block(by["p1"], [
        (ui["t_steps"], _steps_of(s, "P1")),
        (ui["t_command"], f"<code>run.step_quality</code>"),
        (ui["t_inputs"], prov("current", "base", "filters", "history_pairs")),
        (ui["t_outputs"], f"<ul>{qrows}</ul>" if qrows else _e(ui["p1_none"])),
        (ui["t_decisions"], _e(ui["d_none"])),
        (ui["t_checks"], _check_rows(t, s, names={"data_quality"})),
        (ui["t_prov"], prov("quality.checks[*].status", "quality.failed", "quality.warned", "quality.notes")),
    ], {"status": q.get("status"), "suspect": q.get("suspect"), "failed": q.get("failed"), "warned": q.get("warned"),
        "notes": q.get("notes"), "checks": [{"check": c.get("check"), "status": c.get("status"), "level": c.get("level")} for c in q.get("checks") or []]}, ui))

    z = qq.get("robust_z")
    outputs = [_fill(ui["o_levels"] + ": {a} / {b}", a=nums.n(qq.get("total_base"), "qualify.total_base", text=fmt(qq.get("total_base"), unit)),
                     b=nums.n(qq.get("total_cur"), "qualify.total_cur", text=fmt(qq.get("total_cur"), unit))),
               _fill(ui["o_verdict"] + ": " + ui[_verdict_key(s)] + " · z {z} · n {n}", z=nums.n(z, "qualify.robust_z", text="—" if z is None else report._m(f"{z:.2f}")),
                     n=nums.n(qq.get("history_n"), "qualify.history_n", text=str(qq.get("history_n"))))]
    for i, h in enumerate(s.get("horizontal") or []):
        fac = max(h["factors"], key=lambda f: abs(f.get("share") or 0))
        k = h["factors"].index(fac)
        outputs.append(_fill(ui["o_factor"], i=i + 1, f=_e(label(ws.metrics[fac["factor"]].get("label", fac["factor"]), lang)),
                             s=nums.n(fac["share"], f"horizontal[{i}].factors[{k}].share", text=pct(fac["share"], False))))
    for i, cut in enumerate(s.get("cuts") or []):
        r = cut["result"]
        if r.get("top1_key") is not None and r.get("top1_abs_share") is not None:
            outputs.append(_fill(ui["o_cut"], i=i + 1, d=_e(label(ws.dimensions[cut["dimension"]].get("label", cut["dimension"]), lang)),
                                 k=_e(report.seg_label(ws, world, cut["dimension"], r["top1_key"], lang)),
                                 s=nums.n(r["top1_abs_share"], f"cuts[{i}].result.top1_abs_share", text=pct(r["top1_abs_share"], False))))
    out.append(_stage_block(by["p2"], [
        (ui["t_steps"], _steps_of(s, "P2")),
        (ui["t_command"], "<code>run.step_qualify · step_horizontal · step_vertical</code>"),
        (ui["t_inputs"], prov("current", "base", "history_pairs", "model.yaml identities", "model.yaml priorities", "rules.yaml params")),
        (ui["t_outputs"], "<ul>" + "".join(f"<li>{x}</li>" for x in outputs) + "</ul>"),
        (ui["t_decisions"], _decision_rows(s, lang, ui)),
        (ui["t_checks"], _check_rows(t, s, names={"segments_add_up_to_total", "every_decomposition_closes", "contribution_shares_sum_to_100pct",
                                                  "main_chart_adds_up", "identities_computable", "ratios_within_bounds"})),
        (ui["t_prov"], prov("qualify", "horizontal[*].factors", "cuts[*].result.segments", "verdict_unusual", "verdict_market", "decisions")),
    ], {"qualify": {k: v for k, v in qq.items() if k not in ("history", "history_basis")},
        "horizontal": [{k: h.get(k) for k in ("identity", "operator", "y_delta", "closed", "dominant_factor", "dominant_share")} for h in s.get("horizontal") or []],
        "cuts": [{"dimension": c["dimension"], "filters": c["filters"], "top1_key": c["result"].get("top1_key"),
                  "top1_abs_share": c["result"].get("top1_abs_share"), "closed": c["result"].get("closed"), "decision": c.get("decision")}
                 for c in s.get("cuts") or []]}, ui))

    slot_rows = []
    for i, x in enumerate(s.get("slots") or []):
        cites = []
        for c in x.get("citations") or []:
            e = report.find_entry(ws, c["id"])
            tier = ui["tier_data"] if c.get("external") and (c.get("checks") or {}).get("status") == "supported" else _tier_text(ui, e)
            cites.append(f"<code>{_e(c['id'])}</code> <span class=\"sub\">({_e(tier)})</span>")
        slot_rows.append(f'<li>{_e(report.slot_label(ws, world, x, lang))}: <span class="pill {"ok" if x.get("status") == "explained" else "warn"}">'
                         f'{_e(ui.get("slot_" + str(x.get("status")), x.get("status")))}</span>'
                         + (" · " + " ".join(cites) if cites else "") + "</li>")
    cov = s.get("coverage") or {}
    cov_txt = (nums.n(cov["share"], "coverage.share", text=pct(cov["share"], False)) if cov.get("share") is not None
               else nums.n(None, "coverage.share", text=pct(0.0, False), how=ui["how_cov_null"]) + " · " + _e(ui["cov_none"]))
    out.append(_stage_block(by["p3"], [
        (ui["t_steps"], _steps_of(s, "P3")),
        (ui["t_command"], "<code>run.step_explain</code>"),
        (ui["t_inputs"], prov("slots[*].path", "world.yaml mechanisms · events", "external data (three checks)")),
        (ui["t_outputs"], ("<ul>" + "".join(slot_rows) + "</ul>" if slot_rows else _e(ui["o_no"])) + f"<p>{_e(ui['k_coverage'])}: {cov_txt}</p>"),
        (ui["t_decisions"], _e(ui["d_none"])),
        (ui["t_checks"], _check_rows(t, s, names={"every_slot_explained_or_flagged", "explanations_fit_the_change", "outside_events_not_stated_as_fact"})),
        (ui["t_prov"], prov("slots[*].citations", "coverage", "narrative.ruled_out", "to_confirm", "gaps")),
    ], {"slots": [{k: x.get(k) for k in ("id", "status", "dominant_term", "pending_confirmation", "actions")} | {"citations": [
        {k: c.get(k) for k in ("kind", "id", "status", "explains")} for c in x.get("citations") or []]} for x in s.get("slots") or []],
        "coverage": s.get("coverage"), "ruled_out": (s.get("narrative") or {}).get("ruled_out")}, ui))

    acts = {a["id"]: a for a in ws.world.get("actions", [])}
    arows = "".join(f"<li><code>{_e(a)}</code> {_e(label(acts[a]['owner'], lang))}: {_e(label(acts[a]['action'], lang))}</li>" for a in s.get("actions") or [] if a in acts)
    out.append(_stage_block(by["p4"], [
        (ui["t_steps"], _steps_of(s, "P4")),
        (ui["t_command"], "<code>run.step_actions</code>"),
        (ui["t_inputs"], prov("slots[*].actions", "world.yaml actions")),
        (ui["t_outputs"], f"<ul>{arows}</ul>" if arows else _e(ui["o_no"])),
        (ui["t_decisions"], _e(ui["d_none"])),
        (ui["t_checks"], "—"),
        (ui["t_prov"], prov("actions", "world.yaml actions[*]")),
    ], {"actions": s.get("actions")}, ui))

    same = _fingerprint_state(s)
    out.append(_stage_block(by["p5"], [
        (ui["t_steps"], _steps_of(s, "P5")),
        (ui["t_command"], "<code>run.step_checks</code> · <code>run.run</code> " + _e(ui["cmd_note"])),
        (ui["t_inputs"], prov("everything above")),
        (ui["t_outputs"], by["p5"]["body"] + f'<p><code>{_e(s.get("fingerprint", ""))}</code> · {_e(ui["fp_same" if same else "fp_diff"])}</p>'
         + "<p>" + " ".join(f"<code>{_e(f)}</code>" for f in ("record.json", f"report.{lang}.md", f"report.{lang}.html")) + "</p>"),
        (ui["t_decisions"], _e(ui["d_none"])),
        (ui["t_checks"], _check_rows(t, s)),
        (ui["t_prov"], prov("checks", "blocked", "data_suspect", "fingerprint", "definitions")),
    ], {"checks": s.get("checks"), "blocked": s.get("blocked"), "data_suspect": s.get("data_suspect"), "fingerprint": s.get("fingerprint"),
        "created_at": s.get("created_at"), "definitions": s.get("definitions"), "writes": writes}, ui))
    return "\n".join(out)


# ---------- the sources tab ----------

def _sources(ws, s, lang, nums: Nums, out_dir) -> str:
    ui = UI[lang]
    rows = []
    for r in nums.rows:
        chk = nums.check(r)
        pill = {"match": "ok", "mismatch": "bad", "count": "skip", "other": "skip"}[chk]
        note = r["how"] and ui["how_count"].format(how=r["how"])
        rows.append(f'<tr id="{r["id"]}"><td class="r">{_e(r["value"])}</td><td><code>{_e(r["file"])}</code></td>'
                    f'<td><code class="wrap">{_e(r["path"])}</code></td>'
                    f'<td><span class="pill {pill}">{_e(ui["chk_" + chk])}</span>' + (f' <span class="sub">{_e(note)}</span>' if note else "") + "</td>"
                    f'<td class="r">{r["used"]}</td></tr>')
    table = (f'<div class="tw"><table><colgroup><col style="width:110px"><col style="width:120px"><col style="width:auto"><col style="width:260px"><col style="width:96px"></colgroup>'
             f'<tr><th class="r">{_e(ui["src_val"])}</th><th>{_e(ui["src_file"])}</th><th>{_e(ui["src_path"])}</th><th>{_e(ui["src_check"])}</th>'
             f'<th class="r">{_e(ui["src_used"])}</th></tr>{"".join(rows)}</table></div>')
    files = " ".join(f"<code>{_e(f)}</code>" for f in ("record.json", "report.zh.md", "report.en.md", "report.zh.html", "report.en.html"))
    defs = " ".join(f"<code>{_e(k)} {_e(v or '—')}</code>" for k, v in (s.get("definitions") or {}).items())
    return (f'<div class="layer case">{_e(ui["layer_case"])}</div><div class="sec"><h3>{_e(ui["src_title"])}</h3><p class="note">{_e(ui["src_note"])}</p>{table}</div>'
            f'<div class="sec"><h3>{_e(ui["src_files"])}</h3><p>{files}</p><h4>{_e(ui["src_defs"])}</h4><p>{defs}</p></div>')


# ---------- the structure tab ----------

def build_structure_html(ws: Workspace, lang: str = "zh", writes: int = 0, run_definitions: dict | None = None, graph: bool = True) -> str:
    """The structure layer: where the workspace came from, measures and metrics, rules, the business world description in
    numbers, corrections and regression cases (counted, not replayed), definition hashes, and the knowledge graph."""
    lang = lang if lang in UI else "en"
    ui = UI[lang]
    out = [netpage.structure_html(ws, lang, writes=writes, run_definitions=run_definitions, collapsible=False)]
    if graph:
        # The graph page has its own script and ids; shown in a frame it cannot touch this page, and this page cannot touch it.
        page = netpage.render(ws, lang, structure=False)
        out.append(f'<div class="sec"><h3>{_e(ui["graph_title"])}</h3><p class="note">{_e(ui["graph_note"])}</p>'
                   f'<iframe class="network-embed kg" title="{_e(ui["graph_label"])}" sandbox="allow-scripts" srcdoc="{_e(page)}"></iframe></div>')
    return "\n".join(out)


# ---------- the page ----------

def _title(ws, s, lang) -> str:
    q = (s.get("config") or {}).get("question")
    if q:
        return label(q, lang)
    m = s.get("metric")
    return f"{label(ws.metrics.get(m, {}).get('label', m), lang)} {s['current'][0]}~{s['current'][1]}"


def render(ws, s, lang="zh", out_dir: Path | None = None) -> str:
    lang = lang if lang in UI else "en"
    ui = UI[lang]
    out_dir = Path(out_dir) if out_dir is not None else None
    nums = Nums(lang, s)
    writes = 0
    stages = _stages(ws, s, lang, nums, writes)
    summary = _summary(ws, s, lang, nums, out_dir, writes)
    full = md_to_html(report.render(ws, s, lang, out_dir), out_dir)
    grid = _grid(ws, s, lang, nums, stages, writes)
    trace = _trace(ws, s, lang, nums, stages, writes)
    struct = build_structure_html(ws, lang, writes, s.get("definitions"))
    src = _sources(ws, s, lang, nums, out_dir)

    other = "en" if lang == "zh" else "zh"
    meta = (_e(ui["meta"].format(rid=s.get("run_id"), m=s.get("metric"), cur=f"{s['current'][0]}~{s['current'][1]}",
                                 base=f"{s['base'][0]}~{s['base'][1]}", at=s.get("created_at"))) +
            f' · <a href="report.{other}.html">{_e(ui["lang_link"])}</a>')
    words = {**ui, "title": _title(ws, s, lang), "lang_code": lang}
    page = (TEMPLATES / "report.html").read_text(encoding="utf-8")
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: html.escape(str(words.get(m.group(1), m.group(0)))), page)
    data = {"lang": lang, "run_id": s.get("run_id"), "fingerprint": s.get("fingerprint"),
            "stages": [{"id": c["id"], "status": c["klass"]} for c in stages],
            "sources": [{"id": r["id"], "value": r["value"], "file": r["file"], "path": r["path"], "check": nums.check(r)} for r in nums.rows]}
    for marker, body in (("<!--META-->", meta), ("<!--SUMMARY-->", summary), ("<!--FULL-->", full), ("<!--GRID-->", grid),
                         ("<!--TRACE-->", trace), ("<!--SRC-->", src), ("<!--STRUCT-->", struct)):
        page = page.replace(marker, nums.expand(body))
    page = page.replace("<!--STYLE-->", (TEMPLATES / "report.css").read_text(encoding="utf-8"))
    page = page.replace("<!--SCRIPT-->", (TEMPLATES / "report.js").read_text(encoding="utf-8"))
    return page.replace("<!--DATA-->", netpage._json_for_script(data))


def write(ws, s, lang="zh", out_dir: Path | None = None) -> Path:
    out = Path(out_dir) if out_dir is not None else Path(s.get("out_dir") or ws.root)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"report.{lang}.html"
    path.write_text(render(ws, s, lang, out), encoding="utf-8")
    return path
