"""golden dataset 自进化循环图（草稿）。运行：python3 golden_loop.py → ../assets/golden_loop.png

状态依据：仓库 main@2f41397。
术语与设计总图统一：已有 / 部分 / 规划中（不再使用「没有」）。
"""
from pathlib import Path
from style import *

OUT = Path(__file__).resolve().parent.parent / "assets" / "golden_loop.png"
W, H = 1640, 1010
fig, ax = canvas(W, H)
PX = 100 / 72


def cw(f):
    return f * PX


ax.text(40, 972, "golden dataset 自进化循环（规划中，草稿）：程序打分，AI 出提案，人审核，通过的才进知识", fontsize=19, fontweight="bold", color=INK, va="center")
ax.text(40, 938, "golden dataset 是一组带标准答案的题，用来给系统打分。框的底纹表示仓库现状（已有 / 部分 / 规划中）。依据：公开仓库 analyst-in-a-box main@2f41397。整条循环在仓库里还没有串起来。",
        fontsize=10.5, color=SUB, va="center")

NW, NH = 400, 240
COLX = [50, 620, 1190]
ROWY = {"top": 590, "bot": 250}

nodes = {
    1: dict(col=0, row="top", title="① 选几道题", actor="人", st="部分",
            body="从现有题里挑一批，写成选题清单：题面、运行配置、标准答案放在哪。",
            now="题有：5 道埋因题、15 道陷阱题、6 个未参与调参的种子（held-out，用来检查规则是不是只对调参用的那一家店成立）。统一的选题清单格式：规划中。",
            path="demo/store/planted.yaml\ntests/test_adversarial.py\ntests/test_heldout.py"),
    2: dict(col=1, row="top", title="② 跑 AIB，对照标准答案打分", actor="程序", st="部分",
            body="逐题运行，逐条比对期望，汇总成一份打分结果。",
            now="逐条比对有（answer_key.check、judge）。结果只体现为 pytest 的通过或失败和打印，没有落盘的打分表。",
            path="demo/store/answer_key.py\ntests/test_demo_store.py"),
    3: dict(col=2, row="top", title="③ 总结成「知识变更提案」", actor="AI", st="规划中",
            body="每个失败或差异一页一条：哪题、错在哪、建议改哪条知识、证据位置。",
            now="规划中。相近的是 intake.propose：输入是文档，不是失败的题，且直接写进 world.yaml 并标「待确认」。",
            path="skills/analyst-in-a-box/scripts/aib/intake.py"),
    4: dict(col=2, row="bot", title="④ 人工审核", actor="人", st="部分",
            body="逐条选通过、驳回或改写，并留下审核记录。",
            now="记录的状态有（待确认、已确认、作废，由 correct 的 confirm、retire 改）。提案队列和审核记录：规划中。",
            path="scripts/aib/evolve.py\nreferences/learning.zh.md"),
    5: dict(col=1, row="bot", title="⑤ 合入知识，新增回归题", actor="程序", st="已有",
            body="通过的提案转成一条 correct，写进 world、model 或 rules，并生成回归题（一条小检查：重跑后，教过的东西是否还在）。",
            now="已有，仅 correct 命令。支持 8 种纠正类型。AI 的提案要先转成这种 JSON 才能进来。",
            path="scripts/aib/evolve.py  apply()\n<workspace>/regressions/*.yaml"),
    6: dict(col=0, row="bot", title="⑥ 回归对比进步或退步", actor="程序", st="部分",
            body="重放全部回归题和选题清单，与上一轮的结果对比。",
            now="regress 重放回归题有。跨轮对比和历史打分：规划中；coverage 只列各次运行的覆盖率。",
            path="scripts/aib/evolve.py  regress()\nscripts/aib/cli.py  coverage"),
}
LAB = {"已有": "已有", "部分": "部分", "规划中": "规划中"}

