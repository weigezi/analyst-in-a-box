"""The whole intake on the demo shop's raw tables, through the new flow, and the formation report that compares it with
the hand-written workspace.

    uv run python demo/intake/run_intake.py

1. build_tables.py splits the shop's data into system-shaped tables (demo/intake/tables/)
2. init     reads the folder and writes the questions                    (workspace/draft.json)
3. confirm  stores the owner's answers from answers.yaml (workspace/*.yaml); a ratio marked yes there stays proposed
4. propose  records what an AI tool read in the weekly report (proposals.yaml); every quote is checked
5. check workspace   lists the workspace's problems (evidence only)
6. calc     the fixed-header calculators on one week against the same week a year earlier (numbers only)
7. check    closure evidence on the calculator outputs (got / want / gap / closed)
8. note     the observations, stored verbatim in world.yaml findings
9. report_blocks.zh.json / report_blocks.en.json are written from the calculator and check outputs, then
   draw lays the two reports out (workspace/reports/). The site calls aib.reportpage.draw on the workspace itself.
10. formation.md / formation.zh.md   what was formed, from where, and how it differs from demo/store/workspace

Nothing here judges. The demo has no AI in the loop, so step 8 and 9 write fixed sentences made only of the numbers the
calculators returned (no cause, no ranking, no verdict): in real use an AI writes both. Nothing is confirmed that
answers.yaml did not say; ratio metrics the formula pack proposed stay proposed.

demo/store/ is only read. The files this leaves in the workspace are listed in the handoff note of the change.
"""

from __future__ import annotations

import contextlib
import csv
import datetime as dt
import io
import json
import shutil
import sys
import warnings
from pathlib import Path

import yaml

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "skills" / "analyst-in-a-box" / "scripts"))
sys.path.insert(0, str(HERE))

from aib import cli, intake  # noqa: E402
from aib.workspace import Workspace  # noqa: E402

import build_tables  # noqa: E402
import formation_report  # noqa: E402

WS = HERE / "workspace"
FLOW = "flow"        # <workspace>/flow/: every step's input and output
REPORTS = "reports"  # <workspace>/reports/: what draw wrote, for checking it

# The demo is dated, so that rebuilding it gives the same files; a real intake uses today's date.
DEMO_DAY = dt.date(2026, 10, 31)

# The window is a demo setting, not something the scripts pick: one week against the same weekdays a year earlier.
CURRENT = (dt.date(2026, 10, 19), dt.date(2026, 10, 25))
BASE = (CURRENT[0] - dt.timedelta(days=364), CURRENT[1] - dt.timedelta(days=364))

# The calculator runs: file stem, kind, metric, dimension. Metric names are the ones intake gave
# ("per_id" is average order value: the starter's name for amount per order id).
CALCS = [
    {"id": "calc_add_channel", "kind": "add", "metric": "revenue", "dimension": "channel"},
    {"id": "calc_add_category", "kind": "add", "metric": "revenue", "dimension": "category"},
    {"id": "calc_add_customer_type", "kind": "add", "metric": "revenue", "dimension": "customer_type"},
    {"id": "calc_ratio_channel", "kind": "ratio", "metric": "per_id", "dimension": "channel"},
]
ADD_HEAD = ["维度", "维度值", "基期", "当期"]
RATIO_HEAD = ["维度", "维度值", "基期分子", "基期分母", "当期分子", "当期分母"]


def _iso(w):
    return [w[0].isoformat(), w[1].isoformat()]


def _write_json(path: Path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def _cli(argv: list, out: Path | None = None, root: Path | None = None):
    """Run one aib command in this process. Its JSON output is saved to `out`, with paths under `root` (the workspace)
    written relative to it so the files read the same on every machine. A calculator or check that exits non-zero
    stops the build with the command and its message, because a site built from half a flow shows wrong numbers."""
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    text = buf.getvalue()
    if root is not None:
        text = text.replace(str(root) + "/", "").replace(str(root), ".")
    try:
        result = json.loads(text) if text.strip() else None
    except ValueError:
        result = {"text": text}
    if out is not None and result is not None:
        _write_json(out, result)
    return code, result, err.getvalue()


def _must(argv: list, out: Path | None = None, root: Path | None = None):
    code, result, err = _cli(argv, out, root)
    if code != 0:
        raise RuntimeError(f"aib {' '.join(argv[:2])} exited {code}: {(err or json.dumps(result, ensure_ascii=False))[:300]}")
    return result


def _load_answers(path: Path):
    """answers.yaml as the owner's answers. A missing or empty file is said in plain words, not left to fail inside confirm."""
    if not path.is_file():
        raise RuntimeError(f"{path.name} is missing: expected the owner's answers at {path}")
    answers = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not answers:
        raise RuntimeError(f"{path.name} is empty: it must hold the owner's answers ({path})")
    return answers


def _write_csv(path: Path, head: list, rows: list):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)


