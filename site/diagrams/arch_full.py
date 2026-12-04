#!/usr/bin/env python3
"""Build the full architecture diagrams (HTML, then rendered to PNG).

Run from this folder:

    python3 arch_full.py
    node render_arch_full.mjs
    python3 compress_png.py

Writes HTML under /tmp/arch_full_build/ (override with ARCH_HTML_DIR) and PNG under site/assets/:
arch_full.{zh,en}.png (full diagram, 1280 CSS px wide, rendered at 1.5x) and
arch_full.{intake,steps,loops,plan}.{zh,en}.png (460 CSS px wide section images, rendered at 2x).
compress_png.py then reduces them to a 64-colour palette.
Replaces the earlier flow-line figure on the homepage and in the READMEs.
"""
import os
from pathlib import Path

DIAG = Path(__file__).resolve().parent
ASSETS = DIAG.parent / "assets"
HTML_DIR = Path(os.environ.get("ARCH_HTML_DIR", "/tmp/arch_full_build"))

# Status keys: present / partial / planned / unverified


def badge(status, lab):
    return f'<span class="badge {status}">{esc(lab)}</span>'


def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def pills(names):
    return "".join(f'<span class="pill">{esc(n)}</span>' for n in names)


def card(c, st_lab):
    st = c["status"]
    layers = []
    for ly in c["layers"]:
        extra = badge(ly["status"], st_lab[ly["status"]]) if ly.get("status") and ly["status"] != st else ""
        layers.append(
            f'<div class="layer"><span class="k">{esc(ly["k"])}</span>{extra}'
            f'<span class="d">{esc(ly["d"])}</span></div>'
        )
    title = c["title"]
    if c.get("code"):
        title = f'<span class="code">{esc(c["code"])}</span>{esc(c["title"])}'
    else:
        title = esc(title)
    cls = "card" + (f" {st}" if st in ("partial", "planned", "unverified") else "")
    who = c.get("who_line", "")
    return f'''
    <article class="{cls}">
      <div class="hd"><div class="title">{title}</div>{badge(st, st_lab[st])}</div>
      <p class="detail">{esc(c["detail"])}</p>
      <div class="who">{pills(c["who"])}<span>{esc(who)}</span></div>
      <div class="layers">{"".join(layers)}</div>
    </article>'''


def arrow():
    return '<div class="arr" aria-hidden="true"><span class="shaft"></span><span class="head"></span></div>'


def then_block(text):
    return (
        f'<div class="then"><span class="vshaft"></span><span class="vhead"></span>'
        f'<span class="t">{esc(text)}</span></div>'
    )


def backloop_cells(html_label, then_text):
    return (
        f'''<div class="backloop">
        <div class="track">
          <div class="u"></div>
          <div class="to"><span class="up"></span></div>
        </div>
        <div class="lab">{html_label}</div>
      </div>
      <div class="then then-inline"><span class="vshaft"></span><span class="vhead"></span><span class="t">{esc(then_text)}</span></div>'''
    )


def loop_card(c, st_lab):
    st = c["status"]
    cls = "card loop-card" + (f" {st}" if st in ("partial", "planned", "unverified") else "")
    extra = f'<p class="route">{esc(c["route"])}</p>' if c.get("route") else ""
    return f'''
    <article class="{cls}">
      <div class="hd"><div class="title">{esc(c["title"])}</div>{badge(st, st_lab[st])}</div>
      <p class="detail">{esc(c["detail"])}</p>
      {extra}
    </article>'''


