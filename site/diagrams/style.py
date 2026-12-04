"""Diagram shared style. matplotlib only; CJK via a resolvable installed font (no hard-coded path)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from matplotlib import font_manager

CJK_CANDIDATES = (
    "Noto Sans CJK SC",
    "Noto Sans CJK JP",
    "WenQuanYi Micro Hei",
    "WenQuanYi Zen Hei",
    "Droid Sans Fallback",
    "Source Han Sans SC",
    "Source Han Sans CN",
)


def require_cjk_font() -> str:
    """Pick an installed CJK-capable font by family name. Raises with install hints if none."""
    available = {f.name for f in font_manager.fontManager.ttflist}
    for name in CJK_CANDIDATES:
        if name in available:
            plt.rcParams["font.family"] = [name, "DejaVu Sans"]
            plt.rcParams["axes.unicode_minus"] = False
            return name
    raise SystemExit(
        "No CJK font found for diagram text. Install one of: "
        + ", ".join(CJK_CANDIDATES)
        + " (e.g. apt install fonts-noto-cjk or fonts-wqy-microhei), then re-run."
    )


require_cjk_font()

INK = "#1d2327"      # 正文
SUB = "#5b666c"      # 次要文字
LINE = "#8a969c"     # 细线
TEAL = "#1f5f6b"     # 唯一的强调色：表示「仓库里有」
TEAL_BG = "#e6eff1"
HATCH = "#bcd2d7"
GRAY_DASH = "#7c868b"
PAPER = "#fbfaf7"

STATUS_ALIAS = {"已有": "有"}


def cjk_len(s: str) -> float:
    return sum(1.0 if ord(c) > 0x2E80 else 0.55 for c in s)


def wrap(text: str, max_units: float) -> list[str]:
    """按估算宽度折行（中文 1，西文 0.55）；英文单词、路径不拆开。"""
    import re
    out = []
    for para in text.split("\n"):
        tokens = re.findall(r"[A-Za-z0-9_./\-]+|\s+|.", para)
        line = ""
        for tk in tokens:
            if line and cjk_len(line + tk) > max_units and tk.strip():
                out.append(line.rstrip())
                line = tk.lstrip()
            else:
                line += tk
        out.append(line.rstrip())
    return out


def canvas(w, h, dpi=100):
    fig = plt.figure(figsize=(w / dpi, h / dpi), dpi=dpi, facecolor=PAPER)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.axis("off")
    return fig, ax


def status_box(ax, x, y, w, h, status, rounding=6, lw=1.3, z=2):
    """status: 有 / 部分 / 规划中（或 已有/部分/没有）。返回文字颜色。"""
    s = {"已有": "有", "没有": "规划中"}.get(status, status)
    if s == "有":
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={rounding}",
                                    fc=TEAL_BG, ec=TEAL, lw=lw, zorder=z))
        return INK
    if s == "部分":
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={rounding}",
                                    fc="white", ec="none", zorder=z))
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={rounding}",
                                    fc="none", ec=HATCH, hatch="////", lw=0, zorder=z + 0.1))
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={rounding}",
                                    fc="none", ec=TEAL, lw=lw, zorder=z + 0.2))
        return INK
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={rounding}",
                                fc="white", ec=GRAY_DASH, lw=lw, ls=(0, (4, 3)), zorder=z))
    return SUB


def pill(ax, x, y, text, status, size=8.5, z=5):
    """右上角小标签。x,y 是标签右上角。"""
    s = {"已有": "有", "没有": "规划中"}.get(status, status)
    w = 14 * cjk_len(text) * size / 10 + 12
    h = 18
    fc, ec, tc = {"有": (TEAL, TEAL, "white"), "部分": ("white", TEAL, TEAL),
                  "规划中": ("white", GRAY_DASH, SUB)}[s]
    ls = (0, (3, 2)) if s == "规划中" else "-"
    ax.add_patch(FancyBboxPatch((x - w, y - h), w, h, boxstyle="round,pad=0,rounding_size=9",
                                fc=fc, ec=ec, lw=1.0, ls=ls, zorder=z))
    ax.text(x - w / 2, y - h / 2 - 0.5, text, ha="center", va="center", fontsize=size, color=tc, zorder=z + 1)


def arrow(ax, p0, p1, rad=0.0, lw=1.4, color=INK, z=4, style="-|>", ms=12, ls="-"):
    ax.add_patch(FancyArrowPatch(p0, p1, arrowstyle=style, mutation_scale=ms, lw=lw, color=color,
                                 connectionstyle=f"arc3,rad={rad}", zorder=z, shrinkA=0, shrinkB=0, ls=ls))


def polyline_arrow(ax, pts, lw=1.4, color=INK, z=4, ms=12, ls="-"):
    xs, ys = zip(*pts[:-1])
    ax.plot(xs + (pts[-1][0],), ys + (pts[-1][1],), color=color, lw=lw, zorder=z, solid_capstyle="butt", ls=ls)
    # 只给最后一段加箭头头
    arrow(ax, pts[-2], pts[-1], lw=lw, color=color, z=z, ms=ms, ls=ls)


def legend(ax, x, y, labels=None):
    """图例。x,y 是左下角。labels 缺省为首页图的 有 / 部分 / 规划中。"""
    labels = labels or [("有", "有：仓库里有对应的文档或代码"),
                        ("部分", "部分：只有一部分，或相近但不等同"),
                        ("规划中", "规划中：仓库里没有，只是设想")]
    w, h = 64, 26
    for i, (st, label) in enumerate(labels):
        xx = x + i * 380
        status_box(ax, xx, y, w, h, st, rounding=5)
        ax.text(xx + w + 10, y + h / 2, label, va="center", ha="left", fontsize=10, color=INK)
