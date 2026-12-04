"""Diagram: ratio metric grain check flow.

Shows how the status and status_reason are determined for auto-built ratio metrics.
Uses the shared CJK font setup from style.py (same as other diagram scripts).

Run: python3 ratio_grain_check.py → ../assets/ratio_grain_check.png
"""
from pathlib import Path
from style import *

OUT = Path(__file__).resolve().parent.parent / "assets" / "ratio_grain_check.png"
W, H = 900, 820
BOX_W, BOX_H = 180, 55
DECISION_W, DECISION_H = 210, 55


def decision_box(ax, x, y, text, w=DECISION_W, h=DECISION_H):
    """Diamond-shaped decision box."""
    ax.add_patch(plt.Polygon([(x, y + h/2), (x + w/2, y + h), (x + w, y + h/2), (x + w/2, y)],
                             fc="#fff8e1", ec="#f9a825", lw=1.5, zorder=2))
    ax.text(x + w/2, y + h/2, text, ha="center", va="center", fontsize=8, color=INK, zorder=3)


def result_box(ax, x, y, text, w=BOX_W, h=BOX_H, fc=TEAL_BG, ec=TEAL):
    """Rounded result box."""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=8",
                                fc=fc, ec=ec, lw=1.5, zorder=2))
    lines = text.split("\n")
    for i, line in enumerate(lines):
        offset = (len(lines) - 1 - 2*i) * 6
        ax.text(x + w/2, y + h/2 + offset, line, ha="center", va="center", fontsize=8, color=INK, zorder=3)


def process_box(ax, x, y, text, w=BOX_W, h=BOX_H):
    """Process box."""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=4",
                                fc="white", ec=LINE, lw=1.2, zorder=2))
    ax.text(x + w/2, y + h/2, text, ha="center", va="center", fontsize=8, color=INK, zorder=3)