COPY = {
    "zh": {
        "lang": "zh",
        "title": "完整架构图（草稿）",
        "lead": "一次分析按什么顺序走，每个环节做什么、谁做；循环在哪；三层知识落在哪。",
        "note": "状态只表示仓库里能查到的现状。自动选题、打分、改进的循环标为「规划」，没有画成已有。",
        "who_k": "谁做什么",
        "who_v": "脚本算每一个数。AI 定题、跑脚本、和人对话，并把人教的记下来。人确认，发现错了就纠正。",
        "legend_status": "状态",
        "legend_who": "谁做",
        "legend_layer": "三层知识",
        "st": {"present": "有", "partial": "部分", "planned": "规划", "unverified": "未验证"},
        "st_hint": {
            "present": "文档写了，脚本也做或检查",
            "partial": "只做到一部分；或只在 skill 里规定，脚本不强制",
            "planned": "仓库里还没有，只是设想",
            "unverified": "本图未在仓库里找到对应说明",
        },
        "who_names": ["脚本", "AI", "人"],
        "layers_legend": ["skill 自带", "需要人输入", "用着长出来"],
        "intake_label": "分析之前 · 采集",
        "intake_sub": "一家公司或业务做一次，存档复用。每步都是选择题，人确认后才写入。",
        "intake": [
            {
                "title": "认表", "status": "present",
                "detail": "每张表是什么、哪张是主表。",
                "who": ["脚本", "AI", "人"], "who_line": "脚本按形状建议，AI 提问，人确认。",
                "layers": [
                    {"k": "skill 自带", "d": "只看数据形状，不从列名猜。确认前不写入。"},
                    {"k": "需要人输入", "d": "人交来数据表，用选择题确认。"},
                    {"k": "用着长出来", "d": "写入工作目录之后，仍可再改。"},
                ],
            },
            {
                "title": "连表", "status": "present",
                "detail": "表间怎么连，哪张是明细或上一级。",
                "who": ["脚本", "AI", "人"], "who_line": "脚本按覆盖率建议，没有明确答「是」就不连。",
                "layers": [
                    {"k": "skill 自带", "d": "找出对得上的列，带着覆盖率出题。"},
                    {"k": "需要人输入", "d": "人确认连接，以及明细和上一级的从属。"},
                    {"k": "用着长出来", "d": "写入工作目录之后，仍可再改。"},
                ],
            },
            {
                "title": "认字段", "status": "present",
                "detail": "哪些数要分析、日期列、按什么拆。",
                "who": ["脚本", "AI", "人"], "who_line": "脚本出题并给例子，不按列名代填。",
                "layers": [
                    {"k": "skill 自带", "d": "按形状列出候选字段，做成选择题。"},
                    {"k": "需要人输入", "d": "人确认要分析的数、日期和切分。"},
                    {"k": "用着长出来", "d": "写入工作目录之后，仍可再改。"},
                ],
            },
            {
                "title": "建指标", "status": "present",
                "detail": "用确认过的字段，建立指标和公式。",
                "who": ["脚本", "人"], "who_line": "人确认字段后，脚本按模板写出指标和公式。",
                "layers": [
                    {"k": "skill 自带", "d": "按已确认的角色和模板写出公式。"},
                    {"k": "需要人输入", "d": "字段含义、口径和最关心的数由人定。"},
                    {"k": "用着长出来", "d": "写入工作目录之后，仍可再改。"},
                ],
            },
        ],
        "ws_k": "工作目录",
        "ws_d": "一家公司或业务的指标、世界、规则和纠正。采集时建立，解题时复用，纠正时更新。",
        "then_ws": "确认后写入，之后复用",
        "then_steps": "然后，每道题走六步",
        "then_p3": "到 P3",
        "steps_label": "解题 · 六步（P0-P5）",
        "steps_sub": "每道题跑一遍。脚本算每一个数。",
        "steps_row1": [
            {
                "code": "P0", "title": "把问题问清楚", "status": "partial",
                "detail": "哪个指标、怎么比。问清题靠对话，没有专门检查。",
                "who": ["人", "AI", "脚本"], "who_line": "人出本题，AI 对成一次运行，脚本取时间窗。",
                "layers": [
                    {"k": "skill 自带", "d": "同比取 364 天前的同星期。有规则和测试。", "status": "present"},
                    {"k": "需要人输入", "d": "指标、时间窗、基期和过滤由人定。", "status": "present"},
                    {"k": "用着长出来", "d": "问清问题后会留下什么，仓库没有说明。", "status": "unverified"},
                ],
            },
            {
                "code": "P1", "title": "本题数据体检", "status": "present",
                "detail": "数据够不够，有没有明显问题。",
                "who": ["脚本", "人"], "who_line": "脚本做 7 项体检；本题数据由人提供。",
                "layers": [
                    {"k": "skill 自带", "d": "七项：日历、主键、每天条数和金额、两期行数比、单行主导、疑似改名。"},
                    {"k": "需要人输入", "d": "用到的表和这一期的数据由人提供。"},
                    {"k": "用着长出来", "d": "体检后会留下什么，仓库没有说明。", "status": "unverified"},
                ],
            },
            {
                "code": "P2", "title": "数学拆解", "status": "present",
                "detail": "哪块数字变了，脚本算；各项加总等于总数。",
                "who": ["脚本", "人"], "who_line": "脚本计算；口径、切法和异常规则由人定。",
                "layers": [
                    {"k": "skill 自带", "d": "先判异，再按公式和维度拆；该停就停。"},
                    {"k": "需要人输入", "d": "指标口径、切分顺序和异常规则，确认后写入。"},
                    {"k": "用着长出来", "d": "纠正可改已写入的切分顺序和阈值。"},
                ],
            },
        ],
        "steps_row2": [
            {
                "code": "P3", "title": "对上现实原因", "status": "partial",
                "detail": "现实里发生了什么。原因是按证据分档的假设。",
                "who": ["AI", "脚本", "人"], "who_line": "AI 提议并标档；脚本做外部三检；人确认后才算已解释。",
                "layers": [
                    {"k": "skill 自带", "d": "三档：数据已验证、有出处待确认、AI 推断。行业常识仅有类别、只当草稿。", "status": "partial"},
                    {"k": "需要人输入", "d": "业务世界和文档里的原因，确认后才写入。", "status": "present"},
                    {"k": "用着长出来", "d": "纠正可新增、确认或作废原因，也能加别名。", "status": "present"},
                ],
            },
            {
                "code": "P4", "title": "找动作和责任方", "status": "partial",
                "detail": "谁该做什么。没登记就不编负责人，只列变动切片。",
                "who": ["脚本", "人"], "who_line": "脚本列出变动切片；负责人只来自已登记的内容。",
                "layers": [
                    {"k": "skill 自带", "d": "没登记就不编负责人。没有通用的责任说明。"},
                    {"k": "需要人输入", "d": "谁负责什么由人登记。采集写入时动作是空的。"},
                    {"k": "用着长出来", "d": "纠正能补上动作和负责人。"},
                ],
            },
            {
                "code": "P5", "title": "出报告存结论", "status": "present",
                "detail": "写出报告并做三档自检，把结论存下来。",
                "who": ["脚本", "AI", "人"], "who_line": "脚本写报告并自检；AI 先讲结论；人确认或纠正。",
                "layers": [
                    {"k": "skill 自带", "d": "算错拦报告，数据标存疑，证据只参考。与 P1 的 7 项不是同一套。"},
                    {"k": "需要人输入", "d": "人确认结论，发现错了就纠正。"},
                    {"k": "用着长出来", "d": "纠正会写下原话和回归题。自动改进循环仍是规划。", "status": "partial"},
                ],
            },
        ],
        "back_label": '<b>回题</b>（部分）数据不够或问题不成立，回到 P0。',
        "loops_label": "循环在哪",
        "loops_sub": "斜纹卡是只做到一部分的做法。虚线框是规划，没有画进主流程。",
        "loops": [
            {
                "title": "回题", "status": "partial",
                "detail": "P1 发现数据不够或问题不成立，就回到 P0。",
                "route": "P1 → P0。规定写在 skill 里；脚本不会自动停回 P0。",
            },
            {
                "title": "纠正", "status": "present",
                "detail": "人纠正后，记下原话并生成回归用例，之后每次回归都会重跑。",
                "route": "人 → correct → 工作目录和回归题 → 下一题。这是「用着长出来」那一环。",
            },
            {
                "title": "按需问", "status": "partial",
                "detail": "业务知识在答案需要时才问，不是一开始问卷。",
                "route": "解题中间，缺什么再问；可记成一条纠正。只在 skill 里规定，脚本不强制。",
            },
            {
                "title": "文档待确认", "status": "present",
                "detail": "文档里的事件经 propose 进入；人确认前不算已解释。",
                "route": "人给文档 → AI 读并原样摘句 → propose → 人确认。脚本不读文档。",
            },
        ],
        "plan": {
            "title": "自进化", "status": "planned",
            "detail": "自动选题、打分、改进的循环仍是规划，不能当成已经有。",
            "route": "仓库里已有纠正和回归题。自动选题、对照标准打分、再改进知识，这一整圈还没有串起来。未画进上面的主流程。",
        },
        "foot": "草稿，只供讨论。依据是公开仓库里能查到的文档和代码，不是案例数字。",
    },
    "en": {
        "lang": "en",
        "title": "Full architecture (draft)",
        "lead": "The order of one analysis, what each step does and who does it; where the loops are; where the three knowledge layers sit.",
        "note": "Status shows only what the repository supports. The loop of auto-selecting questions, scoring, and improving is marked Planned; it is not drawn as if it already exists.",
        "who_k": "Who does what",
        "who_v": "Scripts compute every number. The AI frames the question, runs the scripts, talks with the person, and records what they teach. The person confirms, and corrects what is wrong.",
        "legend_status": "Status",
        "legend_who": "Who",
        "legend_layer": "Three layers",
        "st": {"present": "Present", "partial": "Partial", "planned": "Planned", "unverified": "Unverified"},
        "st_hint": {
            "present": "Documented, and a script does it or checks it",
            "partial": "Only in part; or a skill rule that no script enforces",
            "planned": "Not in the repository yet; a design only",
            "unverified": "This draft did not find a matching account in the repository",
        },
        "who_names": ["Script", "AI", "Person"],
        "layers_legend": ["Ships with skill", "Person provides", "Grows with use"],
        "intake_label": "Before analysis · Intake",
        "intake_sub": "Once per company or business, then reused. Each step is multiple choice; nothing is written until confirmed.",
        "intake": [
            {
                "title": "Name tables", "status": "present",
                "detail": "What each table is, and which one is the main table.",
                "who": ["Script", "AI", "Person"], "who_line": "The script suggests from shape; the AI asks; the person confirms.",
                "layers": [
                    {"k": "Ships with skill", "d": "From data shape, never from a column name. Nothing is written before confirmation."},
                    {"k": "Person provides", "d": "The person hands over the tables and confirms in questions."},
                    {"k": "Grows with use", "d": "Once written into the workspace, these can still be changed."},
                ],
            },
            {
                "title": "Link tables", "status": "present",
                "detail": "How tables join, and which is the detail or the parent.",
                "who": ["Script", "AI", "Person"], "who_line": "The script suggests joins with coverage; a link is made only after a yes.",
                "layers": [
                    {"k": "Ships with skill", "d": "Finds matching columns and asks, with coverage."},
                    {"k": "Person provides", "d": "The person confirms the joins and which way a hierarchy runs."},
                    {"k": "Grows with use", "d": "Once written into the workspace, these can still be changed."},
                ],
            },
            {
                "title": "Name fields", "status": "present",
                "detail": "Which numbers to analyse, the date column, and how to cut.",
                "who": ["Script", "AI", "Person"], "who_line": "The script asks with examples; it does not pre-fill from names.",
                "layers": [
                    {"k": "Ships with skill", "d": "Lists candidate fields from shape, as multiple-choice questions."},
                    {"k": "Person provides", "d": "The person confirms the measures, the date, and the cuts."},
                    {"k": "Grows with use", "d": "Once written into the workspace, these can still be changed."},
                ],
            },
            {
                "title": "Build metrics", "status": "present",
                "detail": "Build metrics and formulas from the confirmed fields.",
                "who": ["Script", "Person"], "who_line": "After the fields are confirmed, the script writes metrics and formulas from templates.",
                "layers": [
                    {"k": "Ships with skill", "d": "Writes formulas from confirmed roles and a template."},
                    {"k": "Person provides", "d": "Meanings, definitions, and the main number are set by the person."},
                    {"k": "Grows with use", "d": "Once written into the workspace, these can still be changed."},
                ],
            },
        ],
        "ws_k": "Workspace",
        "ws_d": "The metrics, world, rules and corrections of one company or business. Created at intake, reused on each question, updated by corrections.",
        "then_ws": "Written after confirmation, then reused",
        "then_steps": "Then, six steps on each question",
        "then_p3": "To P3",
        "steps_label": "Answering · six steps (P0-P5)",
        "steps_sub": "Run once per question. Scripts compute every number.",
        "steps_row1": [
            {
                "code": "P0", "title": "Frame the question", "status": "partial",
                "detail": "Which metric, and what comparison. Framing is a conversation; no dedicated check.",
                "who": ["Person", "AI", "Script"], "who_line": "The person sets the question; the AI turns it into a run; the script takes the windows.",
                "layers": [
                    {"k": "Ships with skill", "d": "Year-on-year uses the same weekdays 364 days earlier. This rule is tested.", "status": "present"},
                    {"k": "Person provides", "d": "The metric, window, baseline and filters are set by the person.", "status": "present"},
                    {"k": "Grows with use", "d": "The repository does not say what is left behind after framing.", "status": "unverified"},
                ],
            },
            {
                "code": "P1", "title": "Data health check", "status": "present",
                "detail": "Whether the data is enough, and whether anything is obviously wrong.",
                "who": ["Script", "Person"], "who_line": "The script runs seven checks; the person provides this question’s data.",
                "layers": [
                    {"k": "Ships with skill", "d": "Seven checks: calendar, keys, daily volume and value, row ratio, single-row dominance, renames."},
                    {"k": "Person provides", "d": "The tables used, and this period’s data, are provided by the person."},
                    {"k": "Grows with use", "d": "The repository does not say what is left behind after the checks.", "status": "unverified"},
                ],
            },
            {
                "code": "P2", "title": "Math breakdown", "status": "present",
                "detail": "Which slice moved, computed by scripts; the parts add up to the total.",
                "who": ["Script", "Person"], "who_line": "The script computes; definitions, cut order and unusual-change rules come from the person.",
                "layers": [
                    {"k": "Ships with skill", "d": "Judge unusualness first, then break down by formula and dimension; stop where the rules say."},
                    {"k": "Person provides", "d": "Metric definitions, cut order and unusual-change rules are written after confirmation."},
                    {"k": "Grows with use", "d": "A correction can change the cut order and thresholds already written."},
                ],
            },
        ],
        "steps_row2": [
            {
                "code": "P3", "title": "Real-world causes", "status": "partial",
                "detail": "What happened in reality. Causes are hypotheses ranked by evidence.",
                "who": ["AI", "Script", "Person"], "who_line": "The AI proposes and labels the tier; the script runs three external checks; not explained until confirmed.",
                "layers": [
                    {"k": "Ships with skill", "d": "Three tiers: data-verified, sourced to confirm, AI-inferred. Industry knowledge is a category only, a draft.", "status": "partial"},
                    {"k": "Person provides", "d": "The business world and causes from documents are written only after confirmation.", "status": "present"},
                    {"k": "Grows with use", "d": "A correction can add, confirm or retire a cause, and add an alias.", "status": "present"},
                ],
            },
            {
                "code": "P4", "title": "Actions and owners", "status": "partial",
                "detail": "Who should do what. If none is registered, list only the slices that moved; do not invent owners.",
                "who": ["Script", "Person"], "who_line": "The script lists the slices that moved; owners come only from what was registered.",
                "layers": [
                    {"k": "Ships with skill", "d": "Do not invent owners. There is no general account of who usually owns what."},
                    {"k": "Person provides", "d": "Who owns what is registered by the person. Intake writes no actions."},
                    {"k": "Grows with use", "d": "A correction can add actions and owners."},
                ],
            },
            {
                "code": "P5", "title": "Report and store", "status": "present",
                "detail": "Write the report, run three tiers of self-checks, and store the conclusions.",
                "who": ["Script", "AI", "Person"], "who_line": "The script writes the report and self-checks; the AI states the conclusion first; the person confirms or corrects.",
                "layers": [
                    {"k": "Ships with skill", "d": "Arithmetic blocks the report; data flags doubt; evidence is advisory. Not the same set as the seven P1 checks."},
                    {"k": "Person provides", "d": "The person confirms the conclusion, and corrects it when it is wrong."},
                    {"k": "Grows with use", "d": "A correction writes the person’s words and a regression case. The auto-improve loop is still planned.", "status": "partial"},
                ],
            },
        ],
        "back_label": '<b>Back to P0</b> (partial). If the data is insufficient or the question is invalid, go back to P0.',
        "loops_label": "Where the loops are",
        "loops_sub": "Hatched cards are only partly in place. The dashed box is planned and is not drawn into the main flow.",
        "loops": [
            {
                "title": "Back to P0", "status": "partial",
                "detail": "If P1 finds the data insufficient or the question invalid, go back to P0.",
                "route": "P1 → P0. Written in the skill; the script does not automatically return to P0.",
            },
            {
                "title": "Correction", "status": "present",
                "detail": "When the person corrects, their words are stored and a regression case is made; every later regression run replays it.",
                "route": "Person → correct → workspace and regression case → next question. This is the “grows with use” loop.",
            },
            {
                "title": "Ask when needed", "status": "partial",
                "detail": "Business knowledge is asked when an answer needs it, never as an upfront survey.",
                "route": "During a question, ask only what is missing; it can be stored as a correction. Only a skill rule; no script enforces it.",
            },
            {
                "title": "Documents to confirm", "status": "present",
                "detail": "Events from documents enter through propose; they do not count as explained until the person confirms.",
                "route": "The person gives a document → the AI reads it and copies sentences as they are → propose → the person confirms. The script does not read prose.",
            },
        ],
        "plan": {
            "title": "Self-evolution", "status": "planned",
            "detail": "The loop of auto-selecting questions, scoring, and improving is still planned. It must not be treated as if it already exists.",
            "route": "Corrections and regression cases already exist. The full loop of auto-selecting questions, scoring against a standard, and then improving knowledge is not wired up. Not drawn into the main flow above.",
        },
        "foot": "Draft, for discussion only. Based on documents and code that can be found in the public repository, not on case numbers.",
    },
}


