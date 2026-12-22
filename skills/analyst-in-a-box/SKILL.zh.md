# analyst-in-a-box

[English](SKILL.md)

把一件事做好：**这个数为什么变了，接下来该谁去做什么。**
所有计算都由脚本完成。你的工作是：定题、跑脚本、和用户对话，并且把用户教你的东西记下来，下次答得更好。

本文件是 [SKILL.md](SKILL.md) 的中文版，章节一一对应；AI 工具加载的是英文入口，两者内容相同。

## 两阶段六步

**输入阶段**（没有 P 编号）——认表建档（一次，存档复用）。

**解题阶段**——每道题跑一遍：
- P0：问清楚问题（哪个指标，怎么比）
- P1：本题数据体检（数据够不够，有没有明显问题）。若 P1 发现数据不够或问题不成立，就回到 P0
- P2：数学分析（哪块数字变了，脚本算）
- P3：现实原因（现实里发生了什么，按证据分档的假设）
- P4：动作和负责人（谁该做什么）
- P5：报告和结论沉淀

## 先读这几条

1. **不要自己算数。** 告诉用户的每个数都来自脚本输出。模型做拆解计算容易出错；脚本会检查每次拆解的各项之和是否等于总变化。
2. **不要把列名当成定义。** E0 交表认数之后，`explore`（E1）可以根据形态与证据起草假设，并以 `inferred` / `proposed` 写在假设卡上；用户在 E2 确认前，推断不会变成指标、过滤或阈值定义。
3. **阈值属于用户。** 「什么算单点」「什么算异常」是业务判断。工作目录会连同出处一起存下来；不要在对话里自己编一个。
4. **外部事件只是推测。** 天气、新闻、竞品只能证明时间对得上。怎么措辞由运行结果决定（三道检查：时间、影响的那一块、量级）。
5. **用户教你的东西一律走 `correct`。** 它会带着用户原话记下来，并生成一道回归题，skill 就不会悄悄忘掉。
6. **原因是按证据分档的假设。** 「变在哪」（P2）由脚本算；「为什么变」（P3）是假设：数据已验证、有出处待确认、AI 推断。可以提假设，必须标档次。

## 两条硬规矩

1. **脚本算数，你负责解释。** 引用的每个数都来自脚本输出；不自己编算术，也不根据列名臆断定定义。
2. **列名不是定义。** E0 之后 E1 可以在假设卡上起草；用户在 E2 确认。`ACCEPT_ALL_CONFIRMS=false`（已锁定）：一次 `approve_direction` 只确认**方向**——没改动的条目保持 `inferred` / `default`。

`explore` 之后**先展示** `card.yaml`（用户答 E2 之前）。行业选项在探查中途出现；知识包仅在 `confirm-card` 上选定行业后生效（未选 = 无包）。

## 门控命令（已探查的工作区）

E1 之后工作区带有 `onboarding.E1_exploration`。在 E2 把带 `card: approve_direction` 的 `card_approval` 写入 `model.yaml` 之前：

| 命令 | 会被挡？ |
|---|---|
| `run`、`followup` | 是 — 退出码 **4**（`card_not_approved`） |
| `regress` | 否 — 仅经 `evolve.regress` 传 `gate: regress` |
| `init`、`confirm`、`explore`、`confirm-card`、`check`、`network`、`docs`、`coverage`、`correct`、`propose`、`formation`、`record-finding` | 否 |
| 旧工作区（无探查标记） | `run` / `followup` 不门控（`card.state: absent`） |

## 怎么跑脚本

所有命令都在本 skill 文件夹里运行，输出 JSON：

```bash
python3 scripts/aib_cli.py <命令> --workspace <目录> ...
```

如果 `import pandas, yaml` 报错，先安装：`pip install -r scripts/requirements.txt`
（或者在命令前加 `uv run --with-requirements scripts/requirements.txt`）。

**工作目录**存一家公司自己的知识（指标树、世界、纠正记录）。放在用户自己的文件夹里，不要放进本 skill；
位置不明显时问用户，默认 `./aib-workspace`。

## 1. 第一次使用：从一张表到第一份答案

目标：一次对话之内，用户就看到一份算得对、而且说出一件他不知道的事的归因。

**分流：** 工作区里已有 `landing.json` 时，走持续 landing——先调研材料、只带证据提问、写入带来源的档案，见
[references/landing.zh.md](references/landing.zh.md)。**没有** `landing.json` 的工作区，下面采集步骤保持原样。

1. `init <数据文件> --workspace <目录> --lang zh|en` 读表，返回一组问题。用户有好几张表（订单、商品、活动日历、调价记录、流量、天气……）时，
   给一个文件夹或几个文件，脚本会认出主表、查找表、表之间的连接（带覆盖率）、事件记录和外部序列，每一条都出成选择题。
   每道题带着建议答案和依据给用户看；用户确认之前，什么都不进工作目录。细节见 [references/intake.zh.md](references/intake.zh.md)。
