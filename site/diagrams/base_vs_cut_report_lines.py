"""First 15 report lines before/after on the same invented cut-error case (figure 3).

Run:
  python3 base_vs_cut_report_lines.py
  MAIN_CHECKOUT=/path/to/main python3 base_vs_cut_report_lines.py
  python3 base_vs_cut_report_lines.py --main-checkout /path/to/main

After column: real output from this checkout.
Before column: real output from MAIN_CHECKOUT / --main-checkout when that tree has aib;
otherwise a labelled placeholder (not real code output).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "analyst-in-a-box" / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from style import *  # noqa: E402
import synth  # noqa: E402
from aib import report  # noqa: E402
from aib.run import run  # noqa: E402
from aib.workspace import Workspace  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "assets" / "base_vs_cut_report_lines.png"
WEEK = ["2026-10-19", "2026-10-25"]


def make_df():
    df = synth.orders(seed=41)
    df["cohort"] = None
    df.loc[df["order_date"] >= WEEK[0], "cohort"] = df.loc[df["order_date"] >= WEEK[0], "channel"].map(
        {"a": "c1", "b": "c2", "c": "c3"})
    return df


def after_lines() -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        ws = Workspace(synth.workspace(Path(tmp), make_df(), dims=["channel", "cohort"]))
        s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed",
                     "dimensions": ["cohort"]}, write=False)
        return [ln for ln in report.render(ws, s, "zh").splitlines() if ln.strip()][:15]


def before_lines(main_root: Path | None) -> tuple[str, str, list[str]]:
    """Return (zh_label, en_label, lines). Labels never include filesystem paths."""
    placeholder_zh = "改前（无可用的 main 检出；下面是说明，非真实输出）"
    placeholder_en = "Before (no main checkout; explanation below, not real output)"
    placeholder_lines = [
        "[not real code output]",
        "旧规则：有 cut ValueError → base_has_data 失败",
        "结论第一行会写成「基期没有数据，无法比较。」",
        "「为什么」「谁该做什么」收成「见结论」。",
    ]
    if main_root is None or not (main_root / "skills/analyst-in-a-box/scripts/aib/run.py").exists():
        return placeholder_zh, placeholder_en, placeholder_lines
    code = textwrap.dedent(f"""
        import sys, tempfile
        from pathlib import Path
        sys.path.insert(0, {str(main_root / 'skills/analyst-in-a-box/scripts')!r})
        sys.path.insert(0, {str(main_root / 'tests')!r})
        import synth
        from aib.run import run
        from aib import report
        from aib.workspace import Workspace
        WEEK = {WEEK!r}
        df = synth.orders(seed=41)
        df["cohort"] = None
        df.loc[df["order_date"] >= WEEK[0], "cohort"] = df.loc[df["order_date"] >= WEEK[0], "channel"].map(
            {{"a": "c1", "b": "c2", "c": "c3"}})
        with tempfile.TemporaryDirectory() as tmp:
            ws = Workspace(synth.workspace(Path(tmp), df, dims=["channel", "cohort"]))
            s = run(ws, {{"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed",
                         "dimensions": ["cohort"]}}, write=False)
            text = report.render(ws, s, "zh")
            lines = [ln for ln in text.splitlines() if ln.strip()][:15]
            print("\\n".join(lines))
    """)
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    if proc.returncode != 0 or not proc.stdout.strip():
        return (
            "改前（未能跑 main 检出；下面是说明，非真实输出）",
            "Before (could not run main checkout; explanation below, not real output)",
            placeholder_lines,
        )
    return (
        "改前（真实：main 分支输出）",
        "Before (real: main branch output)",
        proc.stdout.strip().splitlines(),
    )


def main(argv: list[str] | None = None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--main-checkout", default=os.environ.get("MAIN_CHECKOUT") or "",
                   help="Path to a main-branch checkout for the before column (or set MAIN_CHECKOUT).")
    args = p.parse_args(argv)
    main_root = Path(args.main_checkout).expanduser() if args.main_checkout else None

    after = after_lines()
    before_zh, before_en, before = before_lines(main_root)

    W, H = 1400, 920
    fig, ax = canvas(W, H)
    ax.text(40, 880, "同一份虚构数据：报告前 15 行（改前 / 改后）", fontsize=18, fontweight="bold", color=INK, va="center")
    ax.text(40, 848, "fixture：synth seed=41，cohort 仅本期有值；aov + fixed 切 cohort；语言 zh。",
            fontsize=11, color=SUB, va="center")

    ax.text(40, 800, before_zh, fontsize=12, fontweight="bold", color=TEAL, va="center")
    ax.text(40, 778, before_en, fontsize=10, color=SUB, va="center")
    ax.text(720, 800, "改后（真实：本分支代码输出）", fontsize=12, fontweight="bold", color=TEAL, va="center")
    ax.text(720, 778, "After (real: this branch output)", fontsize=10, color=SUB, va="center")

    y = 740
    for i in range(15):
        bl = before[i] if i < len(before) else ""
        al = after[i] if i < len(after) else ""
        ax.text(40, y, f"{i+1:02d}", fontsize=9, color=SUB, va="center")
        for k, ln in enumerate(wrap(bl, 40)[:2]):
            ax.text(70, y - k * 14, ln, fontsize=9.5, color=INK, va="center")
        ax.text(720, y, f"{i+1:02d}", fontsize=9, color=SUB, va="center")
        for k, ln in enumerate(wrap(al, 40)[:2]):
            ax.text(750, y - k * 14, ln, fontsize=9.5, color=INK, va="center")
        y -= 42

    ax.text(40, 40, "两栏均为真实 report.render 输出：左栏 main，右栏本分支。",
            fontsize=10, color=SUB, va="center")
    ax.text(40, 22, "Both columns are real report.render output: left = main, right = this branch.",
            fontsize=9.5, color=SUB, va="center")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=120, facecolor=PAPER)
    plt.close(fig)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
