"""First 15 report lines before/after on the same invented cut-error case (figure 3).

Run: python3 base_vs_cut_report_lines.py → ../assets/base_vs_cut_report_lines.png

After column: real output from this checkout.
Before column: real output from a sibling clone of main at /tmp/aib-main when present;
otherwise reconstructed with the old rule (labelled).
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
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
MAIN = Path("/tmp/aib-main")


def make_df():
    df = synth.orders(seed=41)
    df["cohort"] = None
    df.loc[df["order_date"] >= WEEK[0], "cohort"] = df.loc[df["order_date"] >= WEEK[0], "channel"].map(
        {"a": "c1", "b": "c2", "c": "c3"})
    return df


def lines_from(ws_mod_run, ws_mod_report, tmp: Path) -> list[str]:
    df = make_df()
    ws = ws_mod_run.Workspace(synth.workspace(tmp, df, dims=["channel", "cohort"])) if hasattr(ws_mod_run, "Workspace") else Workspace(synth.workspace(tmp, df, dims=["channel", "cohort"]))
    # Always use local Workspace for data; only swap run/report from main when available.
    from aib.workspace import Workspace as W
    ws = W(synth.workspace(tmp, df, dims=["channel", "cohort"]))
    s = ws_mod_run.run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed",
                            "dimensions": ["cohort"]}, write=False)
    text = ws_mod_report.render(ws, s, "zh")
    return [ln for ln in text.splitlines() if ln.strip()][:15]


def load_main_modules():
    if not (MAIN / "skills/analyst-in-a-box/scripts/aib/run.py").exists():
        return None
    scripts = MAIN / "skills/analyst-in-a-box/scripts"
    sys.path.insert(0, str(scripts))
    sys.path.insert(0, str(MAIN / "tests"))
    # Import under distinct names by path
    import aib.run as main_run
    import aib.report as main_report
    # Force reload from main paths
    import importlib
    importlib.reload(main_run)
    importlib.reload(main_report)
    return main_run, main_report


def main():
    after_lines = []
    with tempfile.TemporaryDirectory() as tmp:
        df = make_df()
        ws = Workspace(synth.workspace(Path(tmp), df, dims=["channel", "cohort"]))
        s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed",
                     "dimensions": ["cohort"]}, write=False)
        after_lines = [ln for ln in report.render(ws, s, "zh").splitlines() if ln.strip()][:15]

    before_label = "改前（真实：main 检出）"
    before_lines = None
    if (MAIN / "skills/analyst-in-a-box/scripts/aib/run.py").exists():
        # Run main checkout in a subprocess-like isolated import via file exec
        import subprocess, json, textwrap
        code = textwrap.dedent(f"""
            import sys, tempfile
            from pathlib import Path
            sys.path.insert(0, {str(MAIN / 'skills/analyst-in-a-box/scripts')!r})
            sys.path.insert(0, {str(MAIN / 'tests')!r})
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
        if proc.returncode == 0 and proc.stdout.strip():
            before_lines = proc.stdout.strip().splitlines()
        else:
            before_label = "改前（未能跑 main；下面是说明，非真实输出）"
            before_lines = ["[not real code output]", "旧规则：有 cut ValueError → base_has_data 失败",
                            "结论第一行会写成「基期没有数据，无法比较。」",
                            "「为什么」「谁该做什么」收成「见结论」。"]
    else:
        before_label = "改前（无 /tmp/aib-main；下面是说明，非真实输出）"
        before_lines = ["[not real code output]", "旧规则：有 cut ValueError → base_has_data 失败",
                        "结论第一行会写成「基期没有数据，无法比较。」",
                        "「为什么」「谁该做什么」收成「见结论」。"]

    W, H = 1400, 920
    fig, ax = canvas(W, H)
    ax.text(40, 880, "同一份虚构数据：报告前 15 行（改前 / 改后）", fontsize=18, fontweight="bold", color=INK, va="center")
    ax.text(40, 848, "fixture：synth seed=41，cohort 仅本期有值；aov + fixed 切 cohort；语言 zh。",
            fontsize=11, color=SUB, va="center")

    ax.text(40, 800, before_label, fontsize=12, fontweight="bold", color=TEAL, va="center")
    ax.text(720, 800, "改后（真实：本分支代码输出）", fontsize=12, fontweight="bold", color=TEAL, va="center")

    y = 760
    for i in range(15):
        bl = before_lines[i] if i < len(before_lines) else ""
        al = after_lines[i] if i < len(after_lines) else ""
        ax.text(40, y, f"{i+1:02d}", fontsize=9, color=SUB, va="center")
        for k, ln in enumerate(wrap(bl, 40)[:2]):
            ax.text(70, y - k * 14, ln, fontsize=9.5, color=INK, va="center")
        ax.text(720, y, f"{i+1:02d}", fontsize=9, color=SUB, va="center")
        for k, ln in enumerate(wrap(al, 40)[:2]):
            ax.text(750, y - k * 14, ln, fontsize=9.5, color=INK, va="center")
        y -= 42

    ax.text(40, 40, "凡标注「非真实输出」的栏不是引擎打印；改后栏全部来自本分支 report.render。",
            fontsize=10, color=SUB, va="center")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=120, facecolor=PAPER)
    plt.close(fig)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