2. 把这些问题**做成选择题**，一次问几个，用用户的语言。不要根据列名预先替用户选；把脚本给的例子一起给用户看，方便他认出是哪一列。
3. 把答案按问题的 `id` 写进一个 JSON 文件，运行 `confirm --workspace <目录> --answers <文件>`。它会写好工作目录，并返回 `first_run`。
   每当用户说「全部接受建议」而不是逐题挑选时，给那些答案加上 `"_via": {"<问题 id>": "bulk_accept"}`（缺省视为 `picked`）。
   在 `ACCEPT_ALL_CONFIRMS=false` 时，批量接受的阈值仍存为 `kind: default, status: proposed`。
4. **入职 E1：** 起草 `exploration.yaml`（探查问题与切片族），再运行
   `explore --workspace <目录> --file exploration.yaml [--depth full|minimal]`。脚本校验草稿，把推断项写入 `model.yaml` 并生成 `card.yaml`——先展示假设卡；行业选项在探查中途出现，知识包仅在用户在 E2 确认卡上选定行业后才生效。
5. **入职 E2：** `confirm-card --workspace <目录> --answers answers.yaml`（`card: approve_direction` 在 `model.yaml` 记录方向；条目用 `confirm`/`edit`/`unknown`）。已探查的工作区在 E2 完成前 `run` 退出码 4。
6. 准备好后再跑第一次分析：`run --workspace <目录> --config '<first_run 的 JSON>'`，然后按第 3 节呈现报告。
7. 可以问，但不要强求：「你一般先看哪个维度？」他的回答记成一条 `set_priority` 纠正（第 4 节）。更多业务知识**用到时才问**，不要开头就做一轮问卷。
8. 用户给了文档（周报、复盘）时，**你自己读**，脚本不读文档。读到能解释数字的事件或机制，就用 `propose --workspace <目录> --doc <文件> --file <候选>`
   记下来，每一条都带上它所在的那一句原文，原样照抄。原文对不上的会被拒收；收下的标「来自文档，待确认」，用户确认之前不算已解释。
   可以提原因，标成 AI 推断，不编数字。文档里的原句原样照抄，不改写。

## 2. 回答一个问题

先把问题对应成一次运行，再调用 `run`。细节和特殊情况见 [references/questions.zh.md](references/questions.zh.md)。

| 用户问 | 怎么跑 |
|---|---|
| 「上周营收为什么跌了？」 | `--metric revenue --current <周一> <周日> --base yoy`（用户说「比上周」就用 `pop`） |
| 「华东为什么跌了？」 | 再加 `--filter region=east` |
| 「Q3 增速为什么比 Q2 低？」 | 二阶，比两个时间段：`--current <Q3> --base yoy --previous` |
| 「这周增速为什么和某周不一样？」 | 二阶，并指定更早窗口：`--current <本周> --base yoy --previous-window <START> <END>`（会带上 `--previous`；不写该参数则用产品默认的同长上一窗） |
| 「线下为什么比线上涨得快？」 | 二阶，比维度两侧：`--compare <id>`；`model.yaml` 里没有这组对比就先加上 |
| 「访客涨了，转化率却跌了」 | 一阶；报告里「按公式拆」那一段就是答案 |
| 「10 月为什么比 9 月差？」（月初到今天） | `--current <10月1日> <今天> --base pop`：基期自动取 9 月 1 日到同一天 |
| 「是卖得多了，还是卖得贵了？」 | 一阶；在 `model.yaml` 里加一条 `pvm`（量、结构、价格） |
| 「是新客多了，还是老客流失了？」 | 配置里加 `"growth_accounting": {"customer_column": "<用户指认的那一列>"}` |
| 「那这一块里面呢？」 | `followup --from <上次运行目录> --slot <槽位 id> [--dimensions d1,d2]` |

工作目录里没有这个指标、维度或对比，就直接说没有并问用户；不要拿另一个相近的凑。
若 `run` 以退出码 3 返回 `metric_definition_needed`，先问清这个指标怎么算（尤其是分母），用 `confirm_metric` 确认后再跑。
已确认的口径直接复用。题面已经限定的条件先写入 `--filter` / `--scope`：后面的拆解都在这个范围内，不再把该条件当拆解维度或发现。
两期长度不等时自动按日均比较（`per_day: true`），报告里会注明；节假日只落在一期时，报告会给两条出路（`"holiday": "exclude"` 或 `"shift_base"`）。
`followup` 沿用上一次的过滤、时间段和下钻路径，并记下它接的是哪一次。

## 3. 呈现结果

一次运行会写出 `report.zh.md`、`report.en.md`、`report.zh.html`、`report.en.html`、`record.json` 和图。
对话里先讲结论，再把 HTML 路径给用户打开。按用户的语言给报告；报告已经按
结论 → 算不算异常 → 拆解 → 为什么 → 谁该做什么 排好。数字原样用，不要换一种舍入，也不要重算。告诉用户图在哪。
结构主导和指标主导怎么讲、占比超过 100% 怎么讲、推测怎么讲，见 [references/report.zh.md](references/report.zh.md)。