def legend(t):
    st = t["st"]
    hints = t["st_hint"]
    items = []
    for key, box in (
        ("present", "box-present"),
        ("partial", "box-partial"),
        ("planned", "box-planned"),
        ("unverified", "box-unverified"),
    ):
        items.append(
            f'<span class="legend-item"><span class="box-demo {box}"></span>'
            f'{badge(key, st[key])} <span>{esc(hints[key])}</span></span>'
        )
    who = " ".join(f'<span class="pill">{esc(n)}</span>' for n in t["who_names"])
    layers = " · ".join(esc(x) for x in t["layers_legend"])
    return f'''
    <div class="legend">
      <span class="group-name">{esc(t["legend_status"])}</span>
      {"".join(items)}
    </div>
    <div class="legend">
      <span class="group-name">{esc(t["legend_who"])}</span>{who}
      <span class="group-name">{esc(t["legend_layer"])}</span><span>{layers}</span>
    </div>'''


def row_of(cards, t, extra="", extra_cls=""):
    parts = []
    for i, c in enumerate(cards):
        if i:
            parts.append(arrow())
        parts.append(card(c, t["st"]))
    cls = "four" if len(cards) == 4 else "three"
    if extra_cls:
        cls += " " + extra_cls
    return f'<div class="row {cls}">' + "".join(parts) + extra + "</div>"


