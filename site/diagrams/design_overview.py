"""设计总图（草稿）。运行：python3 design_overview.py → ../assets/design_overview.png

内容与标签来源：仓库 main@2f41397。
每个框的「有 / 部分 / 规划中」依据见 ../分类表草稿.md。
采集（认表建档）画在六步之前，与仓库「输入阶段无 P 编号，再进入 P0–P5」一致。
"""
from pathlib import Path
from style import *

OUT = Path(__file__).resolve().parent.parent / "assets" / "design_overview.png"
W, H = 1840, 1260
fig, ax = canvas(W, H)
PX = 100 / 72


def cw(f):
    return f * PX


ax.text(40, 1222, "设计总图（草稿）：先采集建档，再按六步分析，每一步有三类知识", fontsize=21, fontweight="bold", color=INK, va="center")
ax.text(40, 1188, "框的底纹表示仓库现状。依据：公开仓库 analyst-in-a-box main@2f41397（2026-12-01）。",
        fontsize=11, color=SUB, va="center")

# 7 列：采集 + P0–P5
X0, CW, GAP = 130, 216, 14
N = 7
XR = X0 + N * CW + (N - 1) * GAP  # 1756

# ---- 顶部：AI 借 skill 按这条线走 ----
status_box(ax, X0, 1090, XR - X0, 58, "有", rounding=8)
ax.text(X0 + 16, 1119, "AI 借 skill 按这条线走", fontsize=15, fontweight="bold", color=INK, va="center")
ax.text(X0 + 300, 1119, "脚本算每一个数；AI 解释并提议原因，不编数字；人只确认和纠偏\n出处：AGENTS.zh.md「谁做什么」，SKILL.zh.md「先读这几条」",
        fontsize=10.5, color=INK, va="center", linespacing=1.5)

steps = [
    ("采集", "认表建档", "仓库：输入阶段，无 P 编号。六步之前，一家做一次。", "有"),
    ("P0", "把问题问清楚", "仓库：P0 问清楚问题", "部分"),
    ("P1", "认数据", "仓库：P1 本题数据体检（与左侧采集不是同一步）", "有"),
    ("P2", "搭指标网络", "仓库：P2 数学分析，对外叫「指标树」", "有"),
    ("P3", "对上现实原因", "仓库：P3 现实原因", "有"),
    ("P4", "找动作和责任方", "仓库：P4 动作和负责人", "部分"),
    ("P5", "出报告", "仓库：P5 报告和结论沉淀", "有"),
]
chips = {
    "采集": [
        ("先问每张表的一行是什么", "有"),
        ("按形状推断，出选择题确认；确认前不写入工作目录", "有"),
        ("init、confirm、check；intake.py、draft.py", "有"),
    ],
    "P0": [
        ("同比往前取 364 天，对齐星期几", "有"),
        ("按「比了几次」定一阶或二阶", "有"),
        ("run 的配置：指标、时间窗、基期", "有"),
    ],
    "P1": [
        ("缺天、主键重复、极端行会让本期数字不可信", "有"),
        ("本题数据体检 7 项：日历、主键、每天条数和金额、两期行数比、单行是否主导、疑似改名", "有"),
        ("quality.py（run 的 quality 步）", "有"),
    ],
    "P2": [
        ("比率、去重数不能直接相加", "有"),
        ("先判异，再按公式和维度拆，决策表定何时停", "有"),
        ("ops/、search.py、judge.py", "有"),
    ],
    "P3": [
        ("仓库只有「行业常识」这个出处类别，没有内容", "规划中"),
        ("原因分三档；外部事件过三道检查", "有"),
        ("world.yaml；propose 读文档", "有"),
    ],
    "P4": [
        ("谁通常负责哪类动作", "规划中"),
        ("没登记就不编负责人，只列出变动的切片", "部分"),
        ("world.yaml 的 actions；correct", "有"),
    ],
    "P5": [
        ("图的纵轴从零；方向词跟正负号", "有"),
        ("交付前三档：算错 6、数据 3、证据 4（与 P1 的 7 项不是同一套）", "有"),
        ("report.py、reportpage.py", "有"),
    ],
}
LAB = {"有": "有", "部分": "部分", "规划中": "规划中"}
SY, SH = 930, 128
for i, (pid, title, sub, st) in enumerate(steps):
    x = X0 + i * (CW + GAP)
    status_box(ax, x, SY, CW, SH, st, rounding=8, lw=1.7)
    ax.text(x + 12, SY + SH - 22, pid, fontsize=12, fontweight="bold", color=TEAL, va="center")
    ax.text(x + 12, SY + SH - 52, title, fontsize=15.5, fontweight="bold", color=INK, va="center")
    for k, ln in enumerate(wrap(sub, (CW - 24) / cw(9.2))):
        ax.text(x + 12, SY + 36 - k * 15, ln, fontsize=9.2, color=SUB, va="center")
    pill(ax, x + CW - 8, SY + SH - 8, LAB[st], st, size=9)
    if i < N - 1:
        arrow(ax, (x + CW + 2, SY + SH / 2), (x + CW + GAP - 2, SY + SH / 2), lw=1.7, ms=11)

