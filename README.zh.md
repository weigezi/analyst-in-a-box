# analyst-in-a-box

[English](README.md) · [在线演示](https://weigezi.github.io/analyst-in-a-box/) · [安装](#安装) · [试用者说明](docs/trial.zh.md)

<p align="center">
  <img src="site/assets/hero.zh.svg" width="100%" alt="analyst-in-a-box：交几张表，AI 学会你的业务；问它「这个数为什么变了」，它拆开找到原因、说清谁该处理，交出报告。">
</p>

交几张表，AI 先学会你的业务。之后问它「这个数为什么变了」，它拆开找到原因，说清谁该去处理，交出一份报告。

<details>
<summary>完整架构图（点开）</summary>

![采集四步：认表、连表、认字段、建指标](site/assets/arch_full.intake.zh.png)

![六步，以及回题循环（部分）](site/assets/arch_full.steps.zh.png)

![四个循环：回题、纠正、按需问、文档待确认](site/assets/arch_full.loops.zh.png)

![自进化循环仍是规划](site/assets/arch_full.plan.zh.png)

[查看完整大图（一张）](site/assets/arch_full.zh.png)

</details>

**希望用一套架构，以极低成本，把现成的 AI 锻炼成分析师。**

把订单、商品、流量、活动这类表放进一个文件夹，回答脚本列出的选择题，现成的 AI 工具就能先走完**入职**（交表认数 → 问答探查 → 确认建网），再按六步完成每次「这个数为什么变了，接下来该谁去做什么」的分析（问清问题 → 数据体检 → 数学拆解 → 对上现实 → 动作和责任方 → 出报告）。不另训模型。极低成本是目标，还没有被证明。

## 两个起点假设

- **底子。** 分析师入行前，已经会哪些基础知识。
- **入职。** 进入一个新业务、新公司时，会经历什么、要学什么。

## 三层知识

一个人从 0 到能做这样的分析，知识从三处来：

1. **skill 自带。** 常识和方法论，加上脚本和检查。
2. **需要人输入。** 数据、列含义和口径、业务世界、责任人。
3. **用着长出来。** 纠正、规则、回归题，会随使用写进这家公司或业务的工作目录。把选题、打分、再改进串成循环，仍是规划中。

**入职（umbrella，不是第四个分析阶段）：** **交表认数**（`init` + `confirm`：认表、连表、认字段、建指标）→ **问答探查**（`explore`：探查问题、切片族、一张分解假设卡，行业选项在探查中途出现）→ **确认建网**（`confirm-card` 且 `card: approve_direction`：**一次确认方向**，不是逐条确认事实；行业包仅在用户选定行业后套用，未选 = 无包）。每一道门都要人确认后才写入。

**六步，每道题一次。** 问清问题、数据体检、数学拆解（数学拆解把确认建网得到的网络当作**优先路径，不是边界**）、对上现实、动作和责任方、出报告。

**两条硬规矩。** 脚本算每一个数；AI 只解释和提议，不自己编算术。列名不是定义：问答探查可以把假设起草在卡上，标 `inferred` / `proposed`；用户在确认建网之前，它们不会变成指标、过滤或阈值（`ACCEPT_ALL_CONFIRMS=false` 已锁定：整张卡只确认方向）。

**网络外。** 探查过的工作区每次运行都会核对路线没切到的单列、记残差集合 A–E，报告里一定有「网络外核对」。标题和结论只写网络内的切分；网络外的数字一律标「网络外，未经口径验证」。

**四个循环。** 回题（部分）、纠正、按需问（部分）、文档待确认。标「部分」的只在 skill 里规定，脚本不强制。

**自进化。** 自动选题、打分、改进仍是规划。结构说明在[项目网站](https://weigezi.github.io/analyst-in-a-box/)。

**状态标记。** *有*：文档写了，脚本也做或检查。*部分*：只做到一部分，或只在 skill 里规定、脚本不强制。*规划*：仓库里还没有。*未验证*：仓库里没找到说明。「脚本、AI、人」标签说明谁做这一步。

## 为什么能成

**这是设计依据，不是已被证明的效果。** 下面四条是草稿。

- **脚本算数。** 报告里的每个数字由脚本算出；skill 规定 AI 不自己算，目前没有检查去核对。
- **拆解可加总。** 拆解的各项加起来等于总变化；对不上，报告会被拦下。
- **原因带出处。** 每条原因都是带出处的记录；没有原因的地方会标明。
- **纠正留回归。** 人纠正一次，会留下一道回归题，用来检查教过的东西还在不在。


<a id="安装"></a>
## 安装

需要：

- 一个能加载 Agent Skills（带 `SKILL.md` 的文件夹）、并且能用终端的 AI 工具；
- Python 3.10 或以上。缺 `pandas`、`pyyaml`、`openpyxl` 时，AI 工具会自己装；读 DuckDB 文件时另需 `duckdb`。

安装：

```bash
npx skills add weigezi/analyst-in-a-box
```

没有 `npx` 时，把仓库里的 `skills/analyst-in-a-box/` 整个文件夹复制进你的 AI 工具的 skills 目录。

第一次使用：把订单表（CSV、Excel、SQLite 或 DuckDB，至少要有一列日期、一列金额）的路径交给 AI 工具，问一句：

> 这是我们的订单表（路径）。上周营收为什么跌了？

它会逐列问你每一列是什么，拿不准一列能不能直接相加时会停下来问。回答完，同一次对话里给出第一份报告，并在工作目录里留下指标树、业务世界描述和纠正记录。

不想先用自己的数据：克隆仓库，把 `demo/public/data/invoices.csv.gz`（一家英国网店 2010 到 2011 年的发票，UCI Online Retail，CC BY 4.0）交给 AI 工具，问「2011 年 10 月 3 日那一周营收为什么变了？」。

在终端里直接用：

```bash
python3 skills/analyst-in-a-box/scripts/aib_cli.py init 你的数据.csv --workspace ./aib-workspace
```

如果默认的 `python3` 低于 3.10（macOS 自带的是 3.9），按下面的方式改用 3.10：在 `skills/analyst-in-a-box/` 目录下执行 `uv run --python 3.10 --with-requirements scripts/requirements.txt python scripts/aib_cli.py ...`。

## 复现

仓库的测试和演示站需要 Python 3.11 或以上，用 [uv](https://docs.astral.sh/uv/) 跑：

```bash
git clone --depth 1 https://github.com/weigezi/analyst-in-a-box
cd analyst-in-a-box
uv run --frozen pytest -q
```

`--frozen` 不改动 `uv.lock`。

只复现评测相关的四个文件，并看到汇总打印：

```bash
uv run --frozen pytest -q -s tests/test_demo_store.py tests/test_adversarial.py tests/test_heldout.py tests/test_public.py
```

通过时，终端会打印未参与调参的种子（held-out）找回了几道题，以及陷阱题的误报率和漏报率。现有测试记载：6 个未参与调参的种子、每家 5 道题，30 个埋下的原因全部找回；15 道陷阱题误报 0、漏报 0。

交付前检查里，`base_has_data` 表示对比窗口本身为空（没有行，或比率的分母合计为 0）。始终查本期与基期；带 `previous: true` 时还查上期与上期的基期。本期与基期都空时，标题写明两者。某一个维度切不出来记在 `cut_errors`（基期窗口为空时显示为跳过），避免附录表里还有基期数时正文却说整个基期没数据。空窗时，数据质量说明（例如按月源配非整月窗口）仍留在报告正文。

各项评测对应的文件：

| 评测 | 文件 | 内容 |
|---|---|---|
| 演示店的 5 道埋因题 | `demo/store/planted.yaml`、`demo/store/answer_key.py`、`tests/test_demo_store.py` | 数据由 `demo/store/generate.py` 生成（随机种子 20261030） |
| 未参与调参的种子（held-out，用来检查规则是不是只对调参用的那一家店成立） | `tests/test_heldout.py` | 种子 101 到 106，重新生成六家店，重跑 5 道题 |
| 陷阱题 15 道 | `tests/test_adversarial.py`、`tests/synth.py` | 12 道没埋原因，3 道埋了原因 |
| 公开数据 | `tests/test_public.py`、`demo/public/` | 只检查能跑通、报告通过自检，没有标准答案 |

用真实运行结果构建演示站：

```bash
uv run --frozen python site/build.py
```

改过演示站之后，还要跑 `node tools/browser-check/check.mjs` 和 `node tools/design-check/run.mjs`。检查中英文文档章节是否对应：`uv run --frozen python tools/bilingual_check.py`。

## 许可

代码和文档以 Apache-2.0 发布，见 [`LICENSE`](LICENSE)。`demo/public/` 里的数据来自 UCI Online Retail（Chen, D. (2015), https://doi.org/10.24432/C5BW33），沿用它自己的授权 CC BY 4.0，整理步骤和出处写在 `demo/public/README.zh.md`。

## 边界

- 只做经营分析，回答「这个数为什么变了，接下来该谁去做什么」。仓库的决策记录写的是不做 A/B 实验。
- 不训练也不微调模型。知识存在使用者自己的工作目录里（`world.yaml`、`model.yaml`、`rules.yaml`、`corrections.jsonl`、`regressions/`），是可以读、可以改的文件。
- 只在程序生成的演示数据和一份公开数据集上测过。项目以外还没有人拿自己的生意试过；公开数据没有标准答案，只能说明数据接得进、能出通过自检的报告，不能说明答案对不对。
- 纯噪声不是零代价：300 周纯噪声里，营收有 15 周（5.0%）、客单价有 7 周（2.3%）仍被当成某一组突出而继续拆。
- 什么算「一组特别突出」、什么算异常，由使用者定。第一次运行没有登记动作和负责人时，报告只列出承载变动的切片，不编负责人；采集演示形成的工作区里动作是 0 条。
- **自动建出来的比率指标（客单价、转化率、毛利率等）状态一律是 `proposed`，并带有 `status_reason`，要等人确认后才算已确认。** 原因会说明粒度是否一致、无法判断、或有问题（例如分母来自下游明细表）。
- 脚本在你的电脑上跑，你的 AI 工具会读到脚本打印出来的内容。把真实业务数据交给第三方的 AI 工具之前，先确认你接受这一点。