def page(t):
    loops = []
    for i, c in enumerate(t["loops"]):
        if i % 2 == 1:
            loops.append('<div></div>')
        loops.append(loop_card(c, t["st"]))
    return f'''<!DOCTYPE html>
<html lang="{t["lang"]}">
<head>
<meta charset="utf-8">
<title>{esc(t["title"])}</title>
<link rel="stylesheet" href="arch_full.css">
</head>
<body>
<main class="page">
  <h1>{esc(t["title"])}</h1>
  <p class="lead">{esc(t["lead"])}</p>
  <p class="note">{esc(t["note"])}</p>
  <div class="who-banner"><div class="k">{esc(t["who_k"])}</div><div class="v">{esc(t["who_v"])}</div></div>
  {legend(t)}

  <section class="group">
    <div class="glabel">{esc(t["intake_label"])}</div>
    <p class="gsub">{esc(t["intake_sub"])}</p>
    {row_of(t["intake"], t)}
  </section>

  {then_block(t["then_ws"])}
  <div class="workspace"><div class="k">{esc(t["ws_k"])}</div><div class="d">{esc(t["ws_d"])}</div></div>
  {then_block(t["then_steps"])}

  <section class="group">
    <div class="glabel">{esc(t["steps_label"])}</div>
    <p class="gsub">{esc(t["steps_sub"])}</p>
    {row_of(t["steps_row1"], t, extra=backloop_cells(t["back_label"], t["then_p3"]), extra_cls="steps-loop")}
    {row_of(t["steps_row2"], t)}
  </section>

  <section class="group">
    <div class="glabel">{esc(t["loops_label"])}</div>
    <p class="gsub">{esc(t["loops_sub"])}</p>
    <div class="row loops">{"".join(loops)}</div>
  </section>

  <section class="group planned-group">
    <div class="glabel">{esc(t["plan"]["title"])} · {esc(t["st"]["planned"])}</div>
    {loop_card(t["plan"], t["st"])}
    <p class="planned-note"></p>
  </section>

  <p class="foot">{esc(t["foot"])}</p>
</main>
</body>
</html>
'''


