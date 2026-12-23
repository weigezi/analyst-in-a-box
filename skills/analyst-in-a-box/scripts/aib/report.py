"""Write the analysis for a person: conclusion first, then the breakdown, then why, then who acts.

Every number comes from the run state; nothing here does arithmetic beyond formatting.
Charts use the Okabe-Ito colour-blind-safe palette (M. Okabe & K. Ito, 2008, "Color Universal Design").
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .defaults import param
from . import quality
from .explain import World, entry_text
from .workspace import is_new_route, label

# Display-only long-tail merge. Engine cuts and record.json keep every group.
# Old workspaces with 50 or fewer groups stay byte-identical; only when a workspace
# has more than 50 groups does the display layer merge the tail so the chart cannot overflow.
# New-route tables/charts also merge past 20 rows. Keep the largest absolute movers.
DISPLAY_TAIL_KEEP = 15
DISPLAY_TAIL_NEW_ROUTE_CAP = 20
DISPLAY_TAIL_ANY_CAP = 50
DISPLAY_OTHER_KEY = "__display_other__"

T = {
    "zh": {
        "conclusion": "结论", "unusual": "算不算异常", "breakdown": "拆解", "why": "为什么", "who": "谁该做什么",
        "confirm": "待你确认", "appendix": "附：这次用了什么", "segment": "分组", "base": "基期", "cur": "本期",
        "prev_period": "上期 {a}~{b}",
        "delta": "变化", "share": "占变化", "structure": "结构", "rate": "指标", "interaction": "交叉",
        "mix": "结构差异", "performance": "表现差异", "unmatched": "只在一边有", "factor": "因子",
        "contribution": "贡献", "vs": "对比", "main_from": "主要来自", "of_change": "占变化的",
        "larger_structure": "结构主导：变化主要来自各组占比变了，而不是各组自己的水平变了。",
        "larger_rate": "指标主导：变化主要来自各组自己的水平变了，而不是占比变了。",
        "larger_mix": "结构差异主导：两边卖的组合不一样。", "larger_performance": "表现差异主导：同一组在两边长得不一样。",
        "spread": "这一刀切下去变化分散在各组，没有单点，停在这一层。", "drill": "单点集中，往下钻：", "single": "单点集中：",
        "qualify_scope": "这一节看的是整体{m}，不是两边的差。",
        "unusual_low": "和自己过去 {n} 期比，这一期明显偏低（稳健 z 值 {z}，低于门槛 {t}）。",
        "unusual_high": "和自己过去 {n} 期比，这一期明显偏高（稳健 z 值 {z}，高于门槛 {t}）。",
        "within": "和自己过去 {n} 期比，这一期在通常范围内（稳健 z 值 {z}）。",
        "no_history": "历史太短，判断不了这一期算不算异常。",
        "market_own": "同期大盘 {mg}，按大盘应变化 {mp}，实际变化 {d}；自己的部分 {op}，占 {os}。下滑是自己的问题，往内部拆。",
        "market_market": "同期大盘 {mg}，按大盘应变化 {mp}，实际变化 {d}；大部分是跟着大盘走的（占 {ms}）。",
        "calendar": "注意：两期的节假日对不齐（{items}），{cmp}会被日历放大或压低。",
        "cmp_yoy": "同比", "cmp_pop": "环比",
        "mechanism": "机制", "event": "事件", "hypothesis": "推测", "supported": "推测，已过三道检查",
        "timing_only": "推测，只有时间对得上，未证实", "not_supported": "推测，时间都对不上",
        "timing": "时间", "slice": "影响的那一块", "size": "量级", "evidence": "证据",
        "overlap": "重叠 {n} 天", "slice_text": "占变化 {v}（门槛 {t}）", "size_text": "事件那几天占这一块变化的 {v}（门槛 {t}）",
        "refute": "推翻条件：剔除事件那几天后这一块仍然同样下滑，这个推测就不成立。",
        "gap": "数据上看到「{seg}」的变化，原因待你确认。直接告诉我原因，我会记下来，下次不再问。",
        "status_confirmed": "已确认", "status_proposed": "待确认", "source": "出处", "refuted_by": "什么数据出现就推翻它", "owner": "负责人",
        "no_action": "还没有登记可做的动作。",
        "no_owner": "变动落在这里：{items}。这些地方还没有登记负责人，也没有登记动作。直接告诉我谁负责，我会记下来，下次不再问。", "coverage": "需要业务解释的地方：{e}/{n} 处有记录可引（覆盖率 {p}）。",
        "definitions": "口径版本", "decisions": "命中的规则", "checks": "交付前自检", "pass": "通过", "fail": "未通过",
        "skipped": "跳过",
        "fail_data": "标存疑（不挡报告）", "fail_evidence": "未齐（不挡报告）",
        "blocked": "⚠️ 交付前自检没通过。下面没有一个数可以当作发现，请先处理这些问题：", "you_may_not_know": "你可能还不知道",
        "blocked_head": "**还不是发现。** 下面的数是按现有数据算出来的，没通过的自检处理好之前不下结论。",
        "blocked_computed": "这些数是按现有数据算出来的，在没通过的自检处理好之前，不算发现。",
        "blocked_why": "不点名原因：交付前自检没通过，这里的内容还不是发现。",
        "blocked_who": "不点名负责人：交付前自检没通过，这里的内容还不是发现。",
        "check_workspace_valid": "工作区的设置文件能读、没有矛盾",
        "check_data_quality": "数据质量",
        "check_windows_same_length": "两期天数一致（或已按日均比较）",
        "check_windows_same_length_fail": "两期天数不同",
        "check_base_has_data": "基期有数据",
        "check_base_has_data_fail": "基期没有数据",
        "check_cut_errors": "每一刀切分都能算出来",
        "check_cut_errors_fail": "有维度在基期算不出来",
        "check_identities_computable": "公式里的每一项都算得出来",
        "check_ratios_within_bounds": "「部分÷整体」型比率没有超出 [0, 1]",
        "check_segments_add_up_to_total": "各组加起来等于总数",
        "check_every_decomposition_closes": "每一种拆法，各部分加起来都等于总变化",
        "check_contribution_shares_sum_to_100pct": "各部分的占比加起来是 100%",
        "check_main_chart_adds_up": "主图各步加起来等于总变化",
        "check_every_slot_explained_or_flagged": "每个变化集中的地方，要么有原因，要么标明了没有",
        "check_explanations_fit_the_change": "引用的原因能解释这次的变化",
        "check_outside_events_not_stated_as_fact": "外部事件没有被当成事实写",
        "check_every_cut_went_through_a_decision_table": "每一步拆还是停，都按事先写好的规则定",
        "ratios_within_bounds_block": "有比率超出了 [0, 1]（例如转化率超过 100%）。这通常说明分母把编号加起来了，而不是数不重复的个数。请先改度量的汇总方式，再跑报告。",
        "err_base_total_zero": "基期合计为 0，增长率没有定义",
        "err_den_zero_period": "某一期的分母合计为 0，比率没有定义",
        "err_data_in_doubt": "数据存疑",
        "dq_calendar_complete": "日历完整度",
        "dq_key_unique": "订单编号唯一",
        "dq_row_ratio": "行数比例",
        "dq_daily_volume_steady": "每日单量平稳",
        "dq_daily_value_steady": "每日金额平稳",
        "dq_no_single_row_dominates": "单行不主导",
        "dq_dimension_values_stable": "分组取值稳定",
        "dec_verdict": "判断", "dec_action": "动作", "dec_reason": "理由", "dec_next": "下一步",
        "dec_unusual_low": "异常偏低", "dec_unusual_high": "异常偏高", "dec_within_usual_range": "在正常范围内",
        "dec_own": "自己的", "dec_market": "跟大盘", "dec_no_market_data": "没有大盘数据",
        "dec_drill": "继续往下切", "dec_stop": "停", "dec_single_point": "单点突出",
        "dec_whole_number_within_usual_range": "整体在正常范围内", "dec_spread_or_noise": "分散或噪声",
        "dec_break_down_internally": "往内部拆",
        "no_breakdown": "这次没有算出拆解{reason}。", "no_breakdown_why": "没有算出拆解，所以没有点名原因。",
        "no_breakdown_dims": "：这个指标在这个工作区里没有可以切的维度", "flat_head": "**{m}**{p}在这个精度下看不出变化（基期 {b}，本期 {c}）。",
        "gap_a_b": "{a} {cmp} {ga}，{b} {cmp} {gb}，差 {gap}。", "horizontal": "按公式拆",
        "rate_change": "从 {b} 到 {c}（{d}）。", "amount_change": "比基期 {g}（{b} → {c}）。",
        "main_share": "主要来自 **{seg}**：{v}，占全部变化的 {p}。",
        "main_over": "主要来自 **{seg}**：{v}，单它一项就比总变化（{total}）还大，其他各组合计 {rest}，抵掉了一部分。",
        "main_abs": "主要来自 **{seg}**：{v}，占全部变动幅度的 {p}。",
        "market_own2": "同期大盘 {mg}，照大盘走本该 {mp}；实际 {d}。差出来的 {op} 是自己的，往内部拆。",
        "market_market2": "同期大盘 {mg}，照大盘走本该 {mp}；实际 {d}，大部分是跟着大盘走的。",
        "size_text2": "事件那几天的变化 {e}，是这一块全部变化 {all} 的 {v}（门槛 {t}）",
        "size_note": "超过 100% 说明其余几天这一块在涨。",
        "confirm_external": "「{what}」目前是推测（{st}）。你确认后我会把它标成已确认。",
        "confirm_proposed": "「{what}」还没确认。",
        "suspect": "**数据存疑**：{items}。数据核实之前，不把任何原因当成已解释。",
        "data_tier_failed": "**数据存疑**：{items}。",
        "base_empty": "基期没有数据，无法比较。",
        "base_empty_see": "见结论：基期没有数据。",
        "current_empty": "本期没有数据，无法比较。",
        "current_empty_see": "见结论：本期没有数据。",
        "both_empty": "基期和本期都没有数据，无法比较。",
        "both_empty_see": "见结论：基期和本期都没有数据。",
        "cut_errors_note": "**数据说明**：{items}。",
        "cut_error_item": "「{dim}」这一刀在基期算不出来：{reason}",
        "all_cuts_failed_why": "所有切分维度在基期都算不出来，暂时拆不到原因。",
        "all_cuts_failed_who": "先核对这些维度的基期数据，再重新拆。",
        "evidence_checks": "证据类检查（不挡报告）",
        "per_day_auto": "两期天数不同（本期 {cur} 天、基期 {base} 天），按日均比较。",
        "in_doubt_mark": "（存疑）",
        "note_blank_amounts": "{column} 有空白：本期 {blank:,} / {rows:,} 行（{share}）为空，基期 {base_blank:,} / {base_rows:,} 行（{base_share}）为空，空白的行没有计入金额",
        "note_zero_amounts": "{column} 为 0 的行：本期 {zero:,} / {rows:,} 行（{share}）；这些行仍算作一单，会拉低按单计的数",
        "note_looks_like_rate": "{column} 的所有值都在 0 到 1 之间（{min} 到 {max}，{n:,} 行），像是比率而不是金额；比率加总没有意义，请确认它真的是可以相加的量",
        "note_repeats_per_entity": "{column} 对同一个 {entity} 在不同日期上几乎总是同一个值（{entities:,} 个里有 {pct} 如此），像是存量或价目而不是每次发生的金额；加总会把它每期重复算一次，请确认",
        "note_top_rows_concentrated": "最大 {n} 张单本期合计 {current_sum}，基期合计 {base_sum}；本期这 {n} 张的金额之和相当于本期增量的 {share}（金额÷增量，不等于它们贡献了这么多变化）",
        "note_top_rows_concentrated_over": "最大 {n} 张单本期合计 {current_sum}，基期合计 {base_sum}；本期变化很小，这 {n} 张金额远大于增量（金额÷增量 = {share}），占比仅作参考，不等于它们贡献了这么多变化",
        "err_windows_days": "本期 {cur} 天、基期 {base} 天，长度不同，不能直接比（请设 per_day: true 改比日均）",
        "data_note": "**数据说明**：{items}。这会影响怎么读这些数。",
        "quality_warn": "**数据提醒**：{items}。这些不影响下面的数怎么算，但值得核一下。",
        "quality_warn_blocked": "**数据提醒**：{items}。这一项单独不会拦住报告，要和上面没通过的自检一起看。",
        "data_note_blocked": "**数据说明**：{items}。这些单独不会拦住报告；没通过的自检处理好之后，它们会影响怎么读这些数。",
        "closed_inferred": "{days}按不营业处理，这是从数据推出来的假设，还没人确认（{note}）。这几天没有数据不算缺数据。",
        "closed_evidence": "数据里 {e}/{w} 个{d}没有任何记录", "closed_no_evidence": "依据见工作区记录",
        "q_calendar_complete": "有些该有数据的日子一条记录都没有（{v}）",
        "q_key_unique": "订单编号有重复（{v}）",
        "q_row_ratio": "一期的记录比另一期少得多，两期没法比（{v}）",
        "q_monthly": "{src} 的数据按月记（每条记录的日期都是当月 1 号），而这次的时间窗不是整月，所以窗里没有记录；请改用整月的窗口",
        "q_daily_volume_steady": "有几天的记录条数和平常差太多，像是重复导入或只导了一部分（{v}）",
        "q_daily_value_steady": "有几天的金额是平常的好几倍或几分之一，像是单位或口径变了（{v}）",
        "q_no_single_row_dominates": "一条记录就占了变化的一大块（{v}）",
        "q_dimension_values_stable": "有一个值消失、同时冒出一个差不多大的新值，像是改了名（{v}）",
        "fit_change": "这条记录在两期的情况不同，能解释这次的变化。",
        "fit_why_mix_matters": "这条记录两期都成立：它说明了占比变化为什么会拉动这个数，但解释不了占比为什么变了。",
        "fit_cannot_explain_change": "这条记录两期都成立，解释不了这次的变化。",
        "fit_term_mismatch": "这条记录说它影响的是{acts}，但这一块主要是{term}在变，对不上。",
        "term_structure": "占比", "term_rate": "各组自己的水平",
        "gap_mix": "数据上看到「{seg}」的变化主要是占比变了，已有记录解释不了占比为什么变。你知道这段时间发生了什么吗？",
        "data_suspect_slot": "数据存疑，先不下结论。",
        "possible_cause": "可能的原因", "from_document": "来自文档，待确认：{ref}", "from_system_record": "来自系统记录，待确认：{ref}",
        "quote_line": "原文：「{q}」", "pending_line": "这条还没人确认，所以不算已解释。你确认后我会把它标成已确认。",
        "drill_quiet": "整体在通常范围内，但这一组的变化远超它自己过去的波动，往下看：",
        "stop_quiet": "整体在通常范围内，各组也没有明显超出自己的波动，停在这一层。",
        "stop_small": "第一名这一组样本太少，不点名（{n} 个 {unit}，门槛 {min}）。",
        "no_owner_quiet": "{lead}变动最大的是：{items}。这些地方还没有登记负责人，也没有登记动作。直接告诉我谁负责，我会记下来，下次不再问。",
        "no_owner_general": "{lead}这是普遍变化（没有解释格过三条线），那些变动最大的组不算主要问题。还没有登记负责人或动作。",
        "stop_first_quiet": "整体在通常范围内，所以只切了第一刀（{dim}）就停了。", "stop_first_other": "只切了第一刀（{dim}），没有往任何一组下钻。",
        "dom_big_quiet": "「{seg}」占全部变动的 {share}，超过你设的单点门槛 {need}；不往下钻：整体在通常范围内{swing}。",
        "dom_big_small": "「{seg}」占全部变动的 {share}，超过你设的单点门槛 {need}，但样本太少，不点名，不往下钻。",
        "dom_big_other": "「{seg}」占全部变动的 {share}，超过你设的单点门槛 {need}，但不往下钻：{why}。",
        "swing_within": "，这一组也没有超出它自己过去的波动（z 值 {z}，要到 {zmin}）",
        "swing_no_history": "，这一组没有历史，没法和它自己的波动比",
        "why_no_history": "它没有历史，没法和它自己的波动比", "why_other": "它没有通过单点的全部检验",
        "why_in_step": "它基本是跟着其余各组一起动的（超出其余各组的部分占全部变动的 {ex}，要到 {need}）",
        "why_within_swing": "它的变化在它自己过去的波动之内（z 值 {z}，要到 {zmin}）",
        "stop_not_single": "不是单点：最大的一组没有通过单点的全部检验（占比、超出其余各组的部分、相对自己波动的大小），分析停在这一层。",
        "ro_cut_big": "{dim}这一刀（不往下钻：最大的一组占全部变动的 {share}，但没有通过单点的全部检验）",
        "cross_check": "反过来验证：", "cross_ok": "从另一边切也指向同一组，两层说的是同一个原因。",
        "cross_no": "从另一边切指向的不是同一组，两层可能是两件事。",
        "head_amount": "**{m}**{p}比基期{dir} {a}（{g}，{b} → {c}）。",
        "head_rate": "**{m}**{p}从 {b} {dir}到 {c}（{d}）。",
        "up": "多了", "down": "少了", "rise": "升", "fall": "降",
        "main_amount": "过线的解释格是 **{seg}**：{v}，它自己比基期 {g}。",
        "main_rate": "过线的解释格是 **{seg}**：拉动 {v}。",
        "rest_line": "去掉这一块，其余部分 {r}，平时是 {u}，{judge}。",
        "rest_same": "和平时差不多", "rest_better": "比平时好", "rest_worse": "比平时差",
        "onset_line": "从 {d} 开始（逐日对比找到的变化起点）。",
        "onset_event": "和「{e}」的开始日期{gap}。", "same_day": "是同一天", "days_after": "差 {n} 天",
        "recent_line": "最近几周（{whole}整体 / {seg}）：{items}。", "weight_of": "「{seg}」的占比",
        "secondary": "另外过线的解释格是 **{seg}**：{v}。",
        "general_change": "这是普遍变化：没有解释格同时过贡献度、超额倍数和占比变化三条线。下面给出分布和余差，不硬造主因。",
        "general_change_dist": "分布：{items}。",
        "general_change_residual": "余差（未单独列出的 {n} 组）：{v}（占变动幅度 {p}）。",
        "structure_exit": "另有 {n} 项本期归零（{items}），合计 {delta}，占本刀变动 {pct}。",
        "structure_entrant": "另有 {n} 项本期新进（{items}），合计 {delta}，占本刀变动 {pct}。",
        "offsets": "反向抵消：{items}，抵掉了一部分。",
        "combination_landing": "组合落点 **{seg}**：占全部交叉格变动 {cross}，占总变化 {of_total}，方向为{direction}（两边 {sides}）。来自{origin}。",
        "combination_landing_no_cross": "组合落点 **{seg}**：占总变化 {of_total}，方向为{direction}（两边 {sides}）。来自{origin}。",
        "combination_side_share": "{seg} 占该边变动 {share}",
        "combination_from_main": "主因",
        "combination_from_secondary": "同方向次要原因",
        "combination_from_offset": "反向抵消项",
        "combination_reason_unconfirmed": "业务原因还没证实。",
        "skipped_sources": "跳过的辅助表",
        "skipped_source_line": "辅助表 `{source}` 已跳过：指标 {metric}，公式 {identity}，缺列 {columns}，缺维度 {dimensions}。{reason}",
        "skipped_source_reason_missing_filter_column": "这张辅助表缺少当前筛选要用的列，公式里的这一项没有算，也没有当成 0。",
        "ruled_out": "排除：{items}。",
        "ro_market": "大盘（按这家店相对大盘的常态差距估计，跟着大盘本该 {v}，方向相反或量小）",
        "ro_record": "「{what}」（两期都成立，解释不了这次的变化）",
        "ro_record_mix": "「{what}」（只说明占比变化为什么会拉动这个数，没说明占比为什么变）",
        "ro_event": "「{what}」（外部事件，没过三道检查）",
        "ro_cut": "{dim}这一刀（各组变化分散，没有单独突出的）",
        "ro_quiet": "整体在通常范围内，没有一组明显超出自己的波动",
        "dominance": "**主导判断**：{t}",
        "dom_general_change": "普遍变化：没有解释格同时过贡献度、超额倍数和占比变化三条线，不以单点门槛点名主因。",
        "dom_concentrated": "集中在「{seg}」：它多变的部分占全部变动的 {p}。",
        "dom_spread": "分散：没有一组明显超出其余各组的同步变化。",
        "range_line": "过去 {n} 期里，中间一半的变化落在 {lo} 到 {hi} 之间；低于 {below} 或高于 {above} 才判为异常（门槛线，不是正常范围）。",
        "range_line_high_only": "过去 {n} 期里，中间一半的变化落在 {lo} 到 {hi} 之间；高于 {above} 才判为异常地高（门槛线，不是正常范围）。这个数起伏太大，往下的门槛线已经低于 −100%，而降幅最多 −100%，所以下跌这边没有异常线。",
        "rebound_line": "上一期本身变了 {change}，落在平时范围之外且与本期方向相反，这一期更像反弹（基期窗口 {base}）。",
        "left_out": "有 {n} 期因为两边节假日对不齐，没算进比较的历史：{items}。",
        "market_usual": "同期大盘 {mg}。这家店过去通常比大盘 {gap}，按这个常态估计本期应变化 {ep}；实际 {d}，差出来的 {op} 是自己的。这是估计，不是精确账目（只按大盘算的话，自己的部分是 {plain}）。",
        "flat_history": "过去 {n} 期的变化一模一样（波动为零），没法用波动大小判断这一期算不算异常。",
        "short_history": "历史太短（{n} 期），判断不了这一期算不算异常。",
        "share_abs": "占净变化", "bar_note": "主标签为占净变化份额；括号内为绝对金额", "w_base": "基期", "w_cur": "本期", "w_others": "其他 {n} 组",
        "w_residual": "余差", "w_residual_n": "余差（{n} 组）",
        "daily_title": "逐日对比", "waterfall_title": "从基期到本期",
        "waterfall_details_title": "分维度明细（非主结论）",
        "residual_concentrated_note": "余差内部仍较集中；未把未过关成员升格为关键成员。",
        "pvm": "量、结构、价格", "pvm_term": "部分", "pvm_volume": "卖得多少（量）", "pvm_mix": "卖了什么（结构）",
        "pvm_price": "卖多少钱（价格）", "pvm_new": "新上的", "pvm_gone": "下架的",
        "pvm_line": "{lead}为主：总件数 {q}。价格变化最大的是「{seg}」：{v}（单价 {p0} → {p1}）。",
        "ga": "按客户拆", "ga_bucket": "客户", "ga_customers": "人数", "ga_new": "新客", "ga_resurrected": "回流",
        "ga_expansion": "老客多买", "ga_contraction": "老客少买", "ga_churned": "流失", "ga_retained": "留下的部分",
        "ga_line": "增减比（新增÷流失）{q}，留住了基期的 {r}。没有客户编号的订单变化 {o}，不在上表里。",
        "tree": "按公式拆到底", "notchecked": "这份报告没有检查什么",
        "definitions_unconfirmed": "口径未确认",
        "outside_unverified": "网络外，未经口径验证",
        "net_coverage": "网络覆盖", "outside_section": "网络外核对", "alternative": "另一条路", "residual": "残差",
        "earlier_findings": "此前记录的发现", "earlier_findings_line": "（{run}）{text}",
        "out_ok": "路线没有切的、可以单列切开的列，都核对过了。",
        "out_ok_looked": "路线没有切的、可以单列切开的列，都看过了。",
        "out_none": "网络里没有漏到外面的、可以单列切开的列。",
        "out_partial": "网络外有一部分可以单列切开的列核对过了，其余跳过了。",
        "out_partial_looked": "网络外有一部分可以单列切开的列看过了，其余跳过了。",
        "out_all_skipped": "网络外可以单列切开的列，这一次都没能切开。",
        "out_error": "网络外核对没有完成。这次运行继续往下走了。",
        "out_line": "`{dim}` = {key}，占变化 {share}，意外程度（JS）{surprise}。{label}",
        "out_skipped": "跳过 `{dim}`：{reason}",
        "cov_order": "切片族顺序（{source}）：{order}。",
        "cov_dims": "网络内维度：{dims}。", "cov_drilled": "这次沿网络切了：{drilled}。",
        "cov_share": "网络内那一块占变化 {share}。", "cov_none": "无",
        "alt_line": "网络外最强的一列是 `{dim}` = {key}，占变化 {share}，意外程度（JS）{surprise}。{label}",
        "alt_none": "网络外没有一列更显眼。",
        "res_intro": "变化拆成五个互不重叠的集合。A 是网络内的格子，B 是网络内维度有空值的行，C 是第一刀的取值只在一个时期出现，D 是还没被前面认领的网络外格子，E 是剩下的。",
        "res_unsupported": "这个指标不能拆成加总后等于总变化的互不重叠集合，所以这里不给残差分账。",
        "res_unstable": "五个集合加起来和总变化对不齐，超过了通常的舍入误差。这组残差不稳定。",
        "res_revise": "网络外的格子单独量，比网络内那一块动得更大。假设卡值得改一改。",
        "res_line": "{name}：{value}（占变化 {share}）",
        "res_stand": "网络外格子单独量的变化：{value}。{label}",
        "nc_used": "用到的：{items}。", "nc_cut": "切的维度：{cut}。", "nc_not_cut": "能切但这次没切：{rest}。", "nc_no_cut": "这次没有切任何维度。",
        "nc_as_is": "数字就是上面这些列原样加出来的，所以算毛额，除非列本身或下面的剔除规则已经把退款和退货排除在外。数字只来自上面列出的表。",
        "nc_removed": "计数前剔除的行：{items}。",
        "nc_removed_item": "`{source}` 里 `{column}` 是 {values} 的行（本期 {c:,}/{cr:,} 行，基期 {b:,}/{br:,} 行）",
        "nc_no_rule": "没有任何规则剔除已取消或已冲销的行，这类行如果存在，会算进每一个数里。",
        "nc_copies_once": "完全相同的行只算一条。", "nc_copies_every_row": "完全相同的行各算一条记录。",
        "nc_copies_unknown": "你说过不知道完全相同的行是不是第二条真实记录，所以每一行都算。",
        "nc_copies_none": "没有记录关于完全相同的行的回答，所以每一行都算。",
        "nc_blank": "切的列里的空白值：{items}。",
        "nc_blank_item": "`{column}` 本期 {b:,}/{n:,} 行（{share}）为空，基期 {bb:,}/{bn:,} 行（{bshare}）为空",
        "nc_no_blank": "切的列（{dims}）里没有空白值。",
        "nc_no_event": "没有核对任何外部事件（活动、节假日、调价）和这次变化的关系。",
        "nc_no_event_looked": "没有把任何外部事件（活动、节假日、调价）和这次变化对照看过。",
        "nc_events": "和这次变化核对过的外部事件：{ids}（看时间、范围、量级，见“为什么”）。",
        "nc_events_looked": "和这次变化看过的外部事件：{ids}（看时间、范围、量级，见“为什么”）。",
        "nc_no_market": "没有和大盘或同行的数比较。",
        "nc_checks": "{ran} 项交付前自检跑过，{failed}。数据说明 {notes} 条。", "nc_none_failed": "全部通过",
        "nc_failed": "没通过的：{names}", "nc_flagged": "标存疑的：{names}",
        "nc_dq_warned": "数据质量检查里有提醒：{names}。",
        "agg_sum": "`{source}` 里 `{column}` 的合计", "agg_count": "`{source}` 的行数",
        "agg_count_distinct": "`{source}` 里 `{column}` 的不同取值个数", "agg_mean": "`{source}` 里 `{column}` 的平均",
        "agg_min": "`{source}` 里 `{column}` 的最小值", "agg_max": "`{source}` 里 `{column}` 的最大值", "dated_by": "按 `{date}` 归期", "tree_split": "{m}按{d}拆：占比变化 {s}，各组自己的水平 {r}，{lead}。",
        "lead_structure": "占比主导", "lead_rate": "各组水平主导", "lead_tie": "两者相当",
    },
    "en": {
        "conclusion": "Conclusion", "unusual": "Is it unusual?", "breakdown": "Breakdown", "why": "Why", "who": "Who should act",
        "confirm": "Waiting for you", "appendix": "Appendix: what this run used", "segment": "Segment", "base": "Base",
        "prev_period": "previous period {a}~{b}",
        "cur": "Current", "delta": "Change", "share": "Share of change", "structure": "Structure", "rate": "Rate",
        "interaction": "Interaction", "mix": "Mix", "performance": "Performance", "unmatched": "One side only",
        "factor": "Factor", "contribution": "Contribution", "vs": "vs", "main_from": "Mainly from", "of_change": "of the change",
        "larger_structure": "Structure-led: the change comes mainly from the mix of groups, not from each group's own level.",
        "larger_rate": "Rate-led: the change comes mainly from each group's own level, not from the mix.",
        "larger_mix": "Mix-led: the two sides sell a different mix.", "larger_performance": "Performance-led: the same group grew differently on the two sides.",
        "spread": "This cut spreads the change across groups; no single point, so the analysis stops here.",
        "drill": "Single point; drilling into: ", "single": "Single point: ",
        "qualify_scope": "This section is about {m} as a whole, not the gap between the two sides.",
        "unusual_low": "Against its own last {n} periods this one is clearly low (robust z {z}, below the threshold {t}).",
        "unusual_high": "Against its own last {n} periods this one is clearly high (robust z {z}, above the threshold {t}).",
        "within": "Against its own last {n} periods this one is within the usual range (robust z {z}).",
        "no_history": "Not enough history to say whether this period is unusual.",
        "market_own": "The market moved {mg}; following the market we would have changed by {mp}, we actually changed by {d}. Our own part is {op} ({os}). It is our own problem; break it down internally.",
        "market_market": "The market moved {mg}; following the market we would have changed by {mp}, we actually changed by {d}. Most of it moved with the market ({ms}).",
        "calendar": "Note: the two periods hold different holidays ({items}); {cmp} figures are distorted by the calendar.",
        "cmp_yoy": "year on year", "cmp_pop": "period over period",
        "mechanism": "Mechanism", "event": "Event", "hypothesis": "Hypothesis", "supported": "Hypothesis, passed all three checks",
        "timing_only": "Hypothesis, timing matches only, not proven", "not_supported": "Hypothesis, timing does not match",
        "timing": "Timing", "slice": "Affected slice", "size": "Size", "evidence": "Evidence",
        "overlap": "{n} days overlap", "slice_text": "{v} of the change (threshold {t})", "size_text": "{v} of the slice's change falls on the event's days (threshold {t})",
        "refute": "Refuted if, without the event's days, this slice still falls just as much.",
        "gap": "The data shows a change in \"{seg}\"; the reason is waiting for you. Tell me the reason and I will record it and not ask again.",
        "status_confirmed": "confirmed", "status_proposed": "to confirm", "source": "source", "refuted_by": "what data would refute it", "owner": "owner",
        "no_action": "No actions recorded yet.",
        "no_owner": "The movement sits here: {items}. No owner and no action is recorded for these yet. Tell me who owns it and I will record it and not ask again.", "coverage": "Places that need a business explanation: {e} of {n} can cite a record (coverage {p}).",
        "definitions": "Definitions version", "decisions": "Rules that fired", "checks": "Pre-delivery checks", "pass": "pass", "fail": "FAIL",
        "skipped": "skipped",
        "fail_data": "flagged (does not block)", "fail_evidence": "incomplete (does not block)",
        "blocked": "⚠️ Pre-delivery checks failed. No number below is a finding yet; fix what failed first:", "you_may_not_know": "You may not know",
        "blocked_head": "**Not a finding yet.** The figures below are computed from the data as loaded; nothing is concluded until the failed check is fixed.",
        "blocked_computed": "These figures are computed from the data as loaded. They are not findings while the failed check stands.",
        "blocked_why": "No cause is named: the pre-delivery check failed, so nothing here is a finding yet.",
        "blocked_who": "Nobody is named: the pre-delivery check failed, so nothing here is a finding yet.",
        "check_workspace_valid": "The workspace settings load without contradictions",
        "check_data_quality": "Data quality",
        "check_windows_same_length": "Both periods compared on equal footing",
        "check_windows_same_length_fail": "The two periods have different lengths",
        "check_base_has_data": "The base period has data",
        "check_base_has_data_fail": "The base period has no data",
        "check_cut_errors": "Every cut by dimension can be computed",
        "check_cut_errors_fail": "Some dimensions could not be computed in the base period",
        "check_identities_computable": "Every term of the formula can be computed",
        "check_ratios_within_bounds": "Part-over-whole ratios stay within [0, 1]",
        "check_segments_add_up_to_total": "The groups add up to the total",
        "check_every_decomposition_closes": "Every breakdown adds up to the total change",
        "check_contribution_shares_sum_to_100pct": "The shares of each breakdown add up to 100%",
        "check_main_chart_adds_up": "The main chart steps add up to the net change",
        "check_every_slot_explained_or_flagged": "Every place the change sits either has a cause or is flagged as not having one",
        "check_explanations_fit_the_change": "Every cited cause can explain this change",
        "check_outside_events_not_stated_as_fact": "Outside events are not stated as fact",
        "check_every_cut_went_through_a_decision_table": "Every decision to go on or stop followed rules written down beforehand",
        "ratios_within_bounds_block": "A ratio went outside [0, 1] (for example a conversion rate above 100%). That usually means the denominator summed identifiers instead of counting distinct values. Fix how the measure is aggregated, then run again.",
        "err_base_total_zero": "base total is zero; growth is undefined",
        "err_den_zero_period": "total denominator is zero in one period; the rate is undefined",
        "err_data_in_doubt": "data in doubt",
        "dq_calendar_complete": "Calendar complete",
        "dq_key_unique": "Key unique",
        "dq_row_ratio": "Row ratio",
        "dq_daily_volume_steady": "Daily volume steady",
        "dq_daily_value_steady": "Daily value steady",
        "dq_no_single_row_dominates": "No single row dominates",
        "dq_dimension_values_stable": "Dimension values stable",
        "dec_verdict": "verdict", "dec_action": "action", "dec_reason": "reason", "dec_next": "next",
        "dec_unusual_low": "unusual low", "dec_unusual_high": "unusual high", "dec_within_usual_range": "within usual range",
        "dec_own": "own", "dec_market": "market", "dec_no_market_data": "no market data",
        "dec_drill": "drill", "dec_stop": "stop", "dec_single_point": "single point",
        "dec_whole_number_within_usual_range": "whole number within usual range", "dec_spread_or_noise": "spread or noise",
        "dec_break_down_internally": "break down internally",
        "no_breakdown": "No breakdown was computed{reason}.", "no_breakdown_why": "No breakdown was computed, so no cause is named.",
        "no_breakdown_dims": ": this metric has no dimension to cut by in this workspace", "flat_head": "**{m}**{p} showed no visible change at this precision (base: {b}, current: {c}).",
        "gap_a_b": "{a} {ga} {cmp}, {b} {gb}; a gap of {gap}.", "horizontal": "By formula",
        "rate_change": " moved from {b} to {c} ({d}).", "amount_change": " {g} vs base ({b} → {c}).",
        "main_share": "Mainly from **{seg}**: {v}, {p} of the total change.",
        "main_over": "Mainly from **{seg}**: {v}. This one item is larger than the total change ({total}); the other groups added {rest} and offset part of it.",
        "main_abs": "Mainly from **{seg}**: {v}, {p} of all movement.",
        "market_own2": "The market moved {mg}; following it we would have changed by {mp}. We actually changed by {d}. The difference, {op}, is our own; break it down internally.",
        "market_market2": "The market moved {mg}; following it we would have changed by {mp}. We actually changed by {d}; most of it moved with the market.",
        "size_text2": "the change on the event's days, {e}, is {v} of the slice's whole change {all} (threshold {t})",
        "size_note": "above 100% means the slice grew on the other days.",
        "confirm_external": "\"{what}\" is a hypothesis ({st}). Confirm it and I will mark it confirmed.",
        "confirm_proposed": "\"{what}\" is not confirmed yet.",
        "suspect": "**Data in doubt**: {items}. No cause counts as explained until the data is checked.",
        "data_tier_failed": "**Data in doubt**: {items}.",
        "base_empty": "Base period has no data; cannot compare.",
        "base_empty_see": "See the conclusion: the base period has no data.",
        "current_empty": "Current period has no data; cannot compare.",
        "current_empty_see": "See the conclusion: the current period has no data.",
        "both_empty": "Base and current periods both have no data; cannot compare.",
        "both_empty_see": "See the conclusion: base and current periods both have no data.",
        "cut_errors_note": "**Data note**: {items}.",
        "cut_error_item": "The cut by \"{dim}\" could not be computed in the base period: {reason}",
        "all_cuts_failed_why": "No dimension could be cut in the base period; no breakdown is available.",
        "all_cuts_failed_who": "Check these dimensions' base period data, then run again.",
        "evidence_checks": "Evidence checks (do not stop the report)",
        "per_day_auto": "The two periods have different lengths (current {cur} days, base {base} days); comparing daily averages.",
        "in_doubt_mark": " (in doubt)",
        "note_blank_amounts": "{column} has blank cells: {blank:,} of {rows:,} rows ({share}) in the current period and {base_blank:,} of {base_rows:,} ({base_share}) in the base are blank; blank rows add nothing to the amount",
        "note_zero_amounts": "{column} is exactly 0 on {zero:,} of {rows:,} rows ({share}) in the current period; these rows still count as an order and pull per-order figures down",
        "note_looks_like_rate": "every value of {column} is between 0 and 1 ({min} to {max}, {n:,} rows), which looks like a rate, not an amount; rates cannot be added up, so confirm it is a quantity that adds",
        "note_repeats_per_entity": "{column} carries the same value for the same {entity} on different dates for {pct} of {entities:,} of them, which looks like a level (a balance, a price list) rather than an amount that happens each time; summing counts it again every period, so confirm",
        "note_top_rows_concentrated": "the largest {n} invoices total {current_sum} in the current period and {base_sum} in the base; their current sum is {share} of the period's change (amount ÷ change — not the same as how much they contributed)",
        "note_top_rows_concentrated_over": "the largest {n} invoices total {current_sum} now and {base_sum} in the base; the period moved little, so their amount ÷ change ({share}) is only a reference — not how much they contributed",
        "err_windows_days": "current has {cur} days, base has {base}; windows of different length are not comparable (re-run with per_day: true to compare daily averages)",
        "data_note": "**Data note**: {items}. This changes how to read these numbers.",
        "quality_warn": "**Data note**: {items}. This does not change how the numbers are computed, but it is worth a look.",
        "quality_warn_blocked": "**Data note**: {items}. This alone would not stop a report; read it together with the failed check above.",
        "data_note_blocked": "**Data note**: {items}. These alone would not stop a report; they change how to read these numbers once the failed check is fixed.",
        "closed_inferred": "{days} treated as closed: an assumption drawn from the data, not yet confirmed by anyone ({note}). Missing rows on these days are not counted as missing data.",
        "closed_evidence": "no rows on {e} of the {w} {d}s in the data", "closed_no_evidence": "the evidence is in the workspace record",
        "q_calendar_complete": "some days that should have data have no rows at all ({v})",
        "q_key_unique": "order ids repeat ({v})",
        "q_row_ratio": "one period has almost no rows compared with the other, so the two cannot be compared ({v})",
        "q_monthly": "{src} is monthly data (every record is dated the 1st of a month) and this window is not whole months, so it holds no records; use a window of whole months",
        "q_daily_volume_steady": "some days have far more or far fewer rows than usual, as if loaded twice or only partly ({v})",
        "q_daily_value_steady": "some days' totals are several times (or a fraction of) the usual, as if a unit or definition changed ({v})",
        "q_no_single_row_dominates": "one row carries a large part of the change ({v})",
        "q_dimension_values_stable": "one value disappeared while a new one of similar size appeared, as if renamed ({v})",
        "fit_change": "This record differs between the two periods, so it can explain this change.",
        "fit_why_mix_matters": "This record holds in both periods: it says why a shift in mix moves the number, not why the mix shifted.",
        "fit_cannot_explain_change": "This record holds in both periods; it cannot explain this change.",
        "fit_term_mismatch": "This record says it acts on {acts}, but what moved here is {term}; they do not match.",
        "term_structure": "the mix", "term_rate": "each group's own level",
        "gap_mix": "The data shows \"{seg}\" moved mainly through a shift in mix; no record explains why the mix shifted. Do you know what happened in this period?",
        "data_suspect_slot": "Data in doubt; no conclusion yet.",
        "possible_cause": "Possible cause", "from_document": "from a document, to confirm: {ref}",
        "from_system_record": "from a system record, to confirm: {ref}", "quote_line": "The document says: \"{q}\"",
        "pending_line": "Nobody has confirmed this yet, so it does not count as explained. Confirm it and I will mark it confirmed.",
        "drill_quiet": "The whole number is within its usual range, but this group moved far beyond its own past swings; looking inside: ",
        "stop_quiet": "The whole number is within its usual range and no group stands out from its own swings; stopping here.",
        "stop_small": "The top group is too small to name ({n} {unit}, threshold {min}).",
        "no_owner_quiet": "{lead} Its largest movers: {items}. No owner and no action is recorded for these yet. Tell me who owns it and I will record it and not ask again.",
        "no_owner_general": "{lead} This is a general change (no explanation cell cleared the three gates), so those movers are not named as a main problem. No owner and no action is recorded yet.",
        "stop_first_quiet": "The total is within its usual range, so the run stopped at the first cut ({dim}).",
        "stop_first_other": "The run stopped at the first cut ({dim}) without drilling into a group.",
        "dom_big_quiet": "\"{seg}\" carries {share} of all movement, above your single-point threshold of {need}. It is not drilled: the total is within its usual range{swing}.",
        "dom_big_small": "\"{seg}\" carries {share} of all movement, above your single-point threshold of {need}, but it is too small to name, so it is not drilled.",
        "dom_big_other": "\"{seg}\" carries {share} of all movement, above your single-point threshold of {need}, but it is not drilled: {why}.",
        "swing_within": " and this group did not move beyond its own usual swings (z {z}, needs {zmin})",
        "swing_no_history": " and this group has no history to judge its own swings against",
        "why_no_history": "it has no history to judge its own swings against", "why_other": "it did not pass every test for a single point",
        "why_in_step": "it moved mostly in step with the other groups (what it moved beyond them is {ex} of all movement, needs {need})",
        "why_within_swing": "its change is within its own usual swings (z {z}, needs {zmin})",
        "stop_not_single": "Not a single point: the largest group did not pass every test (share, excess over the others, size against its own swings), so the analysis stops here.",
        "ro_cut_big": "the cut by {dim} (not drilled: the largest group carries {share} of all movement, but did not pass every test for a single point)",
        "cross_check": "Checked from the other side: ", "cross_ok": "cutting the other way points to the same group, so the two layers describe one cause.",
        "cross_no": "cutting the other way points elsewhere, so the two layers may be two separate things.",
        "head_amount": "**{m}**{p} was {dir} {a} on the base ({g}, {b} → {c}).",
        "head_rate": "**{m}**{p} {dir} from {b} to {c} ({d}).",
        "up": "up", "down": "down", "rise": "rose", "fall": "fell",
        "main_amount": "The explanation cell that clears the gates is **{seg}**: {v}; on its own it changed {g} on the base.",
        "main_rate": "The explanation cell that clears the gates is **{seg}**: it moved the number by {v}.",
        "rest_line": "Without it, the rest changed {r}; it usually changes {u}, so it is {judge}.",
        "rest_same": "about as usual", "rest_better": "better than usual", "rest_worse": "worse than usual",
        "onset_line": "It started on {d} (the change point found day by day).",
        "onset_event": "That {gap} the start of \"{e}\".", "same_day": "is the same day as", "days_after": "is {n} days from",
        "recent_line": "The last weeks ({whole} as a whole / {seg}): {items}.", "weight_of": "the share of \"{seg}\"",
        "secondary": "Another explanation cell that clears the gates is **{seg}**: {v}.",
        "general_change": "This is a general change: no explanation cell clears contribution, excess multiple, and share change together. Distribution and residual are shown; no main cause is invented.",
        "general_change_dist": "Distribution: {items}.",
        "general_change_residual": "Residual ({n} groups not listed separately): {v} ({p} of movement).",
        "structure_exit": "Also, {n} items went to zero this period ({items}), together {delta}, share of this cut movement {pct}.",
        "structure_entrant": "Also, {n} items entered this period ({items}), together {delta}, share of this cut movement {pct}.",
        "offsets": "Offsetting: {items}, which offset part of it.",
        "combination_landing": "Combination landing **{seg}**: share of all cross movement {cross}, share of the total change {of_total}, {direction} (sides {sides}). From {origin}.",
        "combination_landing_no_cross": "Combination landing **{seg}**: share of the total change {of_total}, {direction} (sides {sides}). From {origin}.",
        "combination_side_share": "{seg} share of that side {share}",
        "combination_from_main": "the main cause",
        "combination_from_secondary": "a same-direction secondary cause",
        "combination_from_offset": "an offsetting cause",
        "combination_reason_unconfirmed": " Business reason not yet confirmed.",
        "skipped_sources": "Skipped auxiliary tables",
        "skipped_source_line": "Auxiliary table `{source}` was skipped: metric {metric}, formula {identity}, missing columns {columns}, missing dimensions {dimensions}. {reason}",
        "skipped_source_reason_missing_filter_column": "This auxiliary table lacks the column the current filter needs, so this formula term was left out and was not treated as 0.",
        "ruled_out": "Ruled out: {items}.",
        "ro_market": "the market (estimated from this business's usual gap to it, following it would have meant {v}: the other way, or small)",
        "ro_record": "\"{what}\" (true in both periods; it cannot explain this change)",
        "ro_record_mix": "\"{what}\" (it says why a shift in mix moves the number, not why the mix shifted)",
        "ro_event": "\"{what}\" (outside event that did not pass the three checks)",
        "ro_cut": "the cut by {dim} (the change is spread; no group stands out)",
        "ro_quiet": "the whole number is within its usual range, and no group stands out from its own swings",
        "dominance": "**What led**: {t}",
        "dom_general_change": "general change: no explanation cell cleared contribution, excess multiple, and share change; the single-point threshold is not used to name a main cause.",
        "dom_concentrated": "concentrated in \"{seg}\": what it moved beyond the others is {p} of all movement.",
        "dom_spread": "spread: no group moved clearly beyond the others.",
        "range_line": "Over the last {n} periods the middle half of changes fell between {lo} and {hi}; below {below} or above {above} counts as unusual (threshold lines, not the usual range).",
        "range_line_high_only": "Over the last {n} periods the middle half of changes fell between {lo} and {hi}; above {above} counts as unusually high (threshold line, not the usual range). This number swings so much that the lower threshold would sit below −100%, and a fall cannot be larger than −100%, so there is no unusual line on the downside.",
        "rebound_line": "The previous period itself moved {change}, outside its usual range and opposite this period, so this looks more like a rebound (base window {base}).",
        "left_out": "{n} periods were left out of the history because the two sides held different holidays: {items}.",
        "market_usual": "The market moved {mg}. This business usually runs {gap} against the market; on that basis it should have changed by {ep}. It changed by {d}, so {op} is its own. This is an estimate, not an exact account (counting only the market, its own part would be {plain}).",
        "flat_history": "The last {n} periods all changed by exactly the same amount (flat history), so their spread cannot say whether this one is unusual.",
        "short_history": "Not enough history ({n} periods) to say whether this period is unusual.",
        "share_abs": "Share of net change", "bar_note": "main label: share of net change; brackets: absolute amount", "w_base": "Base", "w_cur": "Current", "w_others": "{n} others",
        "w_residual": "Residual", "w_residual_n": "Residual ({n} groups)",
        "daily_title": "Day by day", "waterfall_title": "From base to current",
        "waterfall_details_title": "Per-dimension details (not the main conclusion)",
        "residual_concentrated_note": "Residual is still concentrated inside; members that failed the gates were not promoted to key members.",
        "pvm": "Volume, mix and price", "pvm_term": "Part", "pvm_volume": "Selling more or less (volume)",
        "pvm_mix": "Selling a different mix", "pvm_price": "Charging differently (price)", "pvm_new": "New items", "pvm_gone": "Items gone",
        "pvm_line": "Mostly {lead}: total quantity {q}. The largest price change is \"{seg}\": {v} (unit price {p0} → {p1}).",
        "ga": "By customer", "ga_bucket": "Customers", "ga_customers": "Count", "ga_new": "New", "ga_resurrected": "Came back",
        "ga_expansion": "Bought more", "ga_contraction": "Bought less", "ga_churned": "Lost", "ga_retained": "Kept",
        "ga_line": "Quick ratio (gains ÷ losses) {q}; {r} of the base was kept. Orders without a customer id changed by {o} and are not in the table.",
        "tree": "Whole formula tree", "notchecked": "What this report did not check",
        "definitions_unconfirmed": "definitions unconfirmed",
        "outside_unverified": "outside the network, definitions unverified",
        "net_coverage": "Network coverage", "outside_section": "Checked outside the network",
        "alternative": "Alternative", "residual": "Residual",
        "earlier_findings": "Earlier findings", "earlier_findings_line": "({run}) {text}",
        "out_ok": "Every cut-eligible single column the route did not cut was checked.",
        "out_ok_looked": "Every cut-eligible single column the route did not cut was looked at.",
        "out_none": "No cut-eligible single column sat outside the network.",
        "out_partial": "Some cut-eligible columns outside the network were checked; others were skipped.",
        "out_partial_looked": "Some cut-eligible columns outside the network were looked at; others were skipped.",
        "out_all_skipped": "No cut-eligible column outside the network could be cut.",
        "out_error": "The outside-network scan did not finish. The run continued.",
        "out_line": "`{dim}` = {key}, share of change {share}, surprise (JS) {surprise}. {label}",
        "out_skipped": "Skipped `{dim}`: {reason}",
        "cov_order": "Family order ({source}): {order}.",
        "cov_dims": "In-network dimensions: {dims}.", "cov_drilled": "Drilled along the network: {drilled}.",
        "cov_share": "In-network share of the change: {share}.", "cov_none": "none",
        "alt_line": "Strongest column outside the network: `{dim}` = {key}, share of change {share}, surprise (JS) {surprise}. {label}",
        "alt_none": "No column outside the network stood out.",
        "res_intro": "The change is split into five disjoint sets. A is the in-network cells, B is blank on an in-network dimension, C is a first-cut value seen in only one period, D is an outside cell not already claimed, and E is the rest.",
        "res_unsupported": "This measure cannot be split into disjoint sets that add up to the change, so no residual partition is reported.",
        "res_unstable": "The five sets do not add up to the change within ordinary rounding. Treat the split as unstable.",
        "res_revise": "Measured on their own, the outside cells move more than the in-network cells. The hypothesis card should be revised.",
        "res_line": "{name}: {value} ({share} of the change)",
        "res_stand": "Outside cells measured on their own: {value}. {label}",
        "nc_used": "Used: {items}.", "nc_cut": "Cut by: {cut}.", "nc_not_cut": "Could be cut by but was not: {rest}.", "nc_no_cut": "No cut was made.",
        "nc_as_is": "The number is those columns taken as they are, so it is gross unless the column itself or a removal rule below already leaves refunds and returns out. The numbers come only from the tables listed above.",
        "nc_removed": "Removed before counting: {items}.",
        "nc_removed_item": "rows of `{source}` where `{column}` is {values} ({c:,} of {cr:,} rows in the current period, {b:,} of {br:,} in the base)",
        "nc_no_rule": "No rule removes cancelled or reversed rows, so any such rows are counted in every number.",
        "nc_copies_once": "Exact copies of a row are counted once.", "nc_copies_every_row": "Exact copies of a row are counted as separate records.",
        "nc_copies_unknown": "You said you do not know whether an exact copy of a row is a second real record, so every row is counted.",
        "nc_copies_none": "No answer is recorded about exact copies of a row, so every row is counted.",
        "nc_blank": "Blank values in the cut columns: {items}.",
        "nc_blank_item": "`{column}` is blank on {b:,} of {n:,} rows ({share}) in the current period and {bb:,} of {bn:,} ({bshare}) in the base",
        "nc_no_blank": "No blank values in the cut columns ({dims}).",
        "nc_no_event": "No outside event (a campaign, a holiday, a price change) was checked against this change.",
        "nc_no_event_looked": "No external event (campaign, holiday, price change) was looked at alongside this move.",
        "nc_events": "Outside events checked against this change: {ids} (timing, slice and size; see Why).",
        "nc_events_looked": "Outside events looked at against this change: {ids} (timing, slice and size; see Why).",
        "nc_no_market": "No market or peer figures were compared.",
        "nc_checks": "{ran} pre-delivery checks ran; {failed}. Data notes raised: {notes}.", "nc_none_failed": "none failed",
        "nc_failed": "failed: {names}", "nc_flagged": "flagged (does not block): {names}",
        "nc_dq_warned": "Data-quality checks that raised a warning: {names}.",
        "agg_sum": "the sum of `{column}` in `{source}`", "agg_count": "the number of rows in `{source}`",
        "agg_count_distinct": "the number of distinct `{column}` in `{source}`", "agg_mean": "the mean of `{column}` in `{source}`",
        "agg_min": "the smallest `{column}` in `{source}`", "agg_max": "the largest `{column}` in `{source}`", "dated_by": "dated by `{date}`", "tree_split": "{m}, split by {d}: mix {s}, each group's own level {r}; {lead}.",
        "lead_structure": "mix led", "lead_rate": "own level led", "lead_tie": "neither led",
    },
}


SOURCE_KINDS = {
    "zh": {"user": "用户原话", "document": "文档", "data": "数据推出", "system_record": "系统记录",
           "general_knowledge": "通用常识", "demo_setting": "演示设定", "formula": "公式",
           "inferred": "AI 推断", "default": "未作答默认值",
           "user_confirmed": "你确认过，AI 记录", "material": "材料/SQL 提取",
           "data_inferred": "数据推断（待确认）"},
    "en": {"user": "user's words", "document": "document", "data": "inferred from data", "system_record": "system record",
           "general_knowledge": "general knowledge", "demo_setting": "demo setting", "formula": "formula",
           "inferred": "AI inference", "default": "unanswered default",
           "user_confirmed": "You confirmed this (recorded by AI)", "material": "Extracted from material/SQL",
           "data_inferred": "Inferred from data (unconfirmed)"},
}
# Historical workspace labels keep their original SOURCE_KINDS wording.
KNOWLEDGE_HISTORICAL_KINDS = ("user", "document", "data", "inferred")
WEEKDAY_NAMES = {"zh": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"],
                 "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]}
PUNCT = {"zh": {"colon": "：", "comma": "，", "semi": "；", "open": "（", "close": "）", "stop": "。"},
         "en": {"colon": ": ", "comma": ", ", "semi": "; ", "open": " (", "close": ")", "stop": "."}}


MINUS = "\u2212"  # a real minus sign, not a hyphen, for every negative number shown to a person


def _m(s: str) -> str:
    return MINUS + s[1:] if s.startswith("-") else s


def fmt(v, unit=None, signed=False):
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "—"
    if unit == "ratio":
        return _m(f"{v:+.2%}" if signed else f"{v:.2%}")
    if unit == "count":
        return _m(f"{v:+,.0f}" if signed else f"{v:,.0f}")
    if abs(v) >= 1000:
        return _m(f"{v:+,.0f}" if signed else f"{v:,.0f}")
    return _m(f"{v:+,.2f}" if signed else f"{v:,.2f}")


def pct(v, signed=True):
    return "—" if v is None else _m(f"{v:+.1%}" if signed else f"{v:.1%}")


def share_of_total_text(v, lang="zh"):
    """Unsigned magnitude of a share of the total change.

    At or under 100% this is an unsigned percent. Past 100% it is a ratio, with
    no percent sign. The sign is not part of the figure; say it with
    ``share_of_total_direction``.
    """
    if v is None:
        return "—"
    magnitude = abs(v)
    if magnitude > 1:
        shown = f"{magnitude:.3f}"
        return f"{shown} 倍" if lang == "zh" else f"{shown} times"
    return pct(magnitude, signed=False)


def share_of_total_direction(v, lang="zh"):
    """Which way this cell moved relative to the total change, in words."""
    if v is None:
        return "—"
    if lang == "zh":
        return "同向" if v >= 0 else "反向抵消"
    return "same direction" if v >= 0 else "offsetting the other way"


def pp(v):
    return "—" if v is None else _m(f"{v * 100:+.1f}pp")


def _shown_as_zero(text: str) -> bool:
    digits = text.replace("−", "-").replace(",", "").replace("+", "").replace("-", "").replace(".", "")
    return digits == "" or set(digits) <= {"0"}


def _tiny_signed(v, start=3, stop=12):
    """Smallest decimal precision that keeps a non-zero tiny change from displaying as zero."""
    for decimals in range(start, stop + 1):
        shown = _m(f"{v:+,.{decimals}f}")
        if not _shown_as_zero(shown):
            return shown
    return _m(f"{v:+,.{stop}f}")


def _delta_text(v, unit):
    """Signed second-order change. Only unit=ratio is written in percentage points (report.py headline rule).

    Count and other non-ratio units keep enough decimals that a non-zero change never displays as zero.
    Ordinary non-ratio count metrics still go through fmt() and stay integers.
    """
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "—"
    if unit == "ratio":
        return pp(v)
    if unit == "count":
        if abs(v) >= 1000:
            return _m(f"{v:+,.0f}")
        if v == 0 or abs(v) >= 0.01:
            return _m(f"{v:+,.2f}")
        return _tiny_signed(v)
    shown = fmt(v, unit, True)
    if v != 0 and 0 < abs(v) < 0.01 and _shown_as_zero(shown):
        return _tiny_signed(v)
    return shown


def _ratio_second_order(result) -> bool:
    """Ratio second-order rows carry structure/rate terms, not contrib_w1/contrib_w2."""
    segs = (result or {}).get("segments") or []
    return bool(segs) and "structure" in segs[0]


def _cmp_label(t, s) -> str:
    """Name the comparison the way the run configured it: pop → 环比 / period over period, else 同比 / year on year."""
    return t["cmp_pop" if (s.get("config") or {}).get("base") == "pop" else "cmp_yoy"]


BLANK = {"en": "(blank)", "zh": "(空)"}


def is_blank(key) -> bool:
    """An empty cell or the word NULL: a row with no recorded value, not a group called NULL. Display only; the
    group keeps its key, so no number and no grouping changes."""
    if key is None or (isinstance(key, float) and key != key):
        return True
    return str(key).strip().casefold() in ("", "null")


def _distinct(a, b):
    """a and b written with just enough significant digits to tell them apart, both written the same way."""
    for n in range(3, 13):
        x, y = f"{a:#.{n}g}", f"{b:#.{n}g}"
        if x != y:
            return x, y
    return f"{a:#.12g}", f"{b:#.12g}"


def _headline(t, p, mlab, period, unit, ratio, base, cur):
    """The first sentence of the conclusion. The direction word follows the sign of the unrounded change; when the two
    values are written the same at the precision shown, nothing is called a rise or a fall."""
    per = f"{p['open']}{period}{p['close']}"
    d = cur - base
    if fmt(base, unit) == fmt(cur, unit):
        b, c = (fmt(base, unit),) * 2 if base == cur else _distinct(base, cur)
        return t["flat_head"].format(m=mlab, p=per, b=b, c=c)
    if ratio:
        # unit=ratio: the gap between two rates is percentage points, not a percent of a percent.
        d_text = _m(f"{d * 100:+.2f}pp") if unit == "ratio" else fmt(d, unit, True)
        return t["head_rate"].format(m=mlab, p=per, dir=t["rise" if d >= 0 else "fall"],
                                     b=fmt(base, unit), c=fmt(cur, unit), d=d_text)
    g = cur / base - 1 if base else None
    return t["head_amount"].format(m=mlab, p=per, dir=t["up" if d >= 0 else "down"],
                                   a=fmt(abs(d), "count" if unit != "ratio" and abs(d) >= 0.5 else unit), g=pct(g),
                                   b=fmt(base, unit), c=fmt(cur, unit))


def seg_label(ws, world, dim, key, lang):
    eid = world.entity_for(dim, key)
    named = label(world.entities[eid].get("label"), lang) if eid else None
    # A name a person gave the value wins; the label intake writes is the raw key itself.
    if is_blank(key) and (named is None or is_blank(named)):
        return BLANK.get(lang, BLANK["en"])
    return named if named is not None else str(key)


def slot_label(ws, world, slot, lang):
    parts = [*slot["path"], [slot["dimension"], slot["value"]]]
    return " → ".join(f"{label(ws.dimensions[d].get('label', d), lang)}={seg_label(ws, world, d, v, lang)}" for d, v in parts)


def combination_seg(ws, world, landing, lang):
    """Label for a recorded combination cell: dim=value × dim=value."""
    dims = landing.get("dimensions") or []
    vals = landing.get("values") or []
    parts = []
    for dim, val in zip(dims, vals):
        dlab = label(ws.dimensions.get(dim, {}).get("label", dim), lang)
        parts.append(f"{dlab}={seg_label(ws, world, dim, val, lang)}")
    return " × ".join(parts)


def combination_origin_label(t, origin: str) -> str:
    return t.get(f"combination_from_{origin}", origin or "")


def combination_sides_text(ws, world, shares, lang) -> str:
    p, t = PUNCT[lang], T[lang]
    items = []
    for side in (shares or {}).get("sides") or []:
        dim, val = side.get("dimension"), side.get("value")
        dlab = label(ws.dimensions.get(dim, {}).get("label", dim), lang)
        seg = f"{dlab}={seg_label(ws, world, dim, val, lang)}"
        items.append(t["combination_side_share"].format(seg=seg, share=pct(side.get("share"), signed=False)))
    return p["comma"].join(items)


def no_business_hypothesis(ws) -> bool:
    """Same empty-world check as the combination conclusion tests: no mechanisms and no events."""
    world = getattr(ws, "world", None) or {}
    return not world.get("mechanisms") and not world.get("events")


# Two landings that hit nearly the same rows are one landing. Not a calibrated default.
_ROW_OVERLAP = 0.9
_CONCLUSION_LANDINGS = 3


def _combination_row_ids(ws, s, combo) -> frozenset:
    """Rows in the base window and the current window that this landing hits."""
    import pandas as pd

    metric = s.get("metric")
    base, cur = s.get("base"), s.get("current")
    if not metric or not base or not cur:
        return frozenset()
    try:
        measure = ws.metric_measures(metric)[0]
        spec = ws.measures[measure]
        frame = ws.sources.frame(spec["source"])
    except (KeyError, IndexError, ValueError):
        return frozenset()
    date_col = spec.get("date")
    if not date_col or date_col not in frame.columns:
        return frozenset()
    stamp = pd.to_datetime(frame[date_col])
    b0, b1 = pd.Timestamp(base[0]), pd.Timestamp(base[1])
    c0, c1 = pd.Timestamp(cur[0]), pd.Timestamp(cur[1])
    mask = ((stamp >= b0) & (stamp <= b1)) | ((stamp >= c0) & (stamp <= c1))
    part = frame.loc[mask]
    landing = combo.get("landing") or {}
    constraints = dict(s.get("filters") or {})
    constraints.update(combo.get("filters") or {})
    for dim, val in zip(landing.get("dimensions") or [], landing.get("values") or []):
        constraints[dim] = val
    for dim, val in constraints.items():
        try:
            col = ws.column(measure, dim)
        except (KeyError, ValueError):
            return frozenset()
        if col not in part.columns:
            return frozenset()
        part = part.loc[part[col].astype(str) == str(val)]
    return frozenset(part.index.tolist())


def _overlap_rank(combo) -> tuple:
    """Prefer a larger move, then a higher block share, then a stable dimension name."""
    landing = combo.get("landing") or {}
    shares = combo.get("shares") or {}
    impact = abs(shares.get("of_total") or 0.0)
    concentration = 0.0
    sides = shares.get("sides") or []
    if sides and isinstance(sides[0].get("share"), (int, float)):
        concentration = abs(sides[0]["share"])
    dims = tuple(str(d) for d in (landing.get("dimensions") or []))
    vals = tuple(str(v) for v in (landing.get("values") or []))
    return (-impact, -concentration, dims, vals)


def _dedupe_overlapping(ws, s, combos: list[dict]) -> list[dict]:
    """Drop a landing whose rows contain a finer one, and collapse near-copies.

    A strict subset is the finer cell and is kept. A Jaccard overlap of at least
    ``_ROW_OVERLAP`` keeps one landing: larger impact, then higher block share,
    then dimension name.
    """
    rows = [_combination_row_ids(ws, s, combo) for combo in combos]
    drop = set()
    for j, outer in enumerate(rows):
        if not outer:
            continue
        for i, inner in enumerate(rows):
            if i != j and inner and inner < outer:
                drop.add(j)
                break
    kept = [i for i in range(len(combos)) if i not in drop]
    parent = {i: i for i in kept}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for n, i in enumerate(kept):
        for j in kept[n + 1:]:
            left, right = rows[i], rows[j]
            if not left or not right:
                continue
            union = len(left | right)
            if union and len(left & right) / union >= _ROW_OVERLAP:
                parent[find(j)] = find(i)
    clusters: dict[int, list[int]] = {}
    for i in kept:
        clusters.setdefault(find(i), []).append(i)
    chosen = [min(members, key=lambda i: _overlap_rank(combos[i])) for members in clusters.values()]
    chosen.sort()
    return [combos[i] for i in chosen]


def _cap_combinations(combos: list[dict]) -> list[dict]:
    """At most three landings. Main, then secondary, then offset; larger move first."""
    def rank(combo):
        landing = combo.get("landing") or {}
        role = {"main": 0, "secondary": 1, "offset": 2}.get(landing.get("from") or "", 3)
        impact = abs((combo.get("shares") or {}).get("of_total") or 0.0)
        dims = tuple(str(d) for d in (landing.get("dimensions") or []))
        vals = tuple(str(v) for v in (landing.get("values") or []))
        return (role, -impact, dims, vals)

    return sorted(combos, key=rank)[:_CONCLUSION_LANDINGS]


def shown_combinations(ws, s) -> list[dict]:
    """Landings the conclusion shows: overlaps collapsed, then at most three."""
    combos = [c for c in ((s.get("narrative") or {}).get("combinations") or []) if isinstance(c, dict)]
    return _cap_combinations(_dedupe_overlapping(ws, s, combos))


def combination_landing_line(ws, world, combo, lang, mark_unconfirmed=False) -> str | None:
    """One combination sentence. A missing joint cross share drops that clause."""
    t = T[lang]
    landing, shares = combo.get("landing") or {}, combo.get("shares") or {}
    if not landing or not shares:
        return None
    seg = combination_seg(ws, world, landing, lang)
    sides = combination_sides_text(ws, world, shares, lang)
    origin = combination_origin_label(t, landing.get("from") or "")
    of_total = shares.get("of_total")
    fields = dict(
        seg=seg, of_total=share_of_total_text(of_total, lang),
        direction=share_of_total_direction(of_total, lang),
        sides=sides, origin=origin)
    if shares.get("cross") is None:
        line = t["combination_landing_no_cross"].format(**fields)
    else:
        line = t["combination_landing"].format(cross=share_of_total_text(shares.get("cross"), lang), **fields)
    if mark_unconfirmed:
        line = f"{line}{t['combination_reason_unconfirmed']}"
    return line


def skipped_source_lines(s, lang) -> list[str]:
    """Plain-language lines for auxiliary tables the run skipped. Empty when none were skipped."""
    rows = [row for row in (s.get("skipped_sources") or []) if isinstance(row, dict)]
    if not rows:
        return []
    t, p = T[lang], PUNCT[lang]
    lines = [f"**{t['skipped_sources']}**"]
    none = "—"
    for row in rows:
        reason_key = f"skipped_source_reason_{row.get('reason') or ''}"
        reason = t.get(reason_key) or str(row.get("reason") or none)
        columns = p["comma"].join(str(x) for x in (row.get("missing_columns") or [])) or none
        dimensions = p["comma"].join(str(x) for x in (row.get("missing_dimensions") or [])) or none
        lines.append(t["skipped_source_line"].format(
            source=row.get("source") or none,
            metric=row.get("metric") if row.get("metric") is not None else none,
            identity=row.get("identity") if row.get("identity") is not None else none,
            columns=columns, dimensions=dimensions, reason=reason))
    return lines


def shown_cuts(ws, s) -> list[dict]:
    """Cuts the breakdown prints. Synonym combination cuts that hit the same rows keep one table."""
    cuts = list(s.get("cuts") or [])
    combo_cuts = [cut for cut in cuts if cut.get("role") == "combination"]
    if len(combo_cuts) < 2:
        return cuts
    kept = {id(cut) for cut in _dedupe_overlapping(ws, s, combo_cuts)}
    return [cut for cut in cuts if cut.get("role") != "combination" or id(cut) in kept]


def combination_conclusion_lines(ws, s, lang) -> list[str]:
    """Markdown lines for combination landings already recorded on the run. Numbers unchanged.

    Overlapping landings collapse to the finer or the stronger cell. At most three
    are written. The unconfirmed-reason tag is added only when the workspace has no
    business hypothesis (empty mechanisms and empty events).
    """
    combos = shown_combinations(ws, s)
    if not combos:
        return []
    world = World(ws)
    mark_unconfirmed = no_business_hypothesis(ws)
    lines = []
    for combo in combos:
        line = combination_landing_line(ws, world, combo, lang, mark_unconfirmed)
        if line:
            lines.append(line)
    return lines


def bar_svg(rows, title="", value_text=None):
    """rows: [(label, value, share)] -> a horizontal bar chart of contributions, as an SVG string.
    Each bar is labelled with its signed change, as in the table, and its share of all movement in brackets
    (the share has no sign: the sign belongs to the change, so a label cannot contradict the bar's direction)."""
    value_text = value_text or (lambda v: fmt(v, None, True))
    w, h, left, pad = 640, 26, 170, 8
    height = pad * 2 + h * len(rows) + (22 if title else 0)
    top = pad + (22 if title else 0)
    mx = max((abs(v) for _, v, _ in rows), default=1) or 1
    has_neg, has_pos = any(v < 0 for _, v, _ in rows), any(v > 0 for _, v, _ in rows)
    span = w - left - 150
    zero = left + (span / 2 if has_neg and has_pos else span if has_neg else 0)
    scale = (span / 2 if has_neg and has_pos else span) / mx
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{height}" viewBox="0 0 {w} {height}" '
           f'font-family="sans-serif" font-size="12">']
    if title:
        out.append(f'<text x="{pad}" y="16" font-weight="bold">{_esc(title)}</text>')
    for i, (lab, v, sh) in enumerate(rows):
        y = top + i * h
        x0, x1 = sorted((zero, zero + v * scale))
        color = "#0072B2" if v >= 0 else "#D55E00"
        out.append(f'<text x="{left - 6}" y="{y + 17}" text-anchor="end">{_esc(lab)}</text>')
        out.append(f'<rect x="{x0:.1f}" y="{y + 5}" width="{max(x1 - x0, 1):.1f}" height="{h - 10}" fill="{color}"/>')
        txt = value_text(v) + (f" ({pct(sh, False)})" if sh is not None else "")
        ink = UP if v >= 0 else DOWN_TEXT
        out.append(f'<text x="{left + span + 8:.1f}" y="{y + 17}" text-anchor="start" fill="{ink}">{_esc(txt)}</text>')
    out.append(f'<line x1="{zero:.1f}" y1="{top}" x2="{zero:.1f}" y2="{top + h * len(rows)}" stroke="#555"/>')
    out.append("</svg>")
    return "\n".join(out)