for n, d in nodes.items():
    x, y = COLX[d["col"]], ROWY[d["row"]]
    d["x"], d["y"] = x, y
    status_box(ax, x, y, NW, NH, d["st"], rounding=10, lw=1.7)
    ax.text(x + 14, y + NH - 26, d["title"], fontsize=14.5, fontweight="bold", color=INK, va="center")
    ax.text(x + 14, y + NH - 54, "执行：" + d["actor"], fontsize=10, color=TEAL, fontweight="bold", va="center")
    pill(ax, x + NW - 10, y + NH - 8, LAB[d["st"]], d["st"], size=9.5)
    yy = y + NH - 82
    for ln in wrap(d["body"], (NW - 28) / cw(10.5)):
        ax.text(x + 14, yy, ln, fontsize=10.5, color=INK, va="center"); yy -= 19
    yy -= 6
    ax.text(x + 14, yy, "现状", fontsize=9.4, color=TEAL, fontweight="bold", va="center"); yy -= 18
    for ln in wrap(d["now"], (NW - 28) / cw(9.8)):
        ax.text(x + 14, yy, ln, fontsize=9.8, color=INK if d["st"] != "规划中" else SUB, va="center"); yy -= 17
    for k, ln in enumerate(d["path"].split("\n")):
        ax.text(x + 14, y + 12 + (d["path"].count("\n") - k) * 14, ln, fontsize=8.6, color=SUB, va="center", family="Noto Sans Mono CJK SC")

def mid_y(n): return nodes[n]["y"] + NH / 2
def right(n): return nodes[n]["x"] + NW
def left(n): return nodes[n]["x"]


def harrow(a, b, label, rightward=True):
    xa = right(a) if rightward else left(a)
    xb = left(b) if rightward else right(b)
    y = mid_y(a) - 10
    arrow(ax, (xa + 3, y), (xb - 3, y), lw=1.8, ms=13)
    cx = (xa + xb) / 2
    lines = wrap(label, 138 / cw(9.2))
    for k, ln in enumerate(lines):
        ax.text(cx, y + 18 + (len(lines) - 1 - k) * 15, ln, fontsize=9.2, ha="center", va="center", color=INK)


harrow(1, 2, "选题清单：题面、运行配置、标准答案位置")
harrow(2, 3, "打分结果：逐题通过或失败，差在哪")
harrow(4, 5, "已批准的提案，转成 correct 的 JSON", rightward=False)
harrow(5, 6, "新知识加新回归题", rightward=False)

# ③ → ④
x3 = nodes[3]["x"] + NW / 2
y_top, y_bot = nodes[4]["y"] + NH, nodes[3]["y"]
arrow(ax, (x3, y_bot - 3), (x3, y_top + 3), lw=1.8, ms=13)
ax.add_patch(FancyBboxPatch((x3 - 300, (y_top + y_bot) / 2 - 22), 280, 44, boxstyle="round,pad=0,rounding_size=6",
                            fc="white", ec=INK, lw=1.4, zorder=6))
ax.text(x3 - 160, (y_top + y_bot) / 2 + 8, "AI 只出提案，不直接改知识", fontsize=10.8, fontweight="bold", ha="center", va="center", zorder=7)
ax.text(x3 - 160, (y_top + y_bot) / 2 - 11, "提案存成单独的文件，审核通过前不碰工作目录", fontsize=8.8, color=SUB, ha="center", va="center", zorder=7)
ax.text(x3 + 14, (y_top + y_bot) / 2, "知识变更提案\n（一页一条）", fontsize=9.2, va="center", ha="left")

# ⑥ → ①
x6 = nodes[6]["x"] + NW / 2
y6top, y1bot = nodes[6]["y"] + NH, nodes[1]["y"]
arrow(ax, (x6, y6top + 3), (x6, y1bot - 3), lw=1.8, ms=13)
ax.text(x6 + 14, (y6top + y1bot) / 2 + 12, "进步和退步清单", fontsize=9.2, va="center", ha="left")
ax.text(x6 + 14, (y6top + y1bot) / 2 - 8, "→ 决定下一轮选哪些题", fontsize=9.2, va="center", ha="left")

ax.text(620, 850, "标准答案来源：demo/store/planted.yaml 的 expected（5 道）；tests/test_adversarial.py 里每道题的期望行为（15 道）", fontsize=9.6, color=SUB, va="center")

notes = [
    "整条循环在仓库里还没有串起来：现有的是 ⑤（纠正后出回归题，仅 correct 命令）的一部分，以及 ①② 里的题和比对，分散在 demo/ 和 tests/ 里。",
    "「选几道题」由使用者为自己的店选，还是由维护者为评测集选，仓库里还没有写明。",
]
for k, s in enumerate(notes):
    ax.text(40, 168 - k * 28, s, fontsize=10.4, color=SUB, va="center")
legend(ax, 40, 80, [("已有", "已有：仓库里有对应的文档或代码"), ("部分", "部分：只有一部分，或相近但不等同"), ("规划中", "规划中：仓库里还没有")])
ax.text(40, 40, "这张图是草稿。", fontsize=10.4, color=SUB, va="center")

OUT.parent.mkdir(exist_ok=True)
fig.savefig(OUT, dpi=150, facecolor=PAPER)
print("wrote", OUT)
