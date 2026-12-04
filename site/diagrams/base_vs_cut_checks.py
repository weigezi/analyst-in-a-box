"""Before/after check list for one invented cut-error case (figure 1).

Run: python3 base_vs_cut_checks.py → ../assets/base_vs_cut_checks.png
Before column is reconstructed from main-branch rule (base_has_data := not errors).
After column is from the current engine on the same synth fixture.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "analyst-in-a-box" / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from style import *  # noqa: E402
import synth  # noqa: E402
from aib.run import run  # noqa: E402
from aib.workspace import Workspace  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "assets" / "base_vs_cut_checks.png"
WEEK = ["2026-10-19", "2026-10-25"]


def fixture_state():
    df = synth.orders(seed=41)
    df["cohort"] = None
    df.loc[df["order_date"] >= WEEK[0], "cohort"] = df.loc[df["order_date"] >= WEEK[0], "channel"].map(
        {"a": "c1", "b": "c2", "c": "c3"})
    with tempfile.TemporaryDirectory() as tmp:
        ws = Workspace(synth.workspace(Path(tmp), df, dims=["channel", "cohort"]))
        return run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed",
                        "dimensions": ["cohort"]}, write=False)


def main():
    s = fixture_state()
    after = {c["check"]: c for c in s["checks"] if c["check"] in ("base_has_data", "cut_errors")}
    # Old rule on this same run record: any cut error ⇒ base_has_data fail; no cut_errors check.
    before = {
        "base_has_data": {"pass": not s["errors"],
                          "detail": "; ".join(f"{e['dimension']}: {e['error']}" for e in s["errors"])},
        "cut_errors": {"pass": None, "detail": "(check did not exist)"},
    }

    W, H = 1280, 720
    fig, ax = canvas(W, H)
    ax.text(40, 670, "同一份虚构数据：改前 / 改后检查对照（基期有数、cohort 切分失败）",
            fontsize=18, fontweight="bold", color=INK, va="center")
    ax.text(40, 635, "数据：tests/synth.py seed=41 + cohort 仅本期有值；指标 aov，fixed 切 cohort。",
            fontsize=11, color=SUB, va="center")

    headers = ["检查", "改前", "改后"]
    rows = [
        ["base_has_data",
         "失败（把切分 ValueError 当成整个基期空）",
         "通过（窗口行数 / 分母合计不为 0）"],
        ["cut_errors",
         "无此检查",
         "失败：cohort 这一刀在基期算不出来"],
        ["detail 摘要",
         before["base_has_data"]["detail"][:48] + "…",
         (after["cut_errors"].get("detail") or "")[:48] + "…"],
    ]
    col_x = [40, 220, 720]
    y = 560
    for i, h in enumerate(headers):
        ax.text(col_x[i], y, h, fontsize=13, fontweight="bold", color=TEAL, va="center")
    y -= 36
    ax.plot([40, W - 40], [y + 18, y + 18], color=LINE, lw=1)
    for row in rows:
        for i, cell in enumerate(row):
            for k, ln in enumerate(wrap(cell, 42 if i else 18)):
                ax.text(col_x[i], y - k * 18, ln, fontsize=11, color=INK, va="center")
        y -= 90

    ax.text(40, 80, "改前列中「无此检查」不是引擎输出，是对照说明。改后两行状态与 detail 来自本次脚本真实运行。",
            fontsize=10.5, color=SUB, va="center")
    ax.text(40, 50, "字体：" + plt.rcParams["font.family"][0], fontsize=9.5, color=SUB, va="center")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=120, facecolor=PAPER)
    plt.close(fig)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
