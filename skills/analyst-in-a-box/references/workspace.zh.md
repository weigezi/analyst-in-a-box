# 工作目录格式

[English](workspace.md)

工作目录是一个文件夹，存一家公司自己的知识。skill 读这些文件；只通过 `confirm`（第一次使用）和 `correct`（学习）去写。
演示店里有一份完整的例子。

目录：1 文件 · 2 project.yaml · 3 model.yaml · 4 rules.yaml · 5 world.yaml · 6 出处和状态 · 7 入职门控（E2）

## 1. 文件

| 文件 | 装什么 | 谁写 |
|---|---|---|
| `project.yaml` | 名称、语言、数据来源、外部来源 | `confirm`，或手写 |
| `model.yaml` | 方法层：度量、指标、公式、维度、切分顺序、对比；E1 之后还有 `exploration`、`families`、`industry`、`card_approval` | `confirm`、`explore`、`confirm-card`、`correct`，结构可手改 |
| `rules.yaml` | 带出处的命名阈值、决策表 | `confirm`、`correct` |
| `world.yaml` | 实体、关系、机制、事件、动作和负责人；运行后有 `findings` 与 `candidates` | `confirm`、`correct`、`record-finding`、探查过的 `run` |
| `corrections.jsonl` | 每一条纠正，带用户原话 | `correct` |
| `regressions/*.yaml` | 每条纠正一道可重放的回归题 | `correct` |
| `runs/<id>/` | `record.json`、`report.zh.md`、`report.en.md`、`report.zh.html`、`report.en.html`、`charts/` | `run` |
| `knowledge.html` | 结构层页面（图 + 来源统计、度量、规则、版本） | `network`、成功的 `confirm`、`correct` |
| `intake.html` | 当前答案的录入进度画面 | `confirm` 每一轮（含退出码 3） |
| `card.yaml` | E1（`explore`）生成的假设卡展示；只写不读 | `explore` |
| `docs/` | 从 YAML 生成的、带链接的可读页面 | `docs` |

## 2. project.yaml

```yaml
name: 我的店
language: zh                     # 报告默认语言
sources:                         # 一张表一条；类型：csv、excel、sqlite、duckdb
  orders: {type: csv, path: data/orders.csv, date_columns: [order_date]}
  traffic: {type: sqlite, path: shop.db, table: daily_visits, date_columns: [date]}
external:                        # 外部数据，同样的读取方式；role 说明怎么用
  calendar: {type: csv, path: external/calendar.csv, role: calendar}         # name, start, end[, label_zh, label_en]
  market: {type: csv, path: external/market.csv, role: market, value: market_sales, date: date,
           date_columns: [date], compares_with: revenue}                    # 「是不是大盘带着走」
  weather: {type: csv, path: external/weather.csv, role: series, value: rainfall_mm, date: date,
            date_columns: [date], unit: mm}                                  # 外部事件的证据
```

要加一种新来源（在线表格、数仓），只需在 `scripts/aib/sources.py` 里加一个读取函数。

0.2 起，来源可以声明 `key: order_id`（或者一组列，比如 `[date, channel]`），表示每个值只对应一行，数据检查会核它。
只有用户指认这一列是编号、而且数据里确实一行一个值时，`confirm` 才会写上。不营业日写在 `quality` 一段里，这几天没有数据不算缺数据：

```yaml
quality:
  closed_weekdays: [5]                 # 0 = 周一
  closed_dates: [2026-12-25]
  source: {kind: data, note: "53 个周六全都没有记录"}   # 从数据推断……
  status: proposed                                      # ……所以是待确认，不是事实
```

## 3. model.yaml

```yaml
north_star: gross_profit
measures:            # 对某个来源某一列的聚合
  revenue_m: {source: orders, agg: sum, column: revenue, date: order_date, dimensions: [channel, region],
              additivity: additive, additivity_basis: {by: shape, why: "按事件粒度的表，小数列"}}
  orders_m: {source: orders, agg: count_distinct, column: order_id, date: order_date,
             dimensions: [channel, region], additive_over: [channel, region],
             additivity: distinct_count, additivity_basis: {by: shape, why: "整数，唯一值占比高"}}
metrics:
  revenue: {label: {en: Revenue, zh: 营收}, measure: revenue_m, unit: currency}
  orders: {label: {en: Orders, zh: 订单数}, measure: orders_m, unit: count}
  aov: {label: {en: Average order value, zh: 客单价}, kind: ratio, numerator: revenue, denominator: orders, unit: currency}
identities:          # 第零层：公式；每次运行都在数据上核一遍
  - {id: revenue_by_orders, left: revenue, factors: [orders, aov], operator: multiply, source: {kind: formula}, status: confirmed}
dimensions:
  channel: {label: {en: Channel, zh: 渠道}, column: channel}
priorities:          # 第一层：先切哪刀；drill 沿第一名往下钻，each 每个维度都切一遍
  revenue: {order: [channel, region], mode: drill, source: {kind: user, date: 2026-10-30}, status: confirmed}
comparisons:         # 二阶，比维度两侧
  - {id: app_vs_web, dimension: channel, sides: [app, web], segment_by: category}
```