def main():
    fig, ax = canvas(W, H)

    ax.text(W/2, H - 25, "Ratio Metric Grain Check Flow", ha="center", va="top",
            fontsize=13, fontweight="bold", color=INK)
    ax.text(W/2, H - 45, "比率指标粒度检查流程", ha="center", va="top",
            fontsize=11, color=SUB)

    y_start = H - 85
    x_center = W / 2

    process_box(ax, x_center - BOX_W/2, y_start - BOX_H, "Build ratio metric\n构建比率指标")

    # First decision: records used as visits?
    y0 = y_start - BOX_H - 65
    decision_box(ax, x_center - DECISION_W/2, y0, "Records as visits?\n用行数代替访问数？")
    arrow(ax, (x_center, y_start - BOX_H), (x_center, y0 + DECISION_H))

    x_records = x_center + 190
    result_box(ax, x_records, y0, "proposed\nrow count in place of visits\n分母用行数顶替访问数",
               fc="#fff3e0", ec="#ef6c00")
    arrow(ax, (x_center + DECISION_W/2, y0 + DECISION_H/2), (x_records, y0 + BOX_H/2))
    ax.text(x_center + DECISION_W/2 + 20, y0 + DECISION_H/2 + 8, "Yes", fontsize=8, color="#ef6c00")

    # Measure has no source?
    y_src = y0 - 65
    decision_box(ax, x_center - DECISION_W/2, y_src, "Measure has no source?\n分子/分母缺来源表？")
    arrow(ax, (x_center, y0), (x_center, y_src + DECISION_H))
    ax.text(x_center + 8, y0 - 15, "No", fontsize=8, color="#c62828")

    x_no_src = x_center - 220 - BOX_W
    result_box(ax, x_no_src, y_src, "proposed\ngrain cannot be determined\n粒度无法判断",
               fc="#ffebee", ec="#c62828")
    arrow(ax, (x_center - DECISION_W/2, y_src + DECISION_H/2), (x_no_src + BOX_W, y_src + BOX_H/2))
    ax.text(x_center - DECISION_W/2 - 20, y_src + DECISION_H/2 + 8, "Yes", fontsize=8, color="#c62828")

    # Same source table?
    y1 = y_src - 65
    decision_box(ax, x_center - DECISION_W/2, y1, "Same source table?\n分子分母同一张表？")
    arrow(ax, (x_center, y_src), (x_center, y1 + DECISION_H))
    ax.text(x_center + 8, y_src - 15, "No", fontsize=8, color="#c62828")

    x_yes = x_center + 190
    result_box(ax, x_yes, y1, "proposed\nnot yet confirmed by user\n尚未经人确认",
               fc=TEAL_BG, ec=TEAL)
    arrow(ax, (x_center + DECISION_W/2, y1 + DECISION_H/2), (x_yes, y1 + BOX_H/2))
    ax.text(x_center + DECISION_W/2 + 20, y1 + DECISION_H/2 + 8, "Yes", fontsize=8, color=TEAL)

    # Have grain/links info?
    y2 = y1 - 65
    decision_box(ax, x_center - DECISION_W/2, y2, "Have grain/links info?\n有粒度/关联信息？")
    arrow(ax, (x_center, y1), (x_center, y2 + DECISION_H))
    ax.text(x_center + 8, y1 - 15, "No", fontsize=8, color="#c62828")

    x_no_info = x_center - 220 - BOX_W
    result_box(ax, x_no_info, y2, "proposed\ngrain cannot be determined\n粒度无法判断",
               fc="#ffebee", ec="#c62828")
    arrow(ax, (x_center - DECISION_W/2, y2 + DECISION_H/2), (x_no_info + BOX_W, y2 + BOX_H/2))
    ax.text(x_center - DECISION_W/2 - 20, y2 + DECISION_H/2 + 8, "No", fontsize=8, color="#c62828")

    # Relation found?
    y3 = y2 - 65
    decision_box(ax, x_center - DECISION_W/2, y3, "Relation found?\n找到表间关系？")
    arrow(ax, (x_center, y2), (x_center, y3 + DECISION_H))
    ax.text(x_center + 8, y2 - 15, "Yes", fontsize=8, color=TEAL)

    x_no_relation = x_center - 220 - BOX_W
    result_box(ax, x_no_relation, y3, "proposed\ngrain cannot be determined\n粒度无法判断",
               fc="#ffebee", ec="#c62828")
    arrow(ax, (x_center - DECISION_W/2, y3 + DECISION_H/2), (x_no_relation + BOX_W, y3 + BOX_H/2))
    ax.text(x_center - DECISION_W/2 - 20, y3 + DECISION_H/2 + 8, "No", fontsize=8, color="#c62828")

    # Denominator from child?
    y4 = y3 - 65
    decision_box(ax, x_center - DECISION_W/2, y4, "Denominator from child?\n分母来自下游明细？")
    arrow(ax, (x_center, y3), (x_center, y4 + DECISION_H))
    ax.text(x_center + 8, y3 - 15, "Yes", fontsize=8, color=TEAL)

    x_downstream = x_center + 190
    result_box(ax, x_downstream, y4, "proposed\ndenominator from downstream\n分母来自下游明细表",
               fc="#ffebee", ec="#c62828")
    arrow(ax, (x_center + DECISION_W/2, y4 + DECISION_H/2), (x_downstream, y4 + BOX_H/2))
    ax.text(x_center + DECISION_W/2 + 20, y4 + DECISION_H/2 + 8, "Yes", fontsize=8, color="#c62828")

    # Denominator from parent
    y5 = y4 - 65
    result_box(ax, x_center - BOX_W/2, y5, "proposed\nnot yet confirmed by user\n尚未经人确认",
               fc=TEAL_BG, ec=TEAL)
    arrow(ax, (x_center, y4), (x_center, y5 + BOX_H))
    ax.text(x_center + 8, y4 - 15, "No (parent)", fontsize=8, color=TEAL)

    ax.text(50, 25, "Note: All auto-built ratio metrics have status 'proposed'.\n"
                    "注：所有自动构建的比率指标状态均为 proposed（待确认）。",
            fontsize=8, color=SUB, va="bottom")

    return fig


if __name__ == "__main__":
    fig = main()
    fig.savefig(OUT, dpi=150, bbox_inches="tight", facecolor=PAPER)
    print(f"Saved {OUT}")
