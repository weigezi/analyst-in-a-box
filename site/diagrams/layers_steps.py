"""流程线：采集，加六步（P0-P5）。

只画一次分析的顺序。不画三层格子，不标完善程度。
两行排布（采集→P0→P1→P2，再到 P3→P4→P5），好让字号在约 390 宽的手机上也能读。

运行（在本目录）：

    python3 layers_steps.py

写出 site/assets/layers_steps.zh.png 和 site/assets/layers_steps.en.png。
"""
from pathlib import Path

from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from style import PAPER, INK, SUB, LINE, TEAL, canvas

OUT_DIR = Path(__file__).resolve().parent.parent / "assets"

INTAKE_BG = "#f3f2ee"
STEP_BG = "#eef3f4"
STEP_EDGE = "#5d7a80"
INTAKE_EDGE = "#8a7e68"

# 画布较窄，同样 CSS 宽度下字显得更大。保存 250 dpi，导出约 3200 宽，桌面仍清晰。
W, H = 1280, 660
LEFT, RIGHT, TOP, BOTTOM = 32, 32, 24, 28
BOX_H = 228
GAP_ARROW = 40
GAP_AFTER_INTAKE = 20
ROW_GAP = 88          # 两行盒子之间，留给折行箭头
GROUP_SIZE = 24
CODE_SIZE = 32
NAME_SIZE = 30
SAVE_DPI = 250

# 说明过长的已预先折行，避免贴边。
STEPS = {
    "zh": [
        ("采集", "每家一次，\n在分析之前"),
        ("P0", "把问题\n问清楚"),
        ("P1", "认数据"),
        ("P2", "搭指标网络"),
        ("P3", "对上现实\n原因"),
        ("P4", "找动作和\n责任方"),
        ("P5", "出报告"),
    ],
    "en": [
        ("Intake", "Once per\ncompany or\nbusiness"),
        ("P0", "Frame the\nquestion"),
        ("P1", "Inspect\nthe data"),
        ("P2", "Build the\nmetric\nnetwork"),
        ("P3", "Match a\nreal cause"),
        ("P4", "Actions\nand owners"),
        ("P5", "Write the\nreport"),
    ],
}

COPY = {
    "zh": {
        "before": "分析之前",
        "six": "六步",
    },
    "en": {
        "before": "Before analysis",
        "six": "Six steps",
    },
}


def col_layout():
    """第一行四格：采集略宽，P0-P2 均分；第二行 P3-P5 与 P0-P2 对齐。"""
    inner = W - LEFT - RIGHT
    arrow_space = 3 * GAP_ARROW + GAP_AFTER_INTAKE
    rest = inner - arrow_space
    intake_w = rest * 0.28
    step_w = (rest - intake_w) / 3
    xs = []
    x = LEFT
    for i in range(4):
        w = intake_w if i == 0 else step_w
        xs.append((x, w))
        x += w + GAP_ARROW + (GAP_AFTER_INTAKE if i == 0 else 0)
    return xs  # 采集, P0, P1, P2


def group_label(ax, x0, x1, y, text):
    """y 是分组横线的位置。文字底边在线上方，中间留出空隙，线不穿字。"""
    ax.plot([x0, x1], [y, y], color=LINE, lw=1.2, zorder=2, solid_capstyle="butt")
    ax.plot([x0, x0], [y - 8, y], color=LINE, lw=1.2, zorder=2)
    ax.plot([x1, x1], [y - 8, y], color=LINE, lw=1.2, zorder=2)
    # va=bottom 把基线放在线上方 14px；带下伸的字母（y、p）仍不碰到线
    ax.text((x0 + x1) / 2, y + 14, text, fontsize=GROUP_SIZE, color=SUB,
            ha="center", va="bottom", zorder=3)