- `unit`：`currency`、`count` 或 `ratio`。比率的变化用百分点报告。
- `additivity`：`additive`（可以相加）、`distinct_count`（不重复值的个数）或 `non_additive`（比率、单价）。
  没写时由 `agg` 推出：`sum`/`count` → `additive`，`count_distinct` → `distinct_count`，`mean`/`min`/`max` → `non_additive`。
- `additivity_basis`：`{by: shape|user, why: "..."}`。分类是怎么定下来的。
- `count_distinct` 一般不能直接相加。`additive_over` 里只列「每个编号在这个维度上只有一个值」的维度；`confirm` 会拿数据核。
- 每行是一次访问的表（会话表）是数出来的，不是加出来的：对它的主键用 `agg: count_distinct`（没有一列能标识一行时用 `agg: count`），
  `source` 和 `date` 都用这张表自己的。编号列永远不是 `agg: sum`。一个比值在两个时期都显示成 0.00%、而分子分母都大于零时，运行会停下
  （参数 `ratio_shows_zero_below`）：分母是编号的和。
- 一个度量只能按它自己的 `dimensions` 切；比率只能按分子分母都有的维度切。
- `priorities.<指标>.mode`（0.2）：`drill`（默认）每层都给候选维度打分，确认过的 `order` 决定第一刀；
  `each` 每个维度都从头切一遍，再把是同一个原因的槽位合并；`fixed` 照 `order` 原样切，不打分。`proposed` 状态的顺序只当候选清单。`confirm` 会把用户选的维度，按他选的顺序，给每个指标写成一条 `proposed` 顺序。整体数字落在平常范围内时（用的是停止判断里同一个 `overall_quiet` 信号），什么都没动，得分说明不了任何事，这时由用户自己关心的东西决定先看什么：`proposed` 或 `confirmed` 顺序里的第一个维度先切，得分照常留在记录里。数字真的动了，就是得分最高的先切；没有顺序时由得分决定（得分相同按字母顺序）。这次运行用哪条规则选出第一刀，记在 `notes` 的 `first_cut` 里（`quiet_user_order`、`highest_score`、`stated_order` 或 `fixed_order`）。
- `pvm`（0.2）：`[{metric: revenue, quantity: orders, dimension: category}]`，给这个指标的每道一阶题加一份量、结构、价格的拆解。
- 公式会一直展开到叶子（`revenue` → `orders × aov`，`orders` → `visits × cr`）。某个因子没法按题目的过滤条件切时，就停在那一层。
- **E1**（`explore`）之后，`exploration` 记录阶段与探查；`families` 与可选 `industry` 存入职草稿（E2 之前为 `inferred`）。**`card_approval`** 只由 **E2** 的 `confirm-card` 写入。

## 4. rules.yaml

```yaml
params:              # 每个阈值都有名字和出处；决策表里写成 "param:<名字>"
  single_point_min_share: {value: 0.5, source: {kind: user, date: 2026-10-30}, status: confirmed}
tables:              # 第三层：一行一条规则，从上往下第一条命中的生效，最后一行是兜底
  - id: stop.cut
    inputs: {top1_abs_share: result.top1_abs_share}     # <算子>.<输出字段>；result = 刚切完的那一刀
    hit_policy: FIRST
    rows:
      - when: {top1_abs_share: {gte: "param:single_point_min_share"}}
        then: {action: drill, reason: single_point}
      - when: {}
        then: {action: stop, reason: spread}
```

skill 会读的表：`qualify.unusual`、`qualify.market`、`stop.cut`。外部事件可选的门槛：
`external_slice_min_share`、`external_size_min_share`（没有就报「未判断」）。

0.2 起，`confirm` 会把 `scripts/aib/defaults.py` 里的全套默认参数写进来，每个都带出处；老工作目录缺的参数按默认值算。
0.2 的 `stop.cut` 读噪音门的输入（`cut.overall_quiet`、`cut.top1_beats_quiet`、`cut.context_unusual`、`cut.top1_excess`、
`cut.top1_abs_z`、`cut.top1_n`、`cut.has_history`、`cut.order`）。0.1 只读 `result.top1_abs_share` 的表照样能跑，但没有噪音门；
从 `defaults.py` 抄一份新表过来。参数分组如下：

| 组 | 参数 |
|---|---|
| 噪音门 | `single_point_min_excess`、`segment_z_min`、`segment_z_min_when_unusual`、`segment_min_n`、`drill_when_usual`、`drill_quiet_total_when_group_stands_out`、`group_stands_out_z` |
| 解释格 | `finding_min_contribution`、`finding_min_excess_multiple`、`finding_min_share_change`、`finding_excess_near_one_band`、`finding_large_base_share`（示例默认，未校准） |
| 瀑布图 | `waterfall_top_enums`、`waterfall_compare_dims` |
| 选维度 | `search_max_depth`、`search_top_k`、`same_cause_min_share`、`shrink_ratio_segments` |
| 数据检查 | `quality_check_levels`（每项 `block` 或 `warn`）、`quality_jump_high` / `_low`、`quality_value_jump`、`quality_row_ratio_max` / `_block`、`quality_single_row_max_share` / `_fail_share`、`quality_extreme_row_times`、`quality_new_value_min_share` |
| 历史 | `history_skip_misaligned_holidays`、`onset_lookback_weeks`、`onset_min_shift_sd` |
比较符：`gte gt lte lt eq ne in not_null`，可用 `all` / `any` 组合。最后一行不是兜底、有永远命中不了的行、
引用了不存在的输入或门槛，`check` 都会报出来。