def wrap(t, body, narrow=False):
    cls = "page narrow" if narrow else "page"
    return f'''<!DOCTYPE html>
<html lang="{t["lang"]}">
<head>
<meta charset="utf-8">
<title>{esc(t["title"])}</title>
<link rel="stylesheet" href="arch_full.css">
</head>
<body>
<main class="{cls}">
{body}
</main>
</body>
</html>
'''


def linear_steps(t):
    """One-column order for the narrow six-steps section: P0, P1, back-to-P0, P2-P5."""
    seq = t["steps_row1"] + t["steps_row2"]
    parts = []
    for i, c in enumerate(seq):
        if i:
            if i == 2:
                parts.append(f'<div class="backloop"><div class="lab">{t["back_label"]}</div></div>')
            parts.append(arrow())
        parts.append(card(c, t["st"]))
    return '<div class="row three steps-loop">' + "".join(parts) + "</div>"


def part_page(t, part):
    if part == "intake":
        body = f'''
  <h1>{esc(t["intake_label"])}</h1>
  <p class="lead">{esc(t["intake_sub"])}</p>
  {row_of(t["intake"], t)}
  {then_block(t["then_ws"])}
  <div class="workspace"><div class="k">{esc(t["ws_k"])}</div><div class="d">{esc(t["ws_d"])}</div></div>
'''
    elif part == "steps":
        body = f'''
  <h1>{esc(t["steps_label"])}</h1>
  <p class="lead">{esc(t["steps_sub"])}</p>
  {linear_steps(t)}
'''
    elif part == "loops":
        cards = "".join(loop_card(c, t["st"]) for c in t["loops"])
        body = f'''
  <h1>{esc(t["loops_label"])}</h1>
  <p class="lead">{esc(t["loops_sub"])}</p>
  <div class="row loops">{cards}</div>
'''
    elif part == "plan":
        body = f'''
  <h1>{esc(t["plan"]["title"])} · {esc(t["st"]["planned"])}</h1>
  <p class="lead">{esc(t["plan"]["detail"])}</p>
  {loop_card(t["plan"], t["st"])}
  <p class="foot">{esc(t["foot"])}</p>
'''
    else:
        raise ValueError(part)
    return wrap(t, body, narrow=True)


def main():
    HTML_DIR.mkdir(parents=True, exist_ok=True)
    css = DIAG / "arch_full.css"
    (HTML_DIR / "arch_full.css").write_bytes(css.read_bytes())
    for lang in ("zh", "en"):
        t = COPY[lang]
        dest = HTML_DIR / f"arch_full.{lang}.html"
        dest.write_text(page(t), encoding="utf-8")
        print(f"wrote {dest}")
        for part in ("intake", "steps", "loops", "plan"):
            dest = HTML_DIR / f"arch_full.{part}.{lang}.html"
            dest.write_text(part_page(t, part), encoding="utf-8")
            print(f"wrote {dest}")


if __name__ == "__main__":
    main()