def draw_box(ax, x, y, w, h, code, name, intake=False):
    fc, ec = (INTAKE_BG, INTAKE_EDGE) if intake else (STEP_BG, STEP_EDGE)
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=12",
                                fc=fc, ec=ec, lw=1.4, zorder=2))
    # 只用源码里的折行，不再自动再拆，以免单字孤行
    name_lines = [ln for ln in name.split("\n") if ln]
    lines = [(code, CODE_SIZE, "bold", INK)] + [(ln, NAME_SIZE, "normal", INK) for ln in name_lines]
    gaps = [44 if i == 0 else 42 for i in range(len(lines) - 1)]
    block = sum(gaps)
    cy = y + h / 2 + block / 2
    cx = x + w / 2
    for i, (text, size, weight, color) in enumerate(lines):
        ax.text(cx, cy, text, fontsize=size, fontweight=weight, color=color,
                ha="center", va="center", zorder=3)
        if i < len(gaps):
            cy -= gaps[i]


def h_arrow(ax, x0, x1, y):
    ax.add_patch(FancyArrowPatch((x0, y), (x1, y), arrowstyle="-|>", mutation_scale=18,
                                 lw=2.0, color=TEAL, zorder=4, shrinkA=0, shrinkB=0))


def wrap_arrow(ax, x_from, y_from, x_to, y_to):
    """从上行盒底折到下行盒顶：先下、再左、再下。"""
    mid_y = (y_from + y_to) / 2
    pts = [(x_from, y_from), (x_from, mid_y), (x_to, mid_y), (x_to, y_to)]
    xs, ys = zip(*pts[:-1])
    ax.plot(xs + (pts[-1][0],), ys + (pts[-1][1],), color=TEAL, lw=2.0, zorder=4, solid_capstyle="butt")
    ax.add_patch(FancyArrowPatch(pts[-2], pts[-1], arrowstyle="-|>", mutation_scale=18,
                                 lw=2.0, color=TEAL, zorder=4, shrinkA=0, shrinkB=0))


def draw(lang: str):
    fig, ax = canvas(W, H)
    steps = STEPS[lang]
    copy = COPY[lang]
    cols = col_layout()  # 4 columns of row 1

    # 无图内标题（与页面小节标题重复）。从上到下：分组标注、横线、上行、折行、下行。
    row2_y = BOTTOM
    row1_y = row2_y + BOX_H + ROW_GAP
    # 横线在上行盒子上方；文字在横线之上，再留顶边距
    group_y = row1_y + BOX_H + 18
    x_in, w_in = cols[0]
    x_p0, w_p0 = cols[1]
    x_p2, w_p2 = cols[3]
    group_label(ax, x_in + 6, x_in + w_in - 6, group_y, copy["before"])
    group_label(ax, x_p0 + 6, x_p2 + w_p2 - 6, group_y, copy["six"])

    # 上行：采集, P0, P1, P2
    mid1 = row1_y + BOX_H / 2
    for i in range(4):
        x, w = cols[i]
        draw_box(ax, x, row1_y, w, BOX_H, steps[i][0], steps[i][1], intake=(i == 0))
        if i < 3:
            nx, _ = cols[i + 1]
            h_arrow(ax, x + w + 3, nx - 3, mid1)

    # 下行：P3, P4, P5，与 P0, P1, P2 对齐
    mid2 = row2_y + BOX_H / 2
    for i in range(3):
        x, w = cols[i + 1]
        draw_box(ax, x, row2_y, w, BOX_H, steps[i + 4][0], steps[i + 4][1])
        if i < 2:
            nx, _ = cols[i + 2]
            h_arrow(ax, x + w + 3, nx - 3, mid2)

    # P2 底到 P3 顶
    x2, w2 = cols[3]
    x3, w3 = cols[1]
    wrap_arrow(ax, x2 + w2 / 2, row1_y, x3 + w3 / 2, row2_y + BOX_H)

    out = OUT_DIR / f"layers_steps.{lang}.png"
    OUT_DIR.mkdir(exist_ok=True)
    fig.savefig(out, dpi=SAVE_DPI, facecolor=PAPER)
    print("wrote", out, "size", W, H)


if __name__ == "__main__":
    draw("zh")
    draw("en")