## 5. world.yaml

只描述能解释数字的那部分世界。每一条都有 `source` 和 `status`。

```yaml
entities:      # 维度值就是实体；公司外面的也算
  - {id: ch_marketplace, type: channel, dimension: channel, key: marketplace, label: {en: Marketplace, zh: 电商平台},
     aliases: [platform], source: {kind: data}, status: confirmed}
relations:     # belongs_to（属于）、supplies（供货）、goes_through（经由）……
  - {id: rel_1, subject: city_shanghai, predicate: belongs_to, object: region_east, source: {kind: data}, status: confirmed}
mechanisms:    # 为什么这一块的数天生不一样
  - {id: mech_commission, entities: [ch_marketplace], metrics: [margin_rate], direction: lower,
     claim: {en: "...", zh: "..."}, refuted_by: {en: "...", zh: "..."},
     source: {kind: user, date: 2026-10-30, quote: "..."}, status: confirmed}
events:        # 什么时候发生了什么；end 可省略（省略 = 还在持续）
  - {id: ev_rain, kind: external, start: 2026-10-21, end: 2026-10-23, entities: [region_east, deliv_same_day],
     what: {en: "...", zh: "..."}, evidence: {source: weather, filters: {region: east}},
     refuted_by: {en: "...", zh: "..."}, source: {kind: document, ref: "https://...", label: {en: "...", zh: "..."}}, status: proposed}
actions:       # 谁能做什么
  - {id: act_1, entities: [ch_marketplace], action: {en: "...", zh: "..."}, owner: {en: Channel manager, zh: 渠道负责人},
     source: {kind: user}, status: confirmed}
findings:      # 绑定某次运行的观察；数字从 record.json 路径解析（见 learning.zh.md）
candidates:    # 网络外维度按键去重；seen_in 汇总每次运行的最强格子
```

`refuted_by` 用大白话写清：什么数据出现，就说明这条记录是错的。每次引用都会把它印在下面，让读的人知道该去核对什么；
引擎自己的检查（原因和这次变化对不对得上、外部事件的三道检查）照常进行，不依赖它。`source.label` 是出处在两种语言里的可读名字。

维度值为空、或就是 `NULL` 这个词时，报告里显示为 `(空)`（英文版是 `(blank)`）：这些行没有记录下这个值，并不是一个叫 NULL 的组。只改显示的名字，分组仍用原来的值，所有数字不变。给这个实体自己写一个 `label`（比如某个代理编码真的就叫 `NULL`），报告就显示你起的名字。

一条记录只有在它的**全部**实体都落在这一块的上下文里（筛选条件、下钻路径、这一块本身、对比的两侧）时才会被引用。
机制还要指标对得上；事件还要和时间窗有重叠。

## 6. 出处和状态

| `source.kind` | 意思 |
|---|---|
| `user` | 用户说的（保留 `quote` 和 `date`） |
| `document` | 来自文档或网页（保留 `ref`） |
| `data` | 从数据本身推出来的 |
| `system_record` | 来自业务系统的记录（调价、活动日历） |
| `general_knowledge` | 行业常识；只当草稿 |
| `formula` | 算术 |
| `demo_setting` | 虚构演示店的设定 |

`status`：`confirmed`（已确认）、`proposed`（待确认）、`retired`（已作废，保留历史，不再引用）。

## 7. 入职门控（E2）

**E1**（`explore`）之后，工作区会在 `model.yaml` 和/或 `project.yaml`（`onboarding.E1_exploration`）带有探查标记。**分析命令**要等到 **E2**（`confirm-card` 且 `card: approve_direction`）把 `card_approval` 写入 `model.yaml`。
`card.yaml` 仅用于展示；工具从不读回该文件。

| 命令 | 已探查时是否门控？ |
|---|---|
| `run`、`followup` | 是 — 未完成 E2 方向确认时退出码 **4**（`card_not_approved`） |
| `regress` | 否 — 以 `gate: regress` 重放（仅回归用例） |
| `check`、`network`、`docs`、`coverage`、`correct`、`init`、`confirm`、`explore`、`confirm-card`、`propose`、`formation` | 否 |

`record.json` 始终记录 `card`：状态（旧工作区为 `absent`，或 `approved`、回归重放为 `exempt`）、
`approved_at`、`card_hash`、`data_changed_since_approval`，以及适用的 `exempt_reason`。
无探查标记的旧工作区为 `card.state: absent`，报告页脚注明 `no exploration`。