UP, DOWN, NEUTRAL = "#0072B2", "#D55E00", "#999999"  # Okabe-Ito blue / vermillion, and grey for totals
# Vermillion text on light chart backgrounds needs a darker shade to clear 4.5:1 contrast.
DOWN_TEXT = "#9A3F00"


def waterfall_svg(ws, world, wf, lang):
    """Base bar, one floating bar per contribution (blue up, vermillion down), current bar.

    For the main cross-dimension chart, step labels are signed shares of net change; absolute
    amounts are secondary in brackets. Totals keep absolute values.
    """
    t = T[lang]
    unit = wf.get("unit")
    share_labels = wf.get("kind") == "cross_dimension" or any(
        st.get("share_of_net") is not None for st in (wf.get("steps") or []))
    items = [(t["w_base"], wf["base"], "total", None)]
    for st in wf["steps"]:
        if st.get("label_key") is not None and st.get("dimension") is not None:
            lab = seg_label(ws, world, st["dimension"], st["label_key"], lang)
        elif st.get("residual"):
            n_rest = st.get("others") or 0
            lab = t["w_residual_n"].format(n=n_rest) if n_rest else t["w_residual"]
        else:
            lab = t["w_others"].format(n=st.get("others", 0))
        items.append((lab, st["value"], "step", st.get("share_of_net")))
    items.append((t["w_cur"], wf["current"], "total", None))
    W, H, top, bottom, left = 680, 300, 30, 60, 20
    level, tops = wf["base"], []
    for lab, v, kind, _share in items:
        if kind == "total":
            tops.append((0, v))
        else:
            tops.append((level, level + v))
            level += v
    # The axis always includes zero: a bar chart with a cut-off axis draws a 1.6x change as a 7x one.
    lo = min(0.0, *(min(a, b) for a, b in tops))
    hi = max(0.0, *(max(a, b) for a, b in tops))
    span = (hi - lo) or 1.0
    y = lambda v: top + (H - top - bottom) * (1 - (v - lo) / span)  # noqa: E731
    bw = (W - 2 * left) / len(items)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="sans-serif" font-size="12">',
           f'<text x="{left}" y="18" font-weight="bold">{_esc(t["waterfall_title"])}</text>']
    for i, ((lab, v, kind, share), (a, b)) in enumerate(zip(items, tops)):
        x = left + i * bw + bw * 0.15
        y0, y1 = sorted((y(a), y(b)))
        color = NEUTRAL if kind == "total" else (UP if v >= 0 else DOWN)
        out.append(f'<rect x="{x:.1f}" y="{y0:.1f}" width="{bw * 0.7:.1f}" height="{max(y1 - y0, 1):.1f}" fill="{color}"/>')
        if kind == "total":
            txt = fmt(v, unit)
        elif share_labels and share is not None and isinstance(share, (int, float)) and math.isfinite(float(share)) \
                and isinstance(v, (int, float)) and math.isfinite(float(v)):
            # Main label = signed share of net change; absolute amount secondary.
            txt = f"{_m(f'{share:+.0%}')} ({fmt(v, unit, True)})"
        elif share_labels:
            txt = "—"
        else:
            txt = fmt(v, unit, True)
        ink = "#1f2328" if kind == "total" else (UP if v >= 0 else DOWN_TEXT)
        out.append(f'<text x="{x + bw * 0.35:.1f}" y="{y0 - 4:.1f}" text-anchor="middle" fill="{ink}">{_esc(txt)}</text>')
        out.append(f'<text x="{x + bw * 0.35:.1f}" y="{H - bottom + 16}" text-anchor="middle" fill="#1f2328">{_esc(lab)}</text>')
    out.append(f'<line x1="{left}" y1="{y(0):.1f}" x2="{W - left}" y2="{y(0):.1f}" stroke="#555"/>')
    out.append(f'<text x="{left - 4}" y="{y(0) + 4:.1f}" text-anchor="end" fill="#424a53">0</text>')
    out.append("</svg>")
    return "\n".join(out)