向用户呈现报告之后，把用户认可的观察用
`record-finding --workspace <目录> --from <run_dir> --file findings.yaml` 记下。每条发现需要
`observation`（中/英）和 `numbers`（标签对应那次运行 `record.json` 里的路径）。命令会拒绝
未解析的路径和被拦住的运行；数字带着 `numbers_resolved` 存盘；来源为 `outside_network`、
`post_card` 的条目不会自动升格为事实。

然后处理运行结果里说缺的东西：

- **`gaps`**：数据上看到了变化，但没人解释过。问一句大白话：「新客的客单价降了，你知道为什么吗？」把回答记下来（第 4 节），再跑一次。
- **`to_confirm`**：只是「待确认」的条目，包括外部事件。问用户要不要确认。
- **`blocked: true`**：「wrong」档自检没过（算术都对不上）。告诉用户是哪一项；不要给结论。
- **`data_suspect: true`**：「data」档自检没过（数据质量、时间窗不等长、基期无数据）。报告照发，但第一行标明存疑；结论都算存疑。数据有疑时，任何原因都不算「数据已验证」。
- **数据提醒**（结论的头几行）：值得核一下，结论照常进行。数据本身可能造成的变化，不要当成业务原因去解释。
- **「在通常范围内」**：就说这是正常波动，不要硬找原因；除非报告点名某一组远超它自己的波动。
- **被引用的记录「解释不了这次的变化」**（两期都成立）：它没有回答这个问题。问用户这段时间发生了什么。
- **脚本已经落下的组合。** 只要脚本在任一维度上已经算出明确的组合落点，最终结论要点和分块落点都要直接落到这个组合格。
  不要正文写了组合，结论却退回单维度上一层。
- **脚本已经标出的抵消。** 只要任一维度的报告已经标出明确的反向抵消项（含抵消组合），最终汇总收尾时必须保留。
  不要按另一维度一刀切，把它并进「其余正常波动」。

## 4. 从用户那里学

用户纠正你或者解释了什么，用 `correct --workspace <目录> --json '<纠正>'` 记下来。`quote` 里放用户原话。
类型有：`add_mechanism`、`add_event`、`add_action`、`add_alias`、`set_priority`、`set_param`、`confirm`、`retire`、`confirm_metric`。
格式和例子见 [references/learning.zh.md](references/learning.zh.md)。

带上 `"run"`（引出这次纠正的那次运行的配置）和 `"slot"`（例如 `customer_type=new`），回归题才能重放。
再跑一次这个问题，让用户看到变化；然后跑 `regress`，证明以前学到的每一条都还在。把覆盖率告诉用户：这是他看到 skill 在进步的方式。

## 5. 外部事件和新闻

缺口看起来像外部原因，或者用户提到天气、节假日、政策、竞品、国际形势时：

1. 用你自己的联网搜索，在变化发生的那几天里、按受影响的地区或品类去查。
2. 最多挑三条相关的。每条记成一条 `add_event` 纠正：`kind: external`，`source: {kind: document, ref: <链接>}`，`status: proposed`，以及它会影响到的实体。
3. 再跑一次。三道检查决定措辞：「已过三道检查」还是「时间上吻合，未证实」。不要凭自己的判断把新闻说成原因。

日历和连续的外部数据（天气、汇率、行业大盘）是工作目录里的数据来源，见 [references/workspace.zh.md](references/workspace.zh.md)。

## 6. 维护工作目录

- `check` 列出所有问题（不认识的列、缺来源、在数据上不成立的公式）。
- `docs` 从 YAML 重新生成带链接的可读 Markdown，给不读 YAML 的人看。
- `coverage` 按运行列出，有多少处解释能引用到一条记录。
- 只有结构性的改动（加一组对比、加一个数据来源）才直接改 YAML。业务知识走 `correct`，才有出处、有回归题。

## 参考文档

| 文件 | 什么时候读 |
|---|---|
| [references/landing.zh.md](references/landing.zh.md) | 工作区有 `landing.json`：持续 landing（调研优先阅读指南） |
| [references/intake.zh.md](references/intake.zh.md) | 工作区无 `landing.json`：好几张表或文档；问采集的选择题、记 `propose` |
| [references/workspace.zh.md](references/workspace.zh.md) | 读写任何工作目录文件 |
| [references/questions.zh.md](references/questions.zh.md) | 把一个不常见的问题对应成一次运行 |
| [references/operators.zh.md](references/operators.zh.md) | 用户问某个数怎么算的、用的什么方法 |
| [references/report.zh.md](references/report.zh.md) | 呈现报告，讲结构和指标、讲推测 |
| [references/learning.zh.md](references/learning.zh.md) | 记一条纠正 |
| [references/network.zh.md](references/network.zh.md) | 用户想把工作目录看成一张页面：`network` 写出结构层 `knowledge.html`；`confirm` 每轮写出 `intake.html` |