def _num(x, signed=False):
    return f"{x:+,.2f}" if signed else f"{x:,.2f}"


def _blocks(flow: Path, lang: str):
    """The report blocks for one language, made of the calculator and check outputs and nothing else."""
    zh = lang == "zh"
    read = lambda n: json.loads((flow / f"{n}.out.json").read_text(encoding="utf-8"))  # noqa: E731
    ch, cat, cust, ratio = (read(c["id"]) for c in CALCS)
    cur, base = _iso(CURRENT), _iso(BASE)
    unit = "currency"  # the draw tool accepts None, "ratio", "count" or "currency"; it picks the symbol itself
    rows = lambda o: [r for r in o["rows"]]  # noqa: E731
    chg = ch["总变化量"]
    text = (
        f"{cur[0]} 至 {cur[1]} 营收 {_num(ch['总当期'])} 元，同比去年同期（{base[0]} 至 {base[1]}）的 {_num(ch['总基期'])} 元，"
        f"变化 {_num(chg, True)} 元（{ch['总增速']:+.2%}）。分渠道变化："
        + "；".join(f"{r['维度值']} {_num(r['变化量'], True)} 元" for r in rows(ch)) + "。"
        if zh else
        f"Revenue for {cur[0]} to {cur[1]} was CNY {_num(ch['总当期'])}, against CNY {_num(ch['总基期'])} in the same weekdays "
        f"a year earlier ({base[0]} to {base[1]}): a change of CNY {_num(chg, True)} ({ch['总增速']:+.2%}). By channel: "
        + "; ".join(f"{r['维度值']} CNY {_num(r['变化量'], True)}" for r in rows(ch)) + "."
    )
    by_text = (
        "按品类：" + "；".join(f"{r['维度值']} {_num(r['变化量'], True)} 元" for r in rows(cat))
        + "。按客户类型：" + "；".join(f"{r['维度值']} {_num(r['变化量'], True)} 元" for r in rows(cust)) + "。"
        if zh else
        "By category: " + "; ".join(f"{r['维度值']} CNY {_num(r['变化量'], True)}" for r in rows(cat))
        + ". By customer type: " + "; ".join(f"{r['维度值']} CNY {_num(r['变化量'], True)}" for r in rows(cust)) + "."
    )
    aov_text = (
        f"客单价（营收 ÷ 订单数）从 {ratio['基期总比率']:.2f} 元变为 {ratio['当期总比率']:.2f} 元，变化 {ratio['总变化']:+.2f}："
        f"结构 {ratio['结构合计']:+.2f}，比率 {ratio['比率合计']:+.2f}，交互 {ratio['交互合计']:+.2f}。"
        if zh else
        f"Average order value (revenue / orders) moved from CNY {ratio['基期总比率']:.2f} to CNY {ratio['当期总比率']:.2f}, "
        f"a change of {ratio['总变化']:+.2f}: structure {ratio['结构合计']:+.2f}, rate {ratio['比率合计']:+.2f}, "
        f"interaction {ratio['交互合计']:+.2f}."
    )
    head = ["品类", "变化（元）", "贡献度", "绝对变动占比"] if zh else ["Category", "Change (CNY)", "Contribution", "Abs. change share"]
    cat_rows = [[r["维度值"], _num(r["变化量"], True), f"{r['贡献度']:.2%}", f"{r['绝对变动占比']:.2%}"] for r in rows(cat)]
    names = {
        "reconcile": ("分渠道变化加总等于总变化（reconcile）", "Channel changes add up to the total change (reconcile)"),
        "closes": ("各组拆解都闭合（every-decomposition-closes）", "Every breakdown closes (every-decomposition-closes)"),
        "shares": ("分渠道贡献度加总等于 100%（contribution-shares）", "Channel contributions add up to 100% (contribution-shares)"),
        "chart": ("主图各步加总等于净变化（main-chart）", "Main chart steps add up to the net change (main-chart)"),
    }
    evidence = []
    for key, fname in (("reconcile", "chk_reconcile"), ("closes", "chk_closes"), ("shares", "chk_shares"), ("chart", "chk_main_chart")):
        o = read(fname)
        evidence.append({"核对项": names[key][0 if zh else 1], "期望值": o["want"], "实算值": o["got"], "差值": o["gap"],
                         "是否对上": o["closed"]})
    return {
        "标题": (f"演示店：{cur[0]} 至 {cur[1]} 的营收变化（对比去年同期）" if zh
                 else f"Demo shop: revenue change, {cur[0]} to {cur[1]} (against the same weekdays a year earlier)"),
        "章节": [
            {"小标题": "这一周的数字" if zh else "The week in numbers", "正文": text,
             "图": [{"类型": "瀑布", "标题": "各渠道对营收变化的贡献" if zh else "Revenue change by channel", "单位": unit,
                    "基期": ch["总基期"], "当期": ch["总当期"],
                    "步": [{"标签": r["维度值"], "数值": r["变化量"]} for r in rows(ch)]}]},
            {"小标题": "按品类和客户类型" if zh else "By category and customer type", "正文": by_text,
             "表格": [{"表头": head, "行": cat_rows}],
             "图": [{"类型": "条形", "标题": "各客户类型的营收变化" if zh else "Revenue change by customer type",
                    "行": [{"标签": r["维度值"], "数值": r["变化量"], "占比": r["绝对变动占比"]} for r in rows(cust)]}]},
            {"小标题": "客单价" if zh else "Average order value", "正文": aov_text},
        ],
        "核对证据": evidence,
    }