def daily_svg(daily, lang, unit):
    """The two periods day by day: current solid blue, base dashed grey; each day's gap labelled with its sign."""
    t = T[lang]
    cur = [x["value"] for x in daily["current"]]
    base = [x["value"] for x in daily["base"]]
    vals = [v for v in cur + base if v is not None]
    if not vals:
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10"></svg>'
    W, H, top, bottom, left = 680, 276, 30, 66, 60
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    n = len(cur)
    x = lambda i: left + (W - left - 20) * (i / max(n - 1, 1))  # noqa: E731
    y = lambda v: top + (H - top - bottom) * (1 - (v - lo) / span)  # noqa: E731

    def path(vs):
        pts = [f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(vs) if v is not None]
        return " ".join(pts)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="sans-serif" font-size="12">',
           f'<text x="10" y="18" font-weight="bold">{_esc(t["daily_title"])}</text>',
           f'<polyline points="{path(base)}" fill="none" stroke="{NEUTRAL}" stroke-width="2" stroke-dasharray="5,4"/>',
           f'<polyline points="{path(cur)}" fill="none" stroke="{UP}" stroke-width="2.5"/>']
    ex = set(daily.get("excluded_days") or [])
    # A date label needs about 55 px and a signed value about 70 px. Beyond that many days, every Nth date is
    # labelled and only the largest rise and the largest fall carry a value; the rest stay readable as points.
    step_px = (W - left - 20) / max(n - 1, 1)
    date_every = max(1, math.ceil(55 / step_px))
    gaps = {i: c - b for i, (c, b) in enumerate(zip(cur, base)) if c is not None and b is not None}
    if step_px >= 70 or len(gaps) <= 1:
        valued = set(gaps)
    else:
        valued = {max(gaps, key=gaps.get), min(gaps, key=gaps.get)}
        i, j = sorted(valued, key=lambda k: -abs(gaps[k]))[:2] if len(valued) == 2 else (None, None)
        if j is not None and abs(i - j) * step_px < 70:
            valued = {i}
    for i, g in gaps.items():
        day = daily["current"][i]["day"]
        out.append(f'<circle cx="{x(i):.1f}" cy="{y(cur[i]):.1f}" r="3" fill="{UP if g >= 0 else DOWN}"/>')
        if i in valued:
            out.append(f'<text x="{x(i):.1f}" y="{H - bottom + 46}" text-anchor="middle" fill="{UP if g >= 0 else DOWN_TEXT}">'
                       f'{_esc(fmt(g, unit, True))}</text>')
        if i % date_every == 0:
            grey = ' fill="#999"' if day in ex else ""
            out.append(f'<text x="{x(i):.1f}" y="{H - bottom + 30}" text-anchor="middle"{grey}>{_esc(day[5:])}</text>')
    out.append(f'<text x="{left - 6}" y="{y(hi) + 4:.1f}" text-anchor="end">{_esc(fmt(hi, unit))}</text>')
    out.append(f'<text x="{left - 6}" y="{y(lo) + 4:.1f}" text-anchor="end">{_esc(fmt(lo, unit))}</text>')
    out.append(f'<text x="{W - 200}" y="18" fill="{UP}">— {_esc(t["w_cur"])}</text>'
               f'<text x="{W - 110}" y="18" fill="#424a53">- - {_esc(t["w_base"])}</text>')
    out.append("</svg>")
    return "\n".join(out)