# 在采集与 P0 之间加小字「六步从这里开始」
x_p0 = X0 + 1 * (CW + GAP)
ax.text(x_p0 - GAP / 2, SY + SH + 14, "六步从这里开始 →", fontsize=9, color=TEAL, ha="center", va="center")

rows = [("常识", 810), ("方法", 698), ("工具", 586)]
CH = 100
for r, (label, y) in enumerate(rows):
    ax.text(70, y + CH / 2, label, fontsize=15, fontweight="bold", color=INK, ha="center", va="center")
    for i, (pid, *_rest) in enumerate(steps):
        x = X0 + i * (CW + GAP)
        text, st = chips[pid][r]
        status_box(ax, x, y, CW, CH, st, rounding=6, lw=1.1)
        col = INK if st != "规划中" else SUB
        for k, ln in enumerate(wrap(text, (CW - 22) / cw(10.4))[:4]):
            ax.text(x + 11, y + CH - 16 - k * 18, ln, fontsize=10.4, color=col, va="center")
        pill(ax, x + CW - 6, y + 24, LAB[st], st, size=8.2)

# ---- 知识的位置 ----
status_box(ax, X0, 528, XR - X0, 44, "有", rounding=6)
ax.text(X0 + 14, 550, "知识放在两处：skill 的文档和脚本（通用）｜一家一户的工作目录：world.yaml、model.yaml、rules.yaml、corrections.jsonl",
        fontsize=11, color=INK, va="center")

# ---- 人 ----
status_box(ax, X0, 400, XR - X0, 76, "有", rounding=8)
ax.text(X0 + 16, 453, "人", fontsize=15, fontweight="bold", va="center")
ax.text(X0 + 56, 453, "确认表和列的含义（采集时的选择题）；确认文档里读出的原因；发现错了就纠正，带原话记下来",
        fontsize=11.5, va="center")
ax.text(X0 + 56, 421, "出处：references/intake.zh.md、references/learning.zh.md、scripts/aib/evolve.py", fontsize=9.6, color=SUB, va="center")

arrow(ax, (560, 477), (560, 527), lw=1.7, ms=12)
ax.text(576, 502, "纠偏：correct 把原话写进知识，并生成一道回归题（重跑后检查教过的东西是否还在）", fontsize=10.2, va="center", color=INK)
polyline_arrow(ax, [(XR, SY + SH / 2), (XR + 22, SY + SH / 2), (XR + 22, 438), (XR + 2, 438)], lw=1.5)
ax.text(XR + 40, 700, "报告交给人看", fontsize=10, rotation=90, va="center", ha="center", color=INK)

notes = [
    "常识＝不依赖某一家店的通用事实；方法＝做分析的步骤和算法；工具＝脚本、文件和页面。",
    "六步的对外名字与仓库不完全一致，框内小字是仓库里的叫法。仓库没有「认数据」这一步的正式名称，也没有「指标网络」这个词。",
    "P0 标「部分」：有 frame 步和说明文档，但没有专门针对「把问题问清楚」的测试，也没有独立的澄清模块。",
    "P1 的 7 项数据体检（quality.py）与 P5 交付前检查里的「数据」档（4 项：data_quality、windows_same_length、base_has_data、cut_errors）不是同一套。",
]
for k, t in enumerate(notes):
    ax.text(40, 350 - k * 28, t, fontsize=10.6, color=SUB, va="center")

legend(ax, 40, 170, [("有", "有：仓库里有对应的文档或代码"), ("部分", "部分：只有一部分，或相近但不等同"), ("规划中", "规划中：仓库里还没有")])
ax.text(40, 120, "这张图是草稿。", fontsize=10.6, color=SUB, va="center")

OUT.parent.mkdir(exist_ok=True)
fig.savefig(OUT, dpi=150, facecolor=PAPER)
print("wrote", OUT, W, H)
