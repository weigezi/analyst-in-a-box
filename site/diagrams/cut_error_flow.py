"""How to judge after a cut error (figure 2).

Run: python3 cut_error_flow.py → ../assets/cut_error_flow.png
"""
from pathlib import Path
from style import *

OUT = Path(__file__).resolve().parent.parent / "assets" / "cut_error_flow.png"
W, H = 1280, 860
fig, ax = canvas(W, H)

ax.text(40, 810, "出错后怎么判：整个基期为空 vs 某一刀算不出来",
        fontsize=18, fontweight="bold", color=INK, va="center")
ax.text(40, 775, "只改判定与报告措辞，不改拆解算法。", fontsize=11, color=SUB, va="center")


def box(x, y, w, h, title, body, st="有"):
    status_box(ax, x, y, w, h, st, rounding=8)
    ax.text(x + 16, y + h - 28, title, fontsize=13, fontweight="bold", color=INK, va="center")
    yy = y + h - 58
    for ln in wrap(body, 36):
        ax.text(x + 16, yy, ln, fontsize=11, color=INK, va="center")
        yy -= 20


box(40, 560, 520, 160, "1. 查对比窗口是否为空",
    "用 Workspace.group_size / total：行数为 0，或比率分母合计为 0。previous=true 时基期与上期基期都查。")
box(720, 560, 520, 160, "2a. 整个基期为空",
    "base_has_data 失败。结论第一行「基期没有数据」。为什么 / 谁该做什么收成见结论。cut_errors 跳过。")
box(720, 320, 520, 180, "2b. 基期有数，但某一刀抛错",
    "base_has_data 通过。cut_errors 失败，数据说明逐刀写「算不出来」。结论与原因照常；全部刀都失败时为什么 / 谁该做什么用专用句。")
box(40, 320, 520, 180, "2. 看 s[\"errors\"]",
    "切分 ValueError 仍记在 errors，不再直接判 base_has_data。identities_computable 只在整个基期为空时跳过。")

arrow(ax, (560, 640), (720, 640))
arrow(ax, (300, 560), (300, 500))
arrow(ax, (560, 410), (720, 410))
ax.text(600, 660, "空", fontsize=11, color=TEAL, fontweight="bold")
ax.text(600, 430, "不空", fontsize=11, color=TEAL, fontweight="bold")

ax.text(40, 120, "图中方框文案为说明（labelled as such），不是某次 report.md 原文。",
        fontsize=10.5, color=SUB, va="center")
ax.text(40, 90, "源码：site/diagrams/cut_error_flow.py", fontsize=10, color=SUB, va="center")

OUT.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUT, dpi=120, facecolor=PAPER)
plt.close(fig)
print("wrote", OUT)