def _big_share(ws, cut):
    """True when a cut stopped although its top group carries at least the user's single-point share of all movement."""
    share = (cut.get("gate") or {}).get("top1_abs_share")
    return cut["decision"]["then"].get("action") == "stop" and cut.get("role") != "cross_check" \
        and share is not None and share >= param(ws, "single_point_min_share")


def _why_not_single(ws, cut, lang):
    """Which test the top group failed, as the stop.cut table applies them."""
    t, g = T[lang], cut.get("gate") or {}
    ex = g.get("top1_excess")
    if ex is None or ex < param(ws, "single_point_min_excess"):
        return t["why_in_step"].format(ex=pct(ex, False), need=pct(param(ws, "single_point_min_excess"), False))
    z = g.get("top1_abs_z")
    if z is None:
        return t["why_no_history"]
    zmin = param(ws, "segment_z_min_when_unusual" if g.get("context_unusual") else "segment_z_min")
    if z < zmin:
        return t["why_within_swing"].format(z=_m(f"{z:.2f}"), zmin=_m(f"{zmin:g}"))
    return t["why_other"]


def _dominance(ws, world, cut, lang):
    t = T[lang]
    r = cut["result"]
    if r["operator"] == "divisive" and r.get("larger_effect") in ("structure", "rate"):
        return t[f"larger_{r['larger_effect']}"]
    if "sides" in r["operator"] and r.get("larger_effect") in ("mix", "performance"):
        return t[f"larger_{r['larger_effect']}"]
    g = cut.get("gate") or {}
    if _big_share(ws, cut):
        why = cut["decision"]["then"].get("reason")
        kw = {"seg": seg_label(ws, world, cut["dimension"], r["top1_key"], lang),
              "share": pct(g["top1_abs_share"], False), "need": pct(param(ws, "single_point_min_share"), False)}
        if why == "whole_number_within_usual_range":
            z = g.get("top1_abs_z")
            swing = ""
            if param(ws, "drill_quiet_total_when_group_stands_out"):
                swing = t["swing_no_history"] if z is None else \
                    t["swing_within"].format(z=_m(f"{z:.2f}"), zmin=_m(f"{param(ws, 'group_stands_out_z'):g}"))
            return t["dom_big_quiet"].format(swing=swing, **kw)
        if why == "top_group_too_small":
            return t["dom_big_small"].format(**kw)
        return t["dom_big_other"].format(why=_why_not_single(ws, cut, lang), **kw)
    ex = g.get("top1_excess")
    if cut["decision"]["then"].get("action") == "drill" and ex is not None:
        return t["dom_concentrated"].format(seg=seg_label(ws, world, cut["dimension"], r["top1_key"], lang), p=pct(ex, False))
    return t["dom_spread"]


