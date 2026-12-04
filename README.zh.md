# analyst-in-a-box

[English](README.md) · [在线演示](https://weigezi.github.io/analyst-in-a-box/) · [安装](#安装) · [试用者说明](docs/trial.zh.md)

把订单、商品、流量、活动这类表放进一个文件夹，回答脚本列出的选择题，AI 工具就能完成一次「这个数为什么变了，接下来该谁去做什么」的分析。设计说明在[项目网站](https://weigezi.github.io/analyst-in-a-box/)，这份 README 只写怎么装、怎么复现、许可证和边界。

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
- 脚本在你的电脑上跑，你的 AI 工具会读到脚本打印出来的内容。把真实业务数据交给第三方的 AI 工具之前，先确认你接受这一点。