def form(ws: Path = WS, tables: Path | None = None, *, write_tracked: bool = True) -> dict:
    """Run the flow and return the facts (also saved as <workspace>/flow/facts.json)."""
    tables = tables or HERE / "tables"
    ws = Path(ws)
    answers = _load_answers(HERE / "answers.yaml")
    steps = []
    build_tables.main(tables)
    if ws.exists():
        shutil.rmtree(ws)
    d = intake.init([tables], ws, lang="zh")
    steps.append("init")
    flow = ws / FLOW
    flow.mkdir(parents=True, exist_ok=True)
    _write_json(flow / "step1_init.json", d)
    # What answers.yaml says goes to confirm. A ratio metric marked yes there stays proposed (no error): the formula
    # pack's ratios are never confirmed by this script.
    out = intake.confirm(ws, answers, today=DEMO_DAY)
    steps.append("confirm")
    _write_json(flow / "step2_confirm.json", out)
    spec = yaml.safe_load((HERE / "proposals.yaml").read_text(encoding="utf-8"))
    proposed = intake.propose(ws, HERE / spec["doc"], spec["items"], today=DEMO_DAY)
    steps.append("propose")
    # Evidence only: a workspace with problems is listed, not stopped. A check that crashed (non-zero exit and no problem
    # list on stdout) is not "no problems": it is an error report.
    code, checked, err = _cli(["check", "workspace", "--workspace", str(ws)], flow / "step3a_check_ws.json", ws)
    if code != 0 and not (isinstance(checked, dict) and "problems" in checked):
        detail = ((err or json.dumps(checked, ensure_ascii=False)) if (err or checked) else "no output")[:300]
        raise RuntimeError(f"aib check workspace exited {code} and printed no problem list: {detail}")
    steps.append("check_workspace")
    problems = (checked or {}).get("problems", [])

    model = Workspace(ws)
    calc = {}
    for c in CALCS:
        seg = model.segments(c["metric"], c["dimension"], BASE, CURRENT)
        if c["kind"] == "add":
            head, rows = ADD_HEAD, [[c["dimension"], k, *v] for k, v in seg.items()]
            argv = ["calc", "add", "--input"]
        else:
            head, rows = RATIO_HEAD, [[c["dimension"], k, *v] for k, v in seg.items()]
            argv = ["calc", "ratio", "--mode", "three_term", "--relative", "--input"]
        _write_csv(flow / f"{c['id']}.csv", head, rows)
        res = _must(argv + [str(flow / f"{c['id']}.csv")], flow / f"{c['id']}.out.json", ws)
        calc[c["id"]] = {**c, "input": f"{FLOW}/{c['id']}.csv", "output": f"{FLOW}/{c['id']}.out.json",
                         "closed": res["closed"], "rows": len(res["rows"]),
                         "total_change": res.get("总变化量", res.get("总变化"))}
    steps.append("calc")

    read = lambda n: json.loads((flow / f"{n}.out.json").read_text(encoding="utf-8"))  # noqa: E731
    channel = read("calc_add_channel")
    _write_json(flow / "chk_closes.in.json", {"results": [
        {"label": f"{c['kind']}:{c['dimension']}", "closed": read(c["id"])["closed"],
         "closure_gap": read(c["id"])["closure_gap"]} for c in CALCS]})
    _write_json(flow / "chk_shares.in.json", {"shares": [r["贡献度"] for r in channel["rows"]]})
    _write_json(flow / "chk_main_chart.in.json", {"net_change": channel["总变化量"],
                                                  "steps": [{"value": r["变化量"]} for r in channel["rows"]]})
    _write_json(flow / "chk_reconcile.in.json", {"got": model.total("revenue", CURRENT) - model.total("revenue", BASE),
                                                 "want": channel["总变化量"]})
    for name, sub in (("chk_closes", "every-decomposition-closes"), ("chk_shares", "contribution-shares"),
                      ("chk_main_chart", "main-chart"), ("chk_reconcile", "reconcile")):
        _must(["check", sub, "--file", str(flow / f"{name}.in.json")], flow / f"{name}.out.json", ws)
    steps.append("check")

    cur, base = _iso(CURRENT), _iso(BASE)
    ref = "calc_add_channel.out.json"
    # netpage reads every finding: it needs an id, and a source as a mapping (kind, ref, date).
    src = {"kind": "data", "ref": ref, "date": DEMO_DAY.isoformat()}
    notes = {"findings": [
        {"observation": (
            f"{cur[0]} 至 {cur[1]} 营收 {_num(channel['总当期'])} 元，对比去年同期（{base[0]} 至 {base[1]}）{_num(channel['总基期'])} 元，"
            f"变化 {_num(channel['总变化量'], True)} 元。"), "id": "finding_week_zh", "source": src, "lang": "zh"},
        {"observation": (
            f"Revenue {cur[0]} to {cur[1]}: CNY {_num(channel['总当期'])}, against CNY {_num(channel['总基期'])} for "
            f"{base[0]} to {base[1]}; change CNY {_num(channel['总变化量'], True)}."), "id": "finding_week_en", "source": src, "lang": "en"},
    ]}
    _write_json(flow / "note.in.json", notes)
    _must(["note", "--workspace", str(ws), "--file", str(flow / "note.in.json")], flow / "step5_note.out.json", ws)
    steps.append("note")

    for lang in ("zh", "en"):
        _write_json(ws / f"report_blocks.{lang}.json", _blocks(flow, lang))
    drawn = _must(["draw", "--workspace", str(ws), "--lang", "both", "--out", str(ws / REPORTS)], flow / "step6_draw.out.json", ws)
    steps.append("draw")

    summary = intake.formation(ws)
    facts = {"draft": d, "confirm": out, "problems": problems, "proposed": proposed, "formation": summary,
             "flow": {"steps": steps, "window": {"current": cur, "base": base, "base_kind": "yoy"}, "calc": calc,
                      "checks": {n: {"input": f"{FLOW}/{n}.in.json", "output": f"{FLOW}/{n}.out.json",
                                     "closed": read(n)["closed"]}
                                 for n in ("chk_closes", "chk_shares", "chk_main_chart", "chk_reconcile")},
                      "note": f"{FLOW}/step5_note.out.json",
                      "draw": {"output": f"{FLOW}/step6_draw.out.json", "reports": REPORTS,
                               "sections": drawn["sections"], "charts": drawn["charts"], "problems": drawn["problems"]}}}
    _write_json(flow / "facts.json", facts)
    if write_tracked:
        (HERE / "formation.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        for lang in ("zh", "en"):
            name = "formation.zh.md" if lang == "zh" else "formation.md"
            (HERE / name).write_text(formation_report.render(ws, ROOT / "demo" / "store" / "workspace", facts, lang), encoding="utf-8")
        print(f"formed {ws}; {summary['counts']}; reports: formation.md, formation.zh.md")
    else:
        print(f"formed {ws}; {summary['counts']}; site build (no tracked capture rewrite)")
    return facts


def main(ws: Path = WS, tables: Path | None = None, *, write_tracked: bool = True, runs=None) -> Path:
    """Run the intake demo and return the workspace path.

    The workspace holds the formed files plus report_blocks.zh.json / report_blocks.en.json, so a caller can run
    `aib.reportpage.draw(workspace, lang="both")` itself. `runs` is accepted and ignored, with a DeprecationWarning (there are no run folders now).

    `write_tracked=True` (CLI default) refreshes tracked capture files under demo/intake/.
    Site generation passes `write_tracked=False` and a temp workspace so a build does not rewrite tracked files.
    """
    if runs is not None:
        warnings.warn("run_intake.main(runs=...) is ignored: the new flow makes no run folders; drop the argument",
                      DeprecationWarning, stacklevel=2)
    form(ws, tables, write_tracked=write_tracked)
    return Path(ws)


if __name__ == "__main__":
    main()