def _esc(x):
    return str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return out


def report_uses_new_route(ws) -> bool:
    """New-route wording: existing marker, or landing.json from the knowledge-archive landing."""
    root = Path(ws.root)
    return is_new_route(root) or (root / "landing.json").is_file()


def _quote_present(quote) -> bool:
    return isinstance(quote, str) and bool(quote.strip())


def _fold_label(value) -> str:
    """Align a written label by stripping spaces and folding case."""
    return value.strip().casefold() if isinstance(value, str) else ""


def _item_is_guess(item: dict) -> bool:
    """Guessed when origin is guessed or unconfirmed.

    A separately written source kind that is not inferred is not a guess
    just because origin is guessed. source_kind inferred is still a guess.
    No separately written source kind is still a guess.
    A missing quote on confirmed_with_quote is not treated as a guess.
    Case and surrounding spaces do not change the comparison.
    """
    if _fold_label(item.get("origin")) not in ("guessed", "unconfirmed"):
        return False
    kind = _fold_label(item.get("source_kind"))
    if kind and kind != "inferred":
        return False
    return True


def has_guessed_items(s: dict) -> bool:
    for item in s.get("sources_used") or []:
        if item.get("overridden_by_drill_down"):
            continue
        if _item_is_guess(item):
            return True
    return False


def _soften_footnotes(ws, s) -> bool:
    return report_uses_new_route(ws) and has_guessed_items(s)


def _fmt_recorded_values(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        return "; ".join(f"{k}={_fmt_recorded_values(v)}" for k, v in value.items())
    return str(value)


def _written_field(item: dict, key: str) -> str:
    raw = item.get(key)
    return raw.strip() if isinstance(raw, str) else ""


def _confirmed_without_quote_phrase(source_kind: str, status: str, lang: str) -> str:
    if lang == "zh":
        return f"来源标签：{source_kind}，状态：{status}，没有原话"
    return f"source label: {source_kind}, status: {status}, no quote"


def _quoted_written_source_phrase(source_kind: str, status: str, quote: str, lang: str) -> str:
    """Show the written source, optional status, and the saved quote."""
    if lang == "zh":
        if status:
            return f"来源标签：{source_kind}，状态：{status}，原话：{quote}"
        return f"来源标签：{source_kind}，原话：{quote}"
    if status:
        return f"source label: {source_kind}, status: {status}, quote: {quote}"
    return f"source label: {source_kind}, quote: {quote}"


def _origin_phrase(item: dict, lang: str) -> str:
    """Show the origin the record wrote. Do not rewrite it as a guess."""
    origin = _written_field(item, "origin")
    origin_key = origin.casefold()
    source_kind = _written_field(item, "source_kind")
    source_key = source_kind.casefold()
    status = _written_field(item, "status")
    quote = item.get("quote")
    guessed_origin = origin_key in ("guessed", "unconfirmed")
    if _quote_present(quote) and not guessed_origin and (
        origin_key in ("confirmed_with_quote", "user_confirmed")
        or source_key in ("user", "user_confirmed")
    ):
        q = quote.strip()
        return f"你确认过，AI 记录：{q}" if lang == "zh" else f"You confirmed this (recorded by AI): {q}"
    if not _quote_present(quote) and status == "confirmed" and source_key in ("user", "user_confirmed"):
        return _confirmed_without_quote_phrase(source_kind, status, lang)
    if guessed_origin and not _item_is_guess(item) and source_kind:
        if _quote_present(quote):
            return _quoted_written_source_phrase(source_kind, status, quote.strip(), lang)
        if status:
            return _confirmed_without_quote_phrase(source_kind, status, lang)
        return _recorded_label_phrase(source_kind, lang, missing="quote")
    if guessed_origin:
        return "AI 猜的" if lang == "zh" else "AI guess"
    if origin == "confirmed_with_quote":
        return "来源标签：confirmed_with_quote，没有原话" if lang == "zh" else "source label: confirmed_with_quote, no quote"
    if origin == "user_confirmed":
        return "来源标签：user_confirmed，没有原话" if lang == "zh" else "source label: user_confirmed, no quote"
    if origin == "question_stated":
        return "题目里写明的" if lang == "zh" else "Stated in the question"
    if origin == "drill_down":
        return "下钻条件，来自上一轮" if lang == "zh" else "Drill-down condition from the previous run"
    if not origin:
        return "来源未标注" if lang == "zh" else "Source not labelled"
    return f"来源标签：{origin}" if lang == "zh" else f"source label: {origin}"


def _source_item_text(item: dict, lang: str) -> str:
    kind = item.get("item_type")
    if kind == "scope":
        bits = []
        include = item.get("include") or {}
        exclude = item.get("exclude") or {}
        if include:
            bits.append(_fmt_recorded_values(include))
        if exclude:
            bits.append(("排除 " if lang == "zh" else "exclude ") + _fmt_recorded_values(exclude))
        name = item.get("id") or ""
        body = name
        if bits:
            body = f"{name} ({'; '.join(bits)})" if name else "; ".join(bits)
        label_ = "口径/范围" if lang == "zh" else "Scope"
        text = f"{label_} {body}".strip()
    else:
        dim = item.get("dimension") or ""
        vals = _fmt_recorded_values(item.get("values"))
        if kind == "drill_down" or item.get("origin") == "drill_down":
            label_ = "下钻条件" if lang == "zh" else "Drill-down"
        else:
            label_ = "筛选" if lang == "zh" else "Filter"
        text = f"{label_} {dim}={vals}".strip()
    phrase = _origin_phrase(item, lang)
    return f"{text}：{phrase}" if lang == "zh" else f"{text}: {phrase}"


def _load_jsonl(path: Path) -> tuple[list[dict], int]:
    """Read JSONL. Truncated JSON, plain text, and non-object JSON are skipped, not fatal."""
    if not path.is_file():
        return [], 0
    rows = []
    skipped = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        if not isinstance(row, dict):
            skipped += 1
            continue
        rows.append(row)
    return rows, skipped


def _knowledge_archive_rows(ws) -> tuple[list[dict], int, int]:
    """Compatible read of understanding records and knowledge/records.jsonl.

    Understanding rows are read as written. The report does not rewrite their status.
    Skip counts stay separate: understanding bad lines are not mixed into the
    knowledge-archive count.
    """
    rows = []
    skipped_knowledge = 0
    skipped_understanding = 0
    understanding_path = Path(ws.root) / "understanding.jsonl"
    if understanding_path.is_file() and understanding_path.stat().st_size > 0:
        loaded, skipped_understanding = _load_jsonl(understanding_path)
        for row in loaded:
            rows.append({"_kind": "understanding", **row})
    archive = Path(ws.root) / "knowledge" / "records.jsonl"
    if archive.is_file() and archive.stat().st_size > 0:
        loaded, skipped_knowledge = _load_jsonl(archive)
        superseded = {str(r.get("supersedes")) for r in loaded if r.get("supersedes")}
        for row in loaded:
            if str(row.get("id")) in superseded:
                continue
            if row.get("status") == "open":
                continue
            rows.append({"_kind": "knowledge", **row})
    return rows, skipped_knowledge, skipped_understanding


def _recorded_label_phrase(label: str, lang: str, missing: str | None = None) -> str:
    if lang == "zh":
        text = f"来源标签：{label}"
        if missing == "quote":
            text += "，没有原话"
        elif missing == "source":
            text += "，没有出处"
        return text
    text = f"source label: {label}"
    if missing == "quote":
        text += ", no quote"
    elif missing == "source":
        text += ", no source"
    return text


def _understanding_source_phrase(row: dict, lang: str) -> str:
    """Present the status or basis.type the understanding record wrote."""
    status = row.get("status")
    status_s = status.strip() if isinstance(status, str) else ""
    quote = row.get("quote")
    if status_s == "user_confirmed" and _quote_present(quote):
        q = str(quote).strip()
        return f"你确认过，AI 记录：{q}" if lang == "zh" else f"You confirmed this (recorded by AI): {q}"
    basis = row.get("basis") if isinstance(row.get("basis"), dict) else {}
    basis_type = str(basis.get("type") or "").strip()
    material = str(basis.get("material") or "").strip()
    where = str(basis.get("where") or basis.get("ref") or "").strip()
    if basis_type == "material" and (material or where):
        ref = " ".join(x for x in (material, where) if x)
        return f"材料/SQL 提取（出处：{ref}）" if lang == "zh" else f"Extracted from material/SQL (source: {ref})"
    if basis_type == "material":
        return _recorded_label_phrase("material", lang, missing="source")
    if status_s == "user_confirmed":
        return _recorded_label_phrase("user_confirmed", lang, missing="quote")
    if status_s == "inferred":
        return "数据推断（待确认）" if lang == "zh" else "Inferred from data (unconfirmed)"
    if status_s:
        return _recorded_label_phrase(status_s, lang)
    if basis_type:
        return _recorded_label_phrase(basis_type, lang)
    return "来源未标注" if lang == "zh" else "Source not labelled"


def _knowledge_source_phrase(row: dict, lang: str) -> str:
    """Present the recorded source label. Do not invent a tier the record did not name."""
    source = row.get("source") if isinstance(row.get("source"), dict) else {}
    raw = source.get("kind")
    kind = raw.strip() if isinstance(raw, str) else ""
    quote = source.get("quote")
    if kind == "user_confirmed" and _quote_present(quote):
        q = str(quote).strip()
        return f"你确认过，AI 记录：{q}" if lang == "zh" else f"You confirmed this (recorded by AI): {q}"
    if kind == "material":
        material = str(source.get("material") or source.get("ref") or "").strip()
        where = str(source.get("where") or "").strip()
        if material or where:
            ref = " ".join(x for x in (material, where) if x)
            return f"材料/SQL 提取（出处：{ref}）" if lang == "zh" else f"Extracted from material/SQL (source: {ref})"
        return _recorded_label_phrase("material", lang, missing="source")
    if kind == "data_inferred":
        return "数据推断（待确认）" if lang == "zh" else "Inferred from data (unconfirmed)"
    if kind == "user_confirmed":
        return _recorded_label_phrase("user_confirmed", lang, missing="quote")
    if kind in KNOWLEDGE_HISTORICAL_KINDS:
        label_ = SOURCE_KINDS[lang][kind]
        if kind == "user" and _quote_present(quote):
            q = str(quote).strip()
            return f"{label_}：{q}" if lang == "zh" else f"{label_}: {q}"
        ref = str(source.get("ref") or source.get("where") or source.get("material") or "").strip()
        if ref:
            return f"{label_}：{ref}" if lang == "zh" else f"{label_}: {ref}"
        return label_
    if not kind:
        return "来源未标注" if lang == "zh" else "Source not labelled"
    return f"来源标签：{kind}" if lang == "zh" else f"source label: {kind}"


def _skip_sentence(kind: str, skipped: int, lang: str) -> str:
    if kind == "understanding":
        if lang == "zh":
            return f"- 理解记录有 {skipped} 条坏记录已跳过。"
        noun = "record" if skipped == 1 else "records"
        return f"- {skipped} unreadable understanding {noun} skipped."
    if lang == "zh":
        return f"- 知识档案有 {skipped} 条坏记录已跳过。"
    noun = "record" if skipped == 1 else "records"
    return f"- {skipped} unreadable knowledge-archive {noun} skipped."


def _knowledge_lines(ws, lang: str) -> list[str]:
    out = []
    rows, skipped_knowledge, skipped_understanding = _knowledge_archive_rows(ws)
    for row in rows:
        content = str(row.get("content") or "").strip()
        if not content:
            continue
        if row.get("_kind") == "knowledge":
            phrase = _knowledge_source_phrase(row, lang)
        else:
            phrase = _understanding_source_phrase(row, lang)
        out.append(f"- {content}（{phrase}）" if lang == "zh" else f"- {content} ({phrase})")
    if skipped_understanding:
        out.append(_skip_sentence("understanding", skipped_understanding, lang))
    if skipped_knowledge:
        out.append(_skip_sentence("knowledge", skipped_knowledge, lang))
    return out


def new_route_opening_lines(ws, s, lang: str) -> list[str]:
    """Opening list of recorded scopes, filters, and knowledge. Reads record fields only."""
    if not report_uses_new_route(ws):
        return []
    sources = s.get("sources_used")
    used = []
    if isinstance(sources, list):
        used = [item for item in sources if not item.get("overridden_by_drill_down")]
    knowledge_lines = _knowledge_lines(ws, lang)
    if not used and not knowledge_lines:
        return []
    title = "这次用到的口径、范围和筛选" if lang == "zh" else "Definitions, scopes and filters used this time"
    lines = [f"## {title}", ""]
    for item in used:
        lines.append("- " + _source_item_text(item, lang))
    lines.extend(knowledge_lines)
    lines.append("")
    return lines


def _numbers_clause(numbers: dict | None, empty: bool, lang: str, unit) -> str:
    if empty:
        return "基期没有数据" if lang == "zh" else "The base period has no data"
    numbers = numbers or {}
    base, cur, change = numbers.get("total_base"), numbers.get("total_cur"), numbers.get("change")
    if lang == "zh":
        return f"基期 {fmt(base, unit)}，本期 {fmt(cur, unit)}，变化 {fmt(change, unit, True)}"
    return f"base {fmt(base, unit)}, current {fmt(cur, unit)}, change {fmt(change, unit, True)}"


def new_route_conclusion_lines(ws, s, lang: str) -> list[str]:
    if not report_uses_new_route(ws):
        return []
    recalc = s.get("recalc") if isinstance(s.get("recalc"), dict) else None
    if not recalc:
        return []
    unit = None
    metric = s.get("metric")
    if metric and metric in (ws.metrics or {}):
        unit = ws.metrics[metric].get("unit")
    if recalc.get("status") == "failed":
        zh = "没能复算，猜的项影响多大不知道。"
        en = "The second calculation could not be run, so how much the guessed items matter is unknown."
        return [zh if lang == "zh" else en]
    if recalc.get("changed") is True:
        with_txt = _numbers_clause(recalc.get("numbers_with"), bool(recalc.get("with_base_empty")), lang, unit)
        without_txt = _numbers_clause(recalc.get("numbers_without"), bool(recalc.get("without_base_empty")), lang, unit)
        if lang == "zh":
            return [f"按现在的设定：{with_txt}。去掉 AI 猜的项之后：{without_txt}。"]
        return [f"Under the current settings: {with_txt}. After dropping the AI-guessed items: {without_txt}."]
    return []


def _other_label(k: int, lang: str) -> str:
    return f"其他（合并 {k} 项）" if lang == "zh" else f"Other ({k} items merged)"


def _should_merge_tail(n: int, ws) -> bool:
    if n > DISPLAY_TAIL_ANY_CAP:
        return True
    return report_uses_new_route(ws) and n > DISPLAY_TAIL_NEW_ROUTE_CAP


def _contrib_key(result: dict) -> str:
    op = result.get("operator")
    if op == "additive":
        return "delta"
    if op == "divisive":
        return "total"
    if op and str(op).startswith("second_order_sides"):
        return "total"
    return "change"


def _sum_field(rows: list[dict], key: str):
    vals = [x.get(key) for x in rows if isinstance(x.get(key), (int, float))]
    if not vals:
        return None
    return math.fsum(vals)


def _merge_tail_segments(segments: list[dict], result: dict, lang: str) -> list[dict]:
    """Keep the largest movers; fold the rest. Ratio rates use pooled numerators, never a sum of rates."""
    key = _contrib_key(result)
    ranked = sorted(segments, key=lambda x: abs(x.get(key) or 0.0), reverse=True)
    kept, tail = ranked[:DISPLAY_TAIL_KEEP], ranked[DISPLAY_TAIL_KEEP:]
    if not tail:
        return list(segments)
    other = {"key": DISPLAY_OTHER_KEY, "_display_label": _other_label(len(tail), lang), "_merged_n": len(tail)}
    op = result.get("operator")
    if op == "additive":
        other["base"] = math.fsum(float(x.get("base") or 0) for x in tail)
        other["cur"] = math.fsum(float(x.get("cur") or 0) for x in tail)
        other["delta"] = other["cur"] - other["base"]
    elif op == "divisive":
        num_base = _sum_field(tail, "num_base")
        den_base = _sum_field(tail, "den_base")
        num_cur = _sum_field(tail, "num_cur")
        den_cur = _sum_field(tail, "den_cur")
        other["num_base"], other["den_base"] = num_base, den_base
        other["num_cur"], other["den_cur"] = num_cur, den_cur
        other["rate_base"] = (num_base / den_base) if num_base is not None and den_base else None
        other["rate_cur"] = (num_cur / den_cur) if num_cur is not None and den_cur else None
        total_den_base = _sum_field(segments, "den_base")
        total_den_cur = _sum_field(segments, "den_cur")
        other["weight_base"] = (den_base / total_den_base) if den_base is not None and total_den_base else None
        other["weight_cur"] = (den_cur / total_den_cur) if den_cur is not None and total_den_cur else None
        for field in ("structure", "rate", "interaction", "total"):
            other[field] = _sum_field(tail, field)
        if other.get("total") is None:
            other["total"] = _sum_field(tail, "contrib")
    else:
        for field in ("contrib_w1", "contrib_w2", "change", "total", "mix", "performance", "unmatched",
                      "structure", "rate", "interaction", "growth_a", "growth_b"):
            summed = _sum_field(tail, field)
            if summed is not None:
                other[field] = summed
        if other.get("change") is None and other.get("total") is not None:
            other["change"] = other["total"]
        if other.get("total") is None and other.get("change") is not None:
            other["total"] = other["change"]
    return kept + [other]


def display_segments(ws, cut, lang: str) -> list[dict]:
    result = cut.get("result") or {}
    segs = list(result.get("segments") or [])
    if _should_merge_tail(len(segs), ws):
        return _merge_tail_segments(segs, result, lang)
    return segs


def _seg_display_label(ws, world, dim, seg, lang) -> str:
    if seg.get("_display_label"):
        return seg["_display_label"]
    return seg_label(ws, world, dim, seg.get("key"), lang)


def _weight_text(weight) -> str:
    if weight is None or (isinstance(weight, float) and not math.isfinite(weight)):
        return "—"
    return f"{weight:.0%}"


def _cut_table(ws, world, cut, unit, lang):
    t, r = T[lang], cut["result"]
    op, d = r["operator"], cut["dimension"]
    segs = display_segments(ws, cut, lang)
    sl = lambda x: _seg_display_label(ws, world, d, x, lang)  # noqa: E731
    if op == "additive":
        # one number format per table: once any value reaches thousands, decimals are noise
        if unit not in ("ratio", "count") and any(abs(x[k]) >= 1000 for x in r["segments"] for k in ("base", "cur", "delta")):
            unit = "count"
        # share of all movement (|change| / sum of |change|): always 0..100%, the sign is in the change column
        tot = math.fsum(abs(x["delta"]) for x in r["segments"]) or None
        return _table([t["segment"], t["base"], t["cur"], t["delta"], t["share_abs"]],
                      [[sl(x), fmt(x["base"], unit), fmt(x["cur"], unit), fmt(x["delta"], unit, True),
                        pct(abs(x["delta"]) / tot if tot else None, False)] for x in segs])
    if op == "divisive":
        tot = math.fsum(abs(x["total"]) for x in r["segments"]) or None
        rows = []
        for x in segs:
            rows.append([
                sl(x),
                f'{fmt(x.get("rate_base"), unit)} ({_weight_text(x.get("weight_base"))})',
                f'{fmt(x.get("rate_cur"), unit)} ({_weight_text(x.get("weight_cur"))})',
                fmt(x.get("structure"), unit, True), fmt(x.get("rate"), unit, True), fmt(x.get("interaction"), unit, True),
                pct(abs(x["total"]) / tot if tot and x.get("total") is not None else None, False),
            ])
        return _table([t["segment"], t["base"], t["cur"], t["structure"], t["rate"], t["interaction"], t["share_abs"]], rows)
    if op == "second_order_sides":
        a, b = (seg_label(ws, world, cut["side_dimension"], v, lang) for v in cut["sides"])
        # Signed share of net change: same idea as share_abs, not the ambiguous "share of change" label.
        return _table([t["segment"], f"{a} %", f"{b} %", t["mix"], t["performance"], t["unmatched"], t["share_abs"]],
                      [[sl(x), pct(x.get("growth_a")), pct(x.get("growth_b")), pp(x.get("mix")), pp(x.get("performance")),
                        pp(x.get("unmatched")), pct(x.get("share"))]
                       for x in segs])
    if op == "second_order_sides_rate" or (op == "second_order_time" and _ratio_second_order(r)):
        show = lambda v: _delta_text(v, unit)  # noqa: E731
        head = [t["segment"], t["structure"], t["rate"], t["interaction"], t["delta"], t["share_abs"]]
        if op == "second_order_sides_rate":
            a, b = (seg_label(ws, world, cut["side_dimension"], v, lang) for v in cut["sides"])
            # Side names sit on the gap column; total is shown once.
            head = [t["segment"], t["structure"], t["rate"], t["interaction"], f"{a} − {b}", t["share_abs"]]
            return _table(head, [[sl(x), show(x.get("structure")), show(x.get("rate")),
                                  show(x.get("interaction")), show(x.get("total")), pct(x.get("share"))] for x in segs])
        return _table(head, [[sl(x), show(x.get("structure")), show(x.get("rate")), show(x.get("interaction")),
                              show(x.get("total")), pct(x.get("share"))] for x in segs])
    rows = []
    for x in segs:
        a, b = x.get("contrib_w1"), x.get("contrib_w2")
        change = x.get("change")
        rows.append([sl(x), pp(a) if a is not None else "", pp(b) if b is not None else "",
                     pp(change) if unit != "currency" or a is not None else fmt(change, unit, True), pct(x.get("share"))])
    return _table([t["segment"], "w1", "w2", t["delta"], t["share_abs"]], rows)


def _value_text(cut, unit):
    """The signed change of a segment, written the way the table beside the chart writes it."""
    r = cut["result"]
    if r["operator"] == "additive":
        if unit not in ("ratio", "count") and any(abs(x[k]) >= 1000 for x in r["segments"] for k in ("base", "cur", "delta")):
            unit = "count"
        return lambda v: fmt(v, unit, True)
    if r["operator"] == "divisive":
        return lambda v: fmt(v, unit, True)
    if r["operator"] == "second_order_sides_rate" or (r["operator"] == "second_order_time" and _ratio_second_order(r)):
        return lambda v: _delta_text(v, unit)
    return pp


def _cut_value(cut):
    r = cut["result"]
    return {"additive": "delta", "divisive": "total"}.get(r["operator"], "total" if r["operator"].startswith("second_order_sides") else "change")


def find_entry(ws, eid):
    return next((x for k in ("events", "mechanisms", "actions") for x in ws.world.get(k, []) if x["id"] == eid), {})


def source_text(entry, lang):
    src = entry.get("source") or {}
    raw = src.get("kind")
    # Unknown or non-core labels degrade to the raw tag; they never block the conclusion.
    kind = SOURCE_KINDS[lang].get(raw, raw or "")
    name = label(src["label"], lang) if src.get("label") else src.get("ref")
    return f"{kind} · {name}" if name else kind


def _cite_line(ws, c, lang, unit=None):
    t, p = T[lang], PUNCT[lang]
    entry = find_entry(ws, c["id"])
    when = f'{entry.get("start")}~{entry.get("end") or "…"} ' if c["kind"] == "event" else ""
    tag = t["mechanism"] if c["kind"] == "mechanism" else t["event"]
    if c.get("external"):
        tag = t[c["checks"]["status"]]
    status = t["status_confirmed"] if c["status"] == "confirmed" else t["status_proposed"]
    lines = [f'- **{tag}** `{c["id"]}`{p["colon"]}{when}{entry_text(entry, lang)}'
             f'{p["open"]}{t["source"]}{p["colon"]}{source_text(entry, lang)}{p["semi"]}{status}{p["close"]}']
    fl = _fit_line(c, ws, lang)
    if fl:
        lines.append(f"  - {fl}")
    if entry.get("refuted_by"):
        lines.append(f'  - {t["refuted_by"]}{p["colon"]}{label(entry["refuted_by"], lang)}')
    ck = c.get("checks") or {}
    if "slice" in ck:
        sz = ck["size"]
        size = t["size_text2"].format(e=fmt(sz["change_on_event_days"], unit, True), all=fmt(ck["slice"]["slice_delta"], unit, True),
                                      v=pct(sz["share_of_slice_change"], False), t=pct(sz["threshold"], False))
        if (sz["share_of_slice_change"] or 0) > 1:
            size += p["comma"] + t["size_note"]
        lines.append(f'  - {t["timing"]}{p["colon"]}{t["overlap"].format(n=ck["timing"]["overlap_days"])}')
        lines.append(f'  - {t["slice"]}{p["colon"]}{t["slice_text"].format(v=pct(ck["slice"]["share_of_change"], False), t=pct(ck["slice"]["threshold"], False))}')
        lines.append(f'  - {t["size"]}{p["colon"]}{size}')
        ev = ck.get("evidence")
        if ev:
            u = ev.get("unit") or ""
            lines.append(f'  - {t["evidence"]}{p["colon"]}{ev["source"]} {fmt(ev["mean_on_event_days"])}{u} {t["vs"]} {fmt(ev["mean_other_days"])}{u}')
        lines.append(f'  - {t["refute"]}')
    return lines


def _quality_items(s, lang, names=None):
    t, p = T[lang], PUNCT[lang]
    out = []
    names = set(s["quality"].get("failed", []) if names is None else names)
    for c in s["quality"].get("checks", []):
        if c["check"] not in names or c["status"] == "ok":
            continue
        name = c["check"]
        if name == "calendar_complete":
            v = p["comma"].join(c["missing"]["base"] + c["missing"]["current"])
        elif name == "key_unique":
            v = p["comma"].join(f"{x['source']} {x['duplicates']:,}/{x['rows']:,}" for x in c["duplicates"])
        elif name in ("daily_volume_steady", "daily_value_steady"):
            v = p["comma"].join(f"{x['day']} ×{x['ratio']:.2f}" for x in c["days"][:5])
        elif name == "no_single_row_dominates":
            v = p["comma"].join(f"{x['key']} {fmt(x['effect'], None, True)}" for x in c["rows"][:3])
        elif name == "row_ratio":
            v = p["comma"].join(f"{x['source']} {x['base_rows']:,.0f} → {x['current_rows']:,.0f}" for x in c["sources"])
            mon = [x["source"] for x in c["sources"] if x.get("monthly") and not x.get("whole_months")]
            if mon:
                v += p["semi"] + t["q_monthly"].format(src=p["comma"].join(mon))
        elif name == "dimension_values_stable":
            v = p["comma"].join(f"{x['dimension']}: {'/'.join(x['gone'])} → {'/'.join(x['new'])}" for x in c["dimensions"] if x["looks_renamed"])
        else:
            v = ""
        out.append(t.get(f"q_{name}", name).format(v=v))
    return p["semi"].join(out)


def _data_notes(s, lang) -> str:
    t, p = T[lang], PUNCT[lang]
    out = []
    for n in s.get("quality", {}).get("notes", []):
        d = dict(n)
        share_raw = d.get("share_of_change")
        for k in ("share", "base_share", "share_of_change"):
            if d.get(k) is not None:
                d["share" if k == "share_of_change" else k] = f"{d[k]:.1%}"
        if "share_constant" in d:
            d["pct"] = f"{d['share_constant']:.0%}"
        for k in ("min", "max"):
            if k in d:
                d[k] = f"{d[k]:.3g}"
        for k in ("current_sum", "base_sum", "change", "diff"):
            if k in d and isinstance(d[k], (int, float)):
                d[k] = fmt(d[k], None)
        key = f"note_{n['note']}"
        if n.get("note") == "top_rows_concentrated" and share_raw is not None and share_raw > 1:
            key = "note_top_rows_concentrated_over"
        out.append(t[key].format(**d))
    return p["semi"].join(out)


def _analysis_errors(s) -> list:
    """Cut failures that belong in the conclusion. Scan and residual failures have their own section."""
    return [e for e in s.get("errors") or [] if not e.get("outside_network") and not e.get("residual")]


def _cut_errors_notes(s, lang) -> str:
    """Generate data note text for cut errors when base is not empty."""
    t, p = T[lang], PUNCT[lang]
    errors = _analysis_errors(s)
    if not errors:
        return ""
    base_empty = any(c["check"] == "base_has_data" and not c["pass"] for c in s.get("checks", []))
    if base_empty:
        return ""
    items = []
    for e in errors:
        dim = e.get("dimension", "?")
        reason = _error_text(t, e.get("error", ""), lang)
        items.append(t["cut_error_item"].format(dim=dim, reason=reason))
    return p["semi"].join(items)


def _all_cuts_failed(s) -> bool:
    """Check if no cut succeeded (all dimensions failed)."""
    return bool(_analysis_errors(s)) and not s.get("cuts")


def _empty_windows_lead(s, lang, see: bool = False) -> str:
    """Lead line when base_has_data failed: name current, base, or both when empty."""
    t = T[lang]
    wins = {w.get("window") for w in (s.get("empty_windows") or [])}
    if not wins:
        # Fall back to parsing bilingual detail if empty_windows was not stored.
        detail = next((c.get("detail") or "" for c in s.get("checks") or []
                       if c.get("check") == "base_has_data" and not c.get("pass")), "")
        zh_half = detail.split(" / ", 1)[0]
        if ("本期" in zh_half or "current" in detail) and ("基期" in zh_half or "base (" in detail
                                                          or "base（" in detail):
            wins = {"current", "base"}
        elif "本期" in zh_half or "current (" in detail:
            wins = {"current"}
        else:
            wins = {"base"}
    has_cur, has_base = "current" in wins, "base" in wins
    if has_cur and has_base:
        return t["both_empty_see" if see else "both_empty"]
    if has_cur and not has_base:
        return t["current_empty_see" if see else "current_empty"]
    return t["base_empty_see" if see else "base_empty"]



def _fit_line(c, ws, lang):
    t = T[lang]
    k = c.get("explains")
    if not k:
        return None
    if k == "term_mismatch":
        acts = find_entry(ws, c["id"]).get("acts_on")
        return t["fit_term_mismatch"].format(acts=t.get(f"term_{acts}", acts), term=t["term_structure" if acts == "rate" else "term_rate"])
    return t[f"fit_{k}"]


def _stop_line(ws, cut, lang):
    """The sentence that says why a cut was not drilled into."""
    t = T[lang]
    why = cut["decision"]["then"].get("reason")
    if why == "whole_number_within_usual_range":
        return t["stop_quiet"]
    if why == "top_group_too_small":
        return t["stop_small"].format(n=f"{cut['gate'].get('top1_n') or 0:,.0f}", unit=cut["gate"].get("size_unit") or "rows",
                                      min=f"{param(ws, 'segment_min_n'):g}")
    return t["stop_not_single"] if _big_share(ws, cut) else t["spread"]


def visible_stop_line(ws, s, cut, lang):
    """Stop sentence to show. A named stock main drops the spread sentence that would contradict it.

    The stored decision is unchanged. A cut that is only spread still says so.
    """
    line = _stop_line(ws, cut, lang)
    if line == T[lang]["spread"] and _spread_cut_is_named(s, cut.get("dimension"), cut.get("filters")):
        return None
    return line


def _cut_verdict(ws, world, s, cut, lang):
    """What a person reads under a cut's table: where the analysis went next and what led. Left out of a blocked report."""
    t, p = T[lang], PUNCT[lang]
    act = cut["decision"]["then"].get("action")
    why = cut["decision"]["then"].get("reason")
    topname = f"**{seg_label(ws, world, cut['dimension'], cut['result']['top1_key'], lang)}**"
    if cut.get("role") == "cross_check":
        out = ["", t["cross_check"] + topname + p["comma"] + t["cross_ok" if cut.get("confirms") else "cross_no"]]
    elif act == "drill":
        # A general-change ruling and a single-point drill lead contradict each other.
        if (s.get("narrative") or {}).get("general_change"):
            out = []
        else:
            lead = t["drill_quiet"] if why == "single_point_inside_a_quiet_total" else \
                t["drill"] if s.get("vertical_mode", "drill") != "each" else t["single"]
            out = ["", lead + topname]
    else:
        line = visible_stop_line(ws, s, cut, lang)
        out = ["", line] if line else []
    # Three-gate general change and single-point dominance are different rules — do not cite both.
    if (s.get("narrative") or {}).get("general_change"):
        led = t["dom_general_change"]
    else:
        led = _dominance(ws, world, cut, lang)
        # A named spread cut already hid the spread stop sentence; do not put spread back here.
        if led == t["dom_spread"] and _spread_cut_is_named(s, cut.get("dimension"), cut.get("filters")):
            return out
    return out + ["", t["dominance"].format(t=led)]


def _combo_blobs(cut) -> list:
    blobs = []
    if isinstance(cut.get("landing"), dict):
        blobs.append(cut)
    nested = cut.get("combination")
    if isinstance(nested, dict):
        blobs.append(nested)
    blobs.extend(x for x in (cut.get("combinations") or []) if isinstance(x, dict))
    return blobs


def _spread_cut_is_named(s, dimension, filters) -> bool:
    """A spread ruling stays off the page once this cut has a named cause.

    A stored main or same-direction secondary landing counts. So does a main
    the narrative adopted after splitting exits or entrants off this same cut.
    """
    filters = dict(filters or {})
    for cut in s.get("cuts") or []:
        if cut.get("dimension") != dimension or dict(cut.get("filters") or {}) != filters:
            continue
        for blob in _combo_blobs(cut):
            if (blob.get("landing") or {}).get("from") in ("main", "secondary"):
                return True
    n = s.get("narrative") or {}
    if n.get("main") and not n.get("general_change"):
        for group in n.get("structural_groups") or []:
            if group.get("dimension") == dimension and dict(group.get("filters") or {}) == filters:
                return True
    return False


def conclusion_names_a_cause(ws, s) -> bool:
    """True when the conclusion already names a main or a same-direction secondary."""
    n = s.get("narrative") or {}
    if n.get("main") and not n.get("general_change"):
        return True
    for combo in shown_combinations(ws, s):
        if (combo.get("landing") or {}).get("from") in ("main", "secondary"):
            return True
    return False


def structural_group_lines(ws, s, lang, unit) -> list[str]:
    """One plain line per exit or entrant group the narrative recorded."""
    t, p, world = T[lang], PUNCT[lang], World(ws)
    lines = []
    for group in (s.get("narrative") or {}).get("structural_groups") or []:
        if not isinstance(group, dict):
            continue
        kind = {"exit": "structure_exit", "entrant": "structure_entrant"}.get(group.get("kind"))
        if kind is None:
            continue
        keys = [k for k in (group.get("keys") or []) if k is not None]
        shown = keys[:5]
        names = [seg_label(ws, world, group.get("dimension"), k, lang) for k in shown]
        items = p["comma"].join(names)
        count = group.get("count") or len(keys)
        if count > len(shown) and items:
            items += "等" if lang == "zh" else ", etc."
        lines.append(t[kind].format(
            n=count, items=items,
            delta=fmt(group.get("delta"), unit, True),
            pct=pct(group.get("share"), False)))
    return lines


def _ruled_out(ws, s, n, lang, unit):
    t, world = T[lang], World(ws)
    out = []
    for r in n.get("ruled_out", []):
        if r["kind"] == "market":
            out.append(t["ro_market"].format(v=fmt(r["expected_part"], unit, True)))
        elif r["kind"] == "record_cannot_explain":
            what = entry_text(find_entry(ws, r["id"]), lang).rstrip("。.")
            out.append(t["ro_record_mix" if r["why"] == "why_mix_matters" else "ro_record"].format(what=what))
        elif r["kind"] == "outside_event_not_proven":
            out.append(t["ro_event"].format(what=entry_text(find_entry(ws, r["id"]), lang).rstrip("。.")))
        elif r["kind"] == "cut_spread":
            if _spread_cut_is_named(s, r.get("dimension"), r.get("filters")):
                continue
            dim = label(ws.dimensions[r["dimension"]].get("label", r["dimension"]), lang)
            cut = next((c for c in s["cuts"] if c["dimension"] == r["dimension"] and c["filters"] == r["filters"]), None)
            if r["why"] == "whole_number_within_usual_range":
                out.append(t["ro_quiet"])
            elif cut is not None and _big_share(ws, cut):
                out.append(t["ro_cut_big"].format(dim=dim, share=pct(cut["gate"]["top1_abs_share"], False)))
            else:
                out.append(t["ro_cut"].format(dim=dim))
    return list(dict.fromkeys(out))


def leaf_slot(s):
    leaves = [x for x in s["slots"] if x.get("leaf", True)]
    return leaves[0] if leaves else None


def _no_owner_line(ws, world, s, unit, lang):
    """No action is recorded: name the slices that carry the movement and say plainly that nobody owns them yet."""
    t = T[lang]
    items = []
    for slot in [x for x in s["slots"] if x.get("leaf", True)][:2]:
        cut = s["cuts"][slot["cut"]]
        seg = next((x for x in cut["result"]["segments"] if x["key"] == slot["value"]), None)
        change = f" {_value_text(cut, unit)(seg[_cut_value(cut)])}" if seg else ""
        items.append(f"{slot_label(ws, world, slot, lang)}{change}")
    if not items:
        return _no_owner_stop(ws, world, s, unit, lang)
    return t["no_owner"].format(items=PUNCT[lang]["semi"].join(items))


def _no_owner_stop(ws, world, s, unit, lang):
    """The run stopped at the first cut, so no slice was drilled: name the cut's largest movers, never an owner.

    When explanation-cell judgment says general change, do not present those movers as a main problem.
    """
    t = T[lang]
    cut = s["cuts"][0] if s["cuts"] else None
    if cut is None or s["order"] != "first" or cut["decision"]["then"].get("action") != "stop" \
            or cut["decision"]["then"].get("reason") == "top_group_too_small":
        return t["no_action"]
    dl = label(ws.dimensions[cut["dimension"]].get("label", cut["dimension"]), lang)
    quiet = cut["decision"]["then"].get("reason") == "whole_number_within_usual_range"
    lead = t["stop_first_quiet" if quiet else "stop_first_other"].format(dim=dl)
    if (s.get("narrative") or {}).get("general_change"):
        return t["no_owner_general"].format(lead=lead)
    vf, show = _cut_value(cut), _value_text(cut, unit)
    movers = [x for x in sorted(cut["result"]["segments"], key=lambda x: -abs(x[vf])) if x[vf]][:2]
    if not movers:
        return t["no_action"]
    items = [f"{slot_label(ws, world, {'path': [], 'dimension': cut['dimension'], 'value': x['key']}, lang)} {show(x[vf])}" for x in movers]
    return t["no_owner_quiet"].format(lead=lead, items=PUNCT[lang]["semi"].join(items))


def _check_label(t, name: str, failed: bool = False) -> str:
    """Neutral appendix label by default; failure wording when listing a failed check."""
    if failed:
        return t.get(f"check_{name}_fail", t.get(f"check_{name}", name))
    return t.get(f"check_{name}", name)


def _check_status(t, c, hard_block: bool) -> str:
    """Pass / fail / skipped wording; data and evidence tiers say they do not block when not hard-blocked."""
    if c.get("status") == "skipped":
        return t["skipped"]
    if c["pass"]:
        return t["pass"]
    if not hard_block and c.get("tier") == "data":
        return t["fail_data"]
    if not hard_block and c.get("tier") == "evidence":
        return t["fail_evidence"]
    return t["fail"]


def _bilingual_half(detail: str, lang: str) -> str:
    """Pick the zh or en half of a 'zh / en' detail stored by step_checks."""
    if not detail:
        return ""
    if " / " in detail:
        zh_half, en_half = detail.split(" / ", 1)
        return zh_half if lang == "zh" else en_half
    return detail


def _error_text(t, err: str, lang: str = "en") -> str:
    """Localise check.detail strings that the engine stores in English (or bilingual zh / en)."""
    if not err:
        return ""
    err = _bilingual_half(err, lang)
    m = re.match(r"current has (\d+) days, base has (\d+)", err)
    if m:
        return t["err_windows_days"].format(cur=m.group(1), base=m.group(2))
    out = err
    for en, loc in (
        ("base total is zero; growth is undefined", t["err_base_total_zero"]),
        ("total denominator is zero in one period; the rate is undefined", t["err_den_zero_period"]),
        ("Data in doubt", t["err_data_in_doubt"]),
        ("data in doubt", t["err_data_in_doubt"]),
    ):
        out = out.replace(en, loc)
    for name in ("calendar_complete", "key_unique", "row_ratio", "daily_volume_steady",
                 "daily_value_steady", "no_single_row_dominates", "dimension_values_stable"):
        label = t.get(f"dq_{name}")
        if label:
            out = re.sub(rf"\b{name}\b", label, out)
    return out


def _dq_name(t, name: str) -> str:
    return t.get(f"dq_{name}", name)


def _decision_text(d, lang: str = "en") -> str:
    t = T[lang]
    parts = []
    for k, v in d["then"].items():
        key = t.get(f"dec_{k}", k)
        val = t.get(f"dec_{v}", v)
        parts.append(f"{key}={val}")
    return ", ".join(parts)


def _blocked_items(s, lang):
    """One line per failed check, in plain words where the run can say them."""
    t = T[lang]
    out = []
    for c in s["checks"]:
        if c["pass"]:
            continue
        name = _check_label(t, c["check"], failed=True)
        if c["check"] == "data_quality" and s.get("quality", {}).get("suspect"):
            detail = _quality_items(s, lang)
        elif c["check"] == "ratios_within_bounds":
            # Plain-language blocking sentence in the report language; keep the numeric detail after it.
            detail = t["ratios_within_bounds_block"] + ((" " + c["detail"]) if c.get("detail") else "")
        else:
            detail = _error_text(t, c.get("detail") or "", lang)
        out.append(f"- {name}: {detail}" if detail else f"- {name}")
    return out


def _not_checked(ws, s, lang):
    """What this report did not look at, from facts the run holds (see quality.scope_facts). Nothing is guessed."""
    t, p = T[lang], PUNCT[lang]
    soften = _soften_footnotes(ws, s)
    f = quality.scope_facts(ws, s)
    dim = lambda d: (lambda lab: f"{lab} (`{d}`)" if lab != d else f"`{d}`")(label(ws.dimensions[d].get("label", d), lang))  # noqa: E731
    items = [t[f"agg_{x['agg']}"].format(column=x["column"], source=x["source"]) + " (" + t["dated_by"].format(date=x["date"]) + ")"
             for x in f["measures"]]
    L = [t["nc_used"].format(items=p["semi"].join(items)), t["nc_as_is"]]
    # "No cut was made" only when there is truly no breakdown (no dimension cut and no formula/other table).
    has_other_breakdown = bool(s.get("horizontal") or s.get("tree") or s.get("pvm") or s.get("growth_accounting"))
    if f["cut"]:
        L.append(t["nc_cut"].format(cut=p["comma"].join(map(dim, f["cut"]))))
    elif not has_other_breakdown:
        L.append(t["nc_no_cut"])
    if f["not_cut"]:
        L.append(t["nc_not_cut"].format(rest=p["comma"].join(map(dim, f["not_cut"]))))
    if f["removed"]:
        parts = []
        for r in f["removed"]:
            for col, vals in r["rule"].items():
                w = r["windows"]
                parts.append(t["nc_removed_item"].format(
                    source=r["source"], column=col, values=p["comma"].join(f"`{v}`" for v in vals),
                    c=w.get("current", {}).get("removed", 0), cr=w.get("current", {}).get("rows", 0),
                    b=w.get("base", {}).get("removed", 0), br=w.get("base", {}).get("rows", 0)))
        L.append(t["nc_removed"].format(items=p["semi"].join(parts)))
    else:
        L.append(t["nc_no_rule"])
    if f["copies_matter"]:
        L.append(t["nc_copies_" + {"once": "once", "every_row": "every_row", "unknown": "unknown"}.get(f["copies_answer"], "none")])
    if f["cut"]:
        blank = [x for x in f["blank"] if x["current"]["blank"] or x["base"]["blank"]]
        sh = lambda b, n: f"{b / n:.1%}" if n else "—"  # noqa: E731
        if blank:
            L.append(t["nc_blank"].format(items=p["semi"].join(t["nc_blank_item"].format(
                column=x["column"], b=x["current"]["blank"], n=x["current"]["rows"], share=sh(x["current"]["blank"], x["current"]["rows"]),
                bb=x["base"]["blank"], bn=x["base"]["rows"], bshare=sh(x["base"]["blank"], x["base"]["rows"])) for x in blank)))
        else:
            L.append(t["nc_no_blank"].format(dims=p["comma"].join(f"`{x['column']}`" for x in f["blank"])))
    event_key = "nc_events_looked" if soften else "nc_events"
    no_event_key = "nc_no_event_looked" if soften else "nc_no_event"
    L.append(t[event_key].format(ids=p["comma"].join(f"`{i}`" for i in f["external"])) if f["external"] else t[no_event_key])
    if not f["market_compared"]:
        L.append(t["nc_no_market"])
    failed = f["checks"]["failed"]
    failed_labels = [_check_label(t, n, failed=True) for n in failed]
    if failed_labels:
        # Non-blocked reports: data-tier misses are flags, not hard failures.
        key = "nc_failed" if s.get("blocked") else "nc_flagged"
        failed_bit = t[key].format(names=p["comma"].join(failed_labels))
    else:
        failed_bit = t["nc_none_failed"]
    L.append(t["nc_checks"].format(ran=f["checks"]["ran"], notes=f["notes"], failed=failed_bit))
    dq = f["quality"]["warned"] + [x for x in f["quality"]["failed"] if x not in f["quality"]["warned"]]
    if dq:
        L.append(t["nc_dq_warned"].format(names=p["comma"].join(_dq_name(t, n) for n in dq)))
    return [f"## {t['notchecked']}", "", *[f"- {x}" for x in L], ""]


def _route_sections(ws, s, lang, unit) -> list:
    """Explored runs: coverage, outside-network scan, alternative, residual. Absent on legacy runs."""
    if "outside_network" not in s and "network_coverage" not in s:
        return []
    t, p = T[lang], PUNCT[lang]
    soften = _soften_footnotes(ws, s)
    L: list[str] = []
    cov = s.get("network_coverage") or {}
    L += [f"## {t['net_coverage']}", ""]
    order = cov.get("family_order") or []
    L.append(t["cov_order"].format(
        source=cov.get("family_order_source") or t["cov_none"],
        order=p["comma"].join(order) if order else t["cov_none"]))
    dims = cov.get("in_network_dimensions") or []
    drilled = cov.get("drilled") or []
    L.append(t["cov_dims"].format(dims=p["comma"].join(f"`{d}`" for d in dims) if dims else t["cov_none"]))
    L.append(t["cov_drilled"].format(drilled=p["comma"].join(f"`{d}`" for d in drilled) if drilled else t["cov_none"]))
    L.append(t["cov_share"].format(share=pct(cov.get("in_network_share"), False)))
    L.append("")

    block = s.get("outside_network") or {"status": "error"}
    L += [f"## {t['outside_section']}", ""]
    status = block.get("status")
    if status == "error":
        L.append(t["out_error"])
    elif status == "all_skipped":
        L.append(t["out_all_skipped"])
    elif status == "partial":
        L.append(t["out_partial_looked" if soften else "out_partial"])
    elif not block.get("columns"):
        L.append(t["out_none"])
    else:
        L.append(t["out_ok_looked" if soften else "out_ok"])
    for col in block.get("top") or []:
        surprise = col.get("surprise")
        sur = "—" if surprise is None else f"{float(surprise):.3f}"
        L.append("- " + t["out_line"].format(
            dim=col.get("dimension"), key=col.get("top1_key"),
            share=pct(col.get("share_of_change"), False), surprise=sur, label=t["outside_unverified"]))
    for sk in block.get("skipped") or []:
        L.append("- " + t["out_skipped"].format(dim=sk.get("dimension"), reason=sk.get("reason")))
    L.append("")

    alt = s.get("alternative") or {}
    L += [f"## {t['alternative']}", ""]
    if alt.get("dimension"):
        surprise = alt.get("surprise")
        sur = "—" if surprise is None else f"{float(surprise):.3f}"
        L.append(t["alt_line"].format(
            dim=alt.get("dimension"), key=alt.get("top1_key"),
            share=pct(alt.get("share_of_change"), False), surprise=sur, label=t["outside_unverified"]))
    else:
        L.append(t["alt_none"])
    if alt.get("revise_card_suggested"):
        L.append(t["res_revise"])
    L.append("")

    res = s.get("residual") or {}
    L += [f"## {t['residual']}", ""]
    if res.get("status") in ("unsupported", "error") or res.get("sets") and all(
            (res["sets"].get(n) or {}).get("value") is None for n in "ABCDE"):
        L.append(t["res_unsupported"] if res.get("status") != "error" else t["out_error"])
    else:
        L.append(t["res_intro"])
        for name in "ABCDE":
            item = (res.get("sets") or {}).get(name) or {}
            line = t["res_line"].format(name=name, value=fmt(item.get("value"), unit, True),
                                        share=pct(item.get("share"), False))
            if name == "D":
                line = f"{line} {t['outside_unverified']}"
            L.append(f"- {line}")
        if res.get("d_standalone") is not None:
            L.append(t["res_stand"].format(value=fmt(res.get("d_standalone"), unit, True), label=t["outside_unverified"]))
        if res.get("unstable"):
            L.append(t["res_unstable"])
        if res.get("revise_card_suggested"):
            L.append(t["res_revise"])
    L.append("")

    earlier = s.get("earlier_findings") or []
    if earlier:
        L += [f"## {t['earlier_findings']}", ""]
        for item in earlier:
            text = label(item.get("observation") or item.get("claim"), lang)
            L.append("- " + t["earlier_findings_line"].format(run=item.get("run_id", "?"), text=text))
        L.append("")
    return L


def render(ws, s, lang="zh", out_dir: Path | None = None) -> str:
    t, world, m = T[lang], World(ws), s["metric"]
    unit = ws.metrics[m].get("unit")
    mlab = label(ws.metrics[m].get("label", m), lang)
    q = s["qualify"]
    title = label(s["config"].get("question"), lang) if s["config"].get("question") else f"{mlab} {s['current'][0]}~{s['current'][1]}"
    L = [f"# {title}", ""]
    L += new_route_opening_lines(ws, s, lang)
    # Hard block comes only from engine math/definition checks recorded on the run.
    # Source-label enums, unknown metadata tags, and archive parse skips never set this.
    hard_block = bool(s.get("blocked"))
    base_empty = any(c["check"] == "base_has_data" and not c["pass"] for c in s.get("checks", []))
    # Treat empty base like a blocked report for findings (no numbers/causes), but do not show the blocked banner.
    blocked = hard_block or base_empty
    if hard_block:
        L += [t["blocked"], *_blocked_items(s, lang), ""]

    p = PUNCT[lang]
    L += [f"## {t['conclusion']}", ""]
    data_suspect = s.get("data_suspect", False)
    quality_suspect = s.get("quality", {}).get("suspect")
    # Empty base outranks auto per_day on the first line: nothing to compare.
    auto_per_day = next((n for n in s.get("notes", []) if isinstance(n, dict) and "per_day" in n
                         and str(n.get("per_day", "")).startswith("automatic")), None)
    if base_empty and not hard_block:
        L += [_empty_windows_lead(s, lang), ""]
        if quality_suspect:
            # Keep the data-quality sentence that used to appear when base_has_data still
            # passed (e.g. monthly source vs weekly window). Replace the row-count arrow so
            # this paragraph is not mistaken for a headline change line (→ / rose / fell).
            qi = _quality_items(s, lang).replace(" → ", " / ")
            L += [t["suspect"].format(items=qi), ""]
    elif auto_per_day and not hard_block:
        n_cur, n_base = (s.get("window_days") or [0, 0])[:2]
        L += [t["per_day_auto"].format(cur=n_cur, base=n_base), ""]
    if data_suspect and not hard_block and not base_empty:
        failed_data = [c for c in s["checks"] if not c["pass"] and c.get("tier") == "data"]
        # Plain-language names only; do not dump English check details into the zh report.
        items = PUNCT[lang]["semi"].join(
            _check_label(t, c["check"], failed=True) for c in failed_data
        ) or t.get("check_data_quality", "data")
        if quality_suspect:
            # One "数据存疑" paragraph only: fold quality items into the same line.
            items = PUNCT[lang]["semi"].join(x for x in [_quality_items(s, lang), items] if x)
            L += [t["suspect"].format(items=items), ""]
        else:
            L += [t["data_tier_failed"].format(items=items), ""]
    elif quality_suspect and not base_empty:
        L += [t["suspect"].format(items=_quality_items(s, lang)), ""]
    warn = [n for n in s.get("quality", {}).get("warned", [])
            if next((c for c in s["quality"]["checks"] if c["check"] == n), {}).get("status") == "fail"]
    if warn:
        L += [t["quality_warn_blocked" if hard_block else "quality_warn"].format(items=_quality_items(s, lang, warn)), ""]
    notes = _data_notes(s, lang)
    if notes:
        L += [t["data_note_blocked" if hard_block else "data_note"].format(items=notes), ""]
    cut_error_notes = _cut_errors_notes(s, lang)
    if cut_error_notes and not hard_block and not base_empty:
        L += [t["cut_errors_note"].format(items=cut_error_notes), ""]
    if hard_block:
        L += [t["blocked_head"], ""]
    period = f"{s['current'][0]}~{s['current'][1]} {t['vs']} {s['base'][0]}~{s['base'][1]}"
    first_cut = s["cuts"][0] if s["cuts"] and not blocked else None
    first = first_cut["result"] if first_cut else None
    if s.get("order") == "second_time" and first and first.get("previous_window"):
        pw = first["previous_window"]
        period = f"{period}{p['semi']}{t['prev_period'].format(a=pw[0], b=pw[1])}"
    head = f"**{mlab}**{p['open']}{period}{p['close']}"
    n = {} if blocked else (s.get("narrative") or {})
    mark = t["in_doubt_mark"] if (data_suspect or quality_suspect) and not hard_block else ""
    ratio = ws.metrics[m].get("kind") == "ratio"
    d_all = q["total_cur"] - q["total_base"]
    if not base_empty:
        if s["order"] == "second_sides" and first and first_cut.get("reach") != "outside_network":
            a, b = (seg_label(ws, world, s["cuts"][0]["side_dimension"], v, lang) for v in s["cuts"][0]["sides"])
            if ratio:
                # Ratio side gaps are metric units: pp only when unit=ratio; otherwise _delta_text.
                if unit == "ratio":
                    ga, gb, gap = pct(first["growth_a"]), pct(first["growth_b"]), pp(first["gap"])
                else:
                    ga = _delta_text(first["growth_a"], unit)
                    gb = _delta_text(first["growth_b"], unit)
                    gap = _delta_text(first["gap"], unit)
            else:
                ga, gb, gap = pct(first["growth_a"]), pct(first["growth_b"]), pp(first["gap"])
            L.append(head + p["colon"] + t["gap_a_b"].format(
                a=a, b=b, ga=ga, gb=gb, gap=gap, cmp=_cmp_label(t, s)) + mark)
        else:
            L.append(_headline(t, p, mlab, period, unit, ratio, q["total_base"], q["total_cur"]) + mark)
    if not blocked and first and first_cut.get("reach") != "outside_network" and first.get("larger_effect") in ("structure", "rate", "mix", "performance"):
        L += ["", t[f"larger_{first['larger_effect']}"] + mark]
    top = None if blocked else leaf_slot(s)
    if top is not None and s["cuts"][top["cut"]].get("reach") == "outside_network":
        # The headline names only what the network claimed. Outside numbers stay in their own section.
        top = None
    # Narrative may refuse a leaf that failed the three-gate explanation-cell judgment.
    if n.get("general_change") or not n.get("main"):
        top = None
    # Cite the P2 accounting sentence (built with the main waterfall); do not re-judge members here.
    sent = n.get("decomposition_sentence") or {}
    sent_text = sent.get(lang) or sent.get("en") or sent.get("zh")
    # A "no cut / no breakdown" accounting line is wrong when a formula (or other) breakdown table exists.
    has_other_breakdown = bool(s.get("horizontal") or s.get("tree") or s.get("pvm") or s.get("growth_accounting"))
    if not blocked and sent_text and not (sent.get("no_cut") and has_other_breakdown):
        L += ["", sent_text]
        if n.get("residual_concentrated_note"):
            L.append(t["residual_concentrated_note"])
    if not blocked and n.get("general_change") and not conclusion_names_a_cause(ws, s):
        L += ["", t["general_change"]]
        dist = n.get("distribution") or []
        if dist:
            items = p["comma"].join(
                f"{seg_label(ws, world, (n.get('explanation') or {}).get('dimension') or (first_cut or {}).get('dimension'), d['key'], lang)}"
                f" {fmt(d['value'], unit, True)}" for d in dist if d.get("key") is not None)
            if items:
                L.append(t["general_change_dist"].format(items=items))
        res = n.get("residual") or {}
        if res:
            L.append(t["general_change_residual"].format(
                n=res.get("n_groups") or 0, v=fmt(res.get("value"), unit, True),
                p=pct(res.get("contribution"), False)))
        if n.get("offsets"):
            L.append(t["offsets"].format(items=p["comma"].join(
                f"{seg_label(ws, world, o['dimension'], o['key'], lang)} {fmt(o['value'], unit, True)}" for o in n["offsets"])))
    elif not blocked and n.get("main") and (top is None or top.get("merged_from")):
        # Finding that cleared the three gates without (or beyond) a drill leaf.
        mcell = n["main"]
        dim = mcell.get("dimension")
        if dim and dim not in (s.get("question_scope") or {}):
            segname = f"{label(ws.dimensions.get(dim, {}).get('label', dim), lang)}={seg_label(ws, world, dim, mcell['key'], lang)}"
            L += ["", t["main_rate"].format(seg=segname, v=fmt(mcell.get("value"), unit, True))]
    if top and not top.get("merged_from") and n.get("main"):
        cut = s["cuts"][top["cut"]]
        r = cut["result"]
        seg = next(x for x in r["segments"] if x["key"] == top["value"])
        val = seg[_cut_value(cut)]
        segname = slot_label(ws, world, top, lang)
        rest = n.get("rest")
        if r["operator"] == "additive" and rest:
            L += ["", t["main_amount"].format(seg=segname, v=fmt(val, unit, True), g=pct(rest["top_change"]))]
        elif r["operator"] in ("additive", "divisive"):
            L += ["", t["main_rate"].format(seg=segname, v=fmt(val, unit, True))]
        else:
            shown = _delta_text(val, unit) if ratio and r["operator"] != "second_order_sides" else pp(val)
            L += ["", t["main_abs"].format(seg=segname, v=shown, p=pct(r.get("top1_abs_share"), False))]
        if rest and rest.get("rest_usual_change") is not None:
            f_ = (lambda x: fmt(x, unit, True)) if rest["kind"] == "rate_difference" else pct
            L.append(t["rest_line"].format(r=f_(rest["rest_change"]), u=f_(rest["rest_usual_change"]),
                                           judge=t[{"as_usual": "rest_same", "better": "rest_better", "worse": "rest_worse"}
                                                   .get(rest["rest_verdict"], "rest_same")]))
        on = n.get("onset")
        if on and on.get("found"):
            L.append(t["onset_line"].format(d=on["start"]))
            for e in on.get("events", [])[:1]:
                gap = t["same_day"] if e["days_from_onset"] == 0 else t["days_after"].format(n=abs(e["days_from_onset"]))
                L.append(t["onset_event"].format(e=entry_text(find_entry(ws, e["event"]), lang).rstrip("。."), gap=gap))
        if n.get("recent_weeks"):
            rw = n["recent_weeks"]
            fw = (lambda x: fmt(x, unit, True)) if ratio else pct
            if rw[0].get("measure") == "weight":
                fs, what = (lambda x: pp(x)), t["weight_of"].format(seg=segname)
            else:
                fs, what = fw, (f"「{segname}」" if lang == "zh" else f"\"{segname}\"")
            L.append(t["recent_line"].format(
                whole=mlab, seg=what,
                items=p["comma"].join(f"{w['window'][0][5:]}~{w['window'][1][5:]} {fw(w['whole_change'])} / {fs(w['change'])}" for w in rw)))
        # No main/secondary boilerplate pairing — only independently passing cells.
        if n.get("offsets"):
            L.append(t["offsets"].format(items=p["comma"].join(
                f"{seg_label(ws, world, o['dimension'], o['key'], lang)} {fmt(o['value'], unit, True)}" for o in n["offsets"])))
        term = top.get("dominant_term")
        solid = [c for c in top["citations"] if c.get("explains", "change") == "change"
                 and (c["checks"]["status"] == "supported" if c.get("external") else c.get("status") == "confirmed")]
        solid.sort(key=lambda c: c["kind"] != "event")
        if quality_suspect or data_suspect:
            L.append("> " + t["data_suspect_slot"])
        elif solid:
            L.append(f"> **{t['you_may_not_know']}**{p['colon']}{entry_text(find_entry(ws, solid[0]['id']), lang)}")
        elif top.get("pending_confirmation"):
            for cid in top["pending_confirmation"][:2]:
                e = find_entry(ws, cid)
                src = e.get("source") or {}
                where = t["from_document"].format(ref=src.get("ref", "")) if src.get("kind") == "document" else \
                    t["from_system_record"].format(ref=src.get("ref", ""))
                L.append(f"> **{t['possible_cause']}**{p['colon']}{entry_text(e, lang)}{p['open']}{where}{p['close']}")
                if src.get("quote"):
                    L.append(f"> {t['quote_line'].format(q=src['quote'])}")
            L.append("> " + t["pending_line"])
        elif top["status"] == "gap":
            L.append("> " + t["gap_mix" if term == "structure" else "gap"].format(seg=segname))
            for c in top["citations"]:
                if c.get("explains") in ("cannot_explain_change", "why_mix_matters", "term_mismatch"):
                    L.append(f"> 「{entry_text(find_entry(ws, c['id']), lang).rstrip('。.')}」{_fit_line(c, ws, lang)}" if lang == "zh" else
                             f"> \"{entry_text(find_entry(ws, c['id']), lang).rstrip('。.')}\": {_fit_line(c, ws, lang)}")
        if cut.get("based_on_inferred"):
            L.append(t["definitions_unconfirmed"])
    skip_lines = skipped_source_lines(s, lang)
    if skip_lines:
        L += [""] + skip_lines
    if not blocked:
        L.extend(structural_group_lines(ws, s, lang, unit))
        for line in combination_conclusion_lines(ws, s, lang):
            L.append(line)
    extra = new_route_conclusion_lines(ws, s, lang)
    if extra:
        L += [""] + extra
    ro = [] if blocked else _ruled_out(ws, s, n, lang, unit)
    if ro:
        L += ["", t["ruled_out"].format(items=p["semi"].join(ro))]
    L.append("")

    L += [f"## {t['unusual']}", ""]
    if hard_block:
        L += [t["blocked_computed"], ""]
    elif base_empty:
        L += [_empty_windows_lead(s, lang, see=True), ""]
    if s["order"] != "first":
        L += [t["qualify_scope"].format(m=mlab), ""]
    v = (s.get("verdict_unusual") or {}).get("then", {}).get("verdict")
    z = q.get("robust_z")
    if z is None:
        L.append(t["flat_history"].format(n=q["history_n"]) if q.get("z_missing_reason") == "flat_history"
                 else t["short_history"].format(n=q.get("history_n", 0)))
    else:
        key = {"unusual_low": "unusual_low", "unusual_high": "unusual_high"}.get(v, "within")
        thr = ws.params.get("unusual_z_low" if key == "unusual_low" else "unusual_z", {}).get("value")
        L.append(t[key].format(n=q["history_n"], z=_m(f"{z:.2f}"), t=_m(str(thr))))
        if q.get("usual_range") and q.get("unusual_below") is not None:
            f_ = (lambda x: fmt(x, unit, True)) if ratio else pct
            key_ = "range_line_high_only" if q.get("unusual_below_clipped") else "range_line"
            L.append(t[key_].format(n=q["history_n"], lo=f_(q["usual_range"][0]), hi=f_(q["usual_range"][1]),
                                    below=f_(q["unusual_below"]), above=f_(q["unusual_above"])))
    rb = None if blocked else (n.get("rebound") if isinstance(n, dict) else None)
    if rb:
        L.append(t["rebound_line"].format(
            change=pct(rb["base_change"]),
            base=f"{rb['base_window'][0]}~{rb['base_window'][1]}"))
    lo_ = q.get("history_basis", {}).get("left_out_for_holidays") or []
    if lo_:
        L += ["", t["left_out"].format(n=len(lo_), items=p["comma"].join(f"{x['window'][0]}~{x['window'][1]}" for x in lo_))]
    if not blocked and q.get("own_part_usual") is not None:
        L += ["", t["market_usual"].format(mg=pct(q["market_growth"]), gap=pp(q["usual_gap"]), ep=fmt(q["expected_part"], unit, True),
                                           d=fmt(d_all, unit, True), op=fmt(q["own_part_usual"], unit, True),
                                           plain=fmt(q["own_part"], unit, True))]
    elif not blocked and q.get("market_growth") is not None:
        mv = (s.get("verdict_market") or {}).get("then", {}).get("verdict")
        d = q["total_cur"] - q["total_base"]
        L.append("")
        L.append(t["market_own2" if mv == "own" else "market_market2"].format(
            mg=pct(q["market_growth"]), mp=fmt(q["market_part"], unit, True), d=fmt(d, unit, True),
            op=fmt(q["own_part"], unit, True), os=pct(q["own_share"], False), ms=pct(q["market_share"], False)))
    qc = ws.project.get("quality") or {}
    if qc.get("closed_weekdays") and qc.get("status") == "proposed":
        names = WEEKDAY_NAMES[lang]
        ev = qc.get("evidence") or []
        note = p["comma"].join(t["closed_evidence"].format(e=x["empty_weeks"], w=x["weeks"], d=names[x["weekday"]]) for x in ev) \
            or t["closed_no_evidence"]
        L += ["", t["closed_inferred"].format(days=p["comma"].join(names[int(x)] for x in qc["closed_weekdays"]), note=note)]
    if q.get("holiday_misaligned"):
        items = p["comma"].join(f"{h.get('label_' + lang) or h['name']} {h['base_days']}→{h['current_days']}"
                                for h in q["calendar"]["holidays"] if h["difference"])
        L += ["", t["calendar"].format(items=items, cmp=_cmp_label(t, s))]
    L.append("")

    L += [f"## {t['breakdown']}", ""]
    if hard_block:
        L += [t["blocked_computed"], ""]
    elif base_empty:
        L += [_empty_windows_lead(s, lang, see=True), ""]
    start = len(L)
    for h in s["horizontal"]:
        ident = next(i for i in ws.model.get("identities", []) if i["id"] == h["identity"])
        formula = f"{label(ws.metrics[ident['left']].get('label'), lang)} = " + \
                  " × ".join(label(ws.metrics[f].get("label"), lang) for f in ident["factors"])
        L += [f"**{t['horizontal']}**{p['colon']}{formula}", ""]
        tot = math.fsum(abs(f["contribution"]) for f in h["factors"]) or None
        L += _table([t["factor"], t["base"], t["cur"], t["contribution"], t["share_abs"]],
                    [[label(ws.metrics[f["factor"]].get("label", f["factor"]), lang), fmt(f["base"], ws.metrics[f["factor"]].get("unit")),
                      fmt(f["cur"], ws.metrics[f["factor"]].get("unit")), fmt(f["contribution"], unit, True),
                      pct(abs(f["contribution"]) / tot if tot else None, False)] for f in h["factors"]])
        L.append("")
    for i, cut in enumerate(shown_cuts(ws, s)):
        dl = label(ws.dimensions[cut["dimension"]].get("label", cut["dimension"]), lang)
        scope = " / ".join(f"{label(ws.dimensions[k].get('label', k), lang)}={seg_label(ws, world, k, val, lang)}" for k, val in cut["filters"].items())
        L += [f"### {i + 1}. {dl}" + (f"{p['open']}{scope}{p['close']}" if scope else ""), ""]
        if cut.get("reach") == "outside_network":
            L += [t["outside_unverified"], ""]
        elif cut.get("based_on_inferred"):
            L += [t["definitions_unconfirmed"], ""]
        L += _cut_table(ws, world, cut, unit, lang)
        if not blocked:
            L += _cut_verdict(ws, world, s, cut, lang)
        if out_dir is not None:
            vf = _cut_value(cut)
            shown = display_segments(ws, cut, lang)
            tot_abs = math.fsum(abs(x.get(vf) or 0) for x in cut["result"]["segments"]) or None
            rows = [(_seg_display_label(ws, world, cut["dimension"], x, lang), x.get(vf) or 0,
                     abs(x.get(vf) or 0) / tot_abs if tot_abs else None)
                    for x in shown]
            charts = Path(out_dir) / "charts"
            charts.mkdir(parents=True, exist_ok=True)
            name = f"cut{i + 1}.{lang}.svg"
            (charts / name).write_text(bar_svg(rows, f"{dl}{p['open']}{t['bar_note']}{p['close']}", _value_text(cut, unit)),
                                       encoding="utf-8")
            L += ["", f"![{dl}](charts/{name})"]
        L.append("")
    tree = s.get("tree")
    if tree and len(tree["identities"]) > 1:
        L += [f"**{t['tree']}**{p['colon']}" + " × ".join(label(ws.metrics[f["factor"]].get("label", f["factor"]), lang)
                                                          for f in tree["leaves"]), ""]
        L += _table([t["factor"], t["base"], t["cur"], t["contribution"]],
                    [[label(ws.metrics[f["factor"]].get("label", f["factor"]), lang), fmt(f["base"], ws.metrics[f["factor"]].get("unit")),
                      fmt(f["cur"], ws.metrics[f["factor"]].get("unit")), fmt(f["contribution"], unit, True)] for f in tree["leaves"]])
        for x, sp in ({} if blocked else tree.get("ratio_splits", {})).items():
            L += ["", t["tree_split"].format(m=label(ws.metrics[x].get("label", x), lang),
                                             d=label(ws.dimensions[sp["dimension"]].get("label", sp["dimension"]), lang),
                                             s=fmt(sp["structure_total"], ws.metrics[x].get("unit"), True),
                                             r=fmt(sp["rate_total"], ws.metrics[x].get("unit"), True),
                                             lead=t[f"lead_{sp['larger_effect']}"])]
        L.append("")
    pv = s.get("pvm")
    if pv:
        dl = label(ws.dimensions[pv["dimension"]].get("label", pv["dimension"]), lang)
        L += [f"**{t['pvm']}**{p['open']}{dl}{p['close']}", ""]
        L += _table([t["pvm_term"], t["contribution"]],
                    [[t["pvm_volume"], fmt(pv["volume_total"], unit, True)], [t["pvm_mix"], fmt(pv["mix_total"], unit, True)],
                     [t["pvm_price"], fmt(pv["price_total"], unit, True)]] +
                    ([[t["pvm_new"], fmt(pv["new_total"], unit, True)]] if pv["new_total"] else []) +
                    ([[t["pvm_gone"], fmt(pv["gone_total"], unit, True)]] if pv["gone_total"] else []))
        top = next(x for x in pv["segments"] if x["key"] == pv["top_price_key"])
        if not blocked:
            L += ["", t["pvm_line"].format(lead=t[f"pvm_{pv['larger_effect']}"], q=pct(pv["quantity_growth"]),
                                           seg=seg_label(ws, world, pv["dimension"], top["key"], lang), v=fmt(top["price"], unit, True),
                                           p0=fmt(top.get("price_base"), unit), p1=fmt(top.get("price_cur"), unit))]
        L.append("")
    ga = s.get("growth_accounting")
    if ga:
        L += [f"**{t['ga']}**", ""]
        L += _table([t["ga_bucket"], t["contribution"], t["ga_customers"]],
                    [[t[f"ga_{k}"], fmt(ga["buckets"][k], unit, k != "retained"), f"{ga['customers'][k]:,}"]
                     for k in ("new", "resurrected", "expansion", "contraction", "churned", "retained")])
        L += ["", t["ga_line"].format(q=fmt(ga["quick_ratio"]), r=pct(ga["gross_retention"], False),
                                      o=fmt(ga["no_customer_delta"], unit, True)), ""]
    ch = s.get("charts") or {}
    if out_dir is not None and (ch.get("waterfall") or ch.get("daily")):
        cdir = Path(out_dir) / "charts"
        cdir.mkdir(parents=True, exist_ok=True)
        if ch.get("waterfall"):
            (cdir / f"waterfall.{lang}.svg").write_text(waterfall_svg(ws, world, ch["waterfall"], lang), encoding="utf-8")
            L += [f"![{t['waterfall_title']}](charts/waterfall.{lang}.svg)", ""]
        if ch.get("daily"):
            (cdir / f"daily.{lang}.svg").write_text(daily_svg(ch["daily"], lang, ws.metrics[m].get("unit")), encoding="utf-8")
            L += [f"![{t['daily_title']}](charts/daily.{lang}.svg)", ""]
        # Per-dimension charts are details only — not one-main-chart-per-dimension.
        details = ch.get("waterfall_details") or []
        if details:
            L += [f"**{t['waterfall_details_title']}**", ""]
            for i, detail in enumerate(details):
                name = f"waterfall_detail_{i}.{lang}.svg"
                (cdir / name).write_text(waterfall_svg(ws, world, detail, lang), encoding="utf-8")
                dim = detail.get("dimension") or "?"
                dlab = label(ws.dimensions.get(dim, {}).get("label", dim), lang) if dim in (ws.dimensions or {}) else dim
                L += [f"![{dlab}](charts/{name})", ""]
    elif not blocked and ch.get("waterfall_skip"):
        # Same wording as the accounting sentence — no invented distribution in the chart slot.
        skip_sent = ((s.get("narrative") or {}).get("decomposition_sentence") or {})
        skip_text = skip_sent.get(lang) or skip_sent.get("en") or skip_sent.get("zh")
        if skip_text:
            L += ["", f"**{t['waterfall_title']}**", "", skip_text, ""]

    if len(L) == start:
        reason = ""
        errs = _analysis_errors(s)
        if errs:
            def _err_dim(e):
                d = e.get("dimension") or "?"
                return label(ws.dimensions[d].get("label", d), lang) if d in ws.dimensions else d
            reason = (": " if lang == "en" else "：") + p["semi"].join(
                f"{_err_dim(e)}{p['colon']}{_error_text(t, e['error'], lang)}" for e in errs[:2])
        elif not ws.metric_dimensions(m):
            reason = t["no_breakdown_dims"]
        L += [t["no_breakdown"].format(reason=reason), ""]

    L += _route_sections(ws, s, lang, unit)

    L += [f"## {t['why']}", ""]
    # One entry per cause: a drill path is one cause seen at growing precision, so only its last step is listed.
    for slot in ([] if blocked else [x for x in s["slots"] if x.get("leaf", True)]):
        L += [f"**{slot_label(ws, world, slot, lang)}**", ""]
        if slot["status"] == "data_suspect":
            L.append("- " + t["data_suspect_slot"])
        elif slot["status"] == "gap":
            L.append("- " + t["gap_mix" if slot.get("dominant_term") == "structure" else "gap"].format(seg=slot_label(ws, world, slot, lang)))
        for c in slot["citations"]:
            L += _cite_line(ws, c, lang, unit)
        L.append("")
    all_cuts_failed = _all_cuts_failed(s)
    if hard_block:
        L += [t["blocked_why"], ""]
    elif base_empty:
        L += [_empty_windows_lead(s, lang, see=True), ""]
    elif all_cuts_failed:
        L += [t["all_cuts_failed_why"], ""]
        for e in _analysis_errors(s):
            dim = e.get("dimension", "?")
            reason = _error_text(t, e.get("error", ""), lang)
            L.append(f"- {t['cut_error_item'].format(dim=dim, reason=reason)}")
        L.append("")
    elif not s["slots"]:
        line = visible_stop_line(ws, s, s["cuts"][0], lang) if s["cuts"] else t["no_breakdown_why"]
        if line:
            L += [line, ""]

    L += _not_checked(ws, s, lang)

    L += [f"## {t['who']}", ""]
    acts = {a["id"]: a for a in ws.world.get("actions", [])}
    if hard_block:
        L.append(t["blocked_who"])
    elif base_empty:
        L.append(_empty_windows_lead(s, lang, see=True))
    elif all_cuts_failed:
        L.append(t["all_cuts_failed_who"])
    else:
        L += [f"- **{label(acts[a]['owner'], lang)}**{p['colon']}{label(acts[a]['action'], lang)}" for a in s["actions"]] or \
            [_no_owner_line(ws, world, s, unit, lang)]
    L.append("")

    if not blocked and (s["gaps"] or s["to_confirm"]):
        L += [f"## {t['confirm']}", ""]
        for g in s["gaps"]:
            slot = next(x for x in s["slots"] if x["id"] == g["slot"])
            L.append("- " + t["gap_mix" if g.get("dominant_term") == "structure" else "gap"].format(seg=slot_label(ws, world, slot, lang)))
        seen = set()
        for c in s["to_confirm"]:
            if c["id"] in seen:
                continue
            seen.add(c["id"])
            what = entry_text(find_entry(ws, c["id"]), lang)
            slot = next(x for x in s["slots"] if x["id"] == c["slot"])
            cite = next(x for x in slot["citations"] if x["id"] == c["id"])
            if cite.get("external"):
                L.append("- " + t["confirm_external"].format(what=what, st=t[cite["checks"]["status"]]))
            else:
                L.append("- " + t["confirm_proposed"].format(what=what))
        L.append("")

    cov = s["coverage"]
    L += [f"## {t['appendix']}", ""]
    if cov["slots"]:
        L += [t["coverage"].format(e=cov["explained"], n=cov["slots"], p=pct(cov["share"], False)), ""]
    L.append(f"- {t['definitions']}{p['colon']}" + p["comma"].join(f"{k} `{v}`" for k, v in s["definitions"].items() if v))
    L.append(f"- {t['decisions']}{p['colon']}" + p["semi"].join(
        f"`{d['table']}` row {d['row']} → {_decision_text(d, lang)}" for d in s["decisions"]))
    gate = [c for c in s["checks"] if c.get("tier") != "evidence"]
    evidence = [c for c in s["checks"] if c.get("tier") == "evidence"]
    L.append(f"- {t['checks']}{p['colon']}" + p["semi"].join(
        f"{_check_label(t, c['check'], failed=not c['pass'])} {_check_status(t, c, hard_block)}" for c in gate))
    if evidence:
        L.append(f"- {t['evidence_checks']}{p['colon']}" + p["semi"].join(
            f"{_check_label(t, c['check'], failed=not c['pass'])} {_check_status(t, c, hard_block)}" for c in evidence))
    from .card import append_card_footer, append_suggestion_match_footer
    append_card_footer(L, s.get("card"), lang)
    append_suggestion_match_footer(L, ws, lang)
    L.append("")
    return "\n".join(L)
