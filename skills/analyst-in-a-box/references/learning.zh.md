# 记一条纠正

[English](learning.md)

`correct --workspace <目录> --json '<纠正>'` 会改一个工作目录文件，把这条纠正连同用户原话追加进 `corrections.jsonl`，
并写出 `regressions/<日期>_<对象>.yaml`。`regress` 会重放所有回归题；有一道没过，就说明用户教过的某样东西丢了。

## 1. 通用字段

| 字段 | 意思 |
|---|---|
| `type` | 下面的类型之一 |
| `quote` | 用户原话，不改写 |
| `run` | 引出这条纠正的那次运行的配置（回归题靠它重放） |
| `slot` | 它解释的那一块，就是运行结果里 `slots[].id`，例如 `customer_type=new` 或 `channel=marketplace/region=east` |

## 2. 类型

```json
{"type": "add_mechanism", "slot": "customer_type=new", "quote": "新客第一单一般买小份",
 "entry": {"entities": ["cust_new"], "metrics": ["aov"], "direction": "lower",
           "claim": {"en": "New customers buy a smaller first order", "zh": "新客第一单买小份"}}, "run": {...}}

{"type": "add_event", "slot": "region=east", "quote": "那周下了暴雨",
 "entry": {"kind": "external", "start": "2026-10-21", "end": "2026-10-23", "entities": ["region_east"],
           "what": {"en": "Storm in the east", "zh": "华东暴雨"},
           "source": {"kind": "document", "ref": "https://..."}, "status": "proposed"}, "run": {...}}

{"type": "add_action", "quote": "...", "entry": {"entities": ["ch_marketplace"],
 "action": {"en": "...", "zh": "..."}, "owner": {"en": "Channel manager", "zh": "渠道负责人"}}, "run": {...}}

{"type": "add_alias", "entity": "ch_marketplace", "alias": "平台", "quote": "我们管它叫平台"}
{"type": "set_priority", "metric": "revenue", "order": ["region", "channel"], "quote": "...", "run": {...}}
{"type": "set_param", "name": "single_point_min_share", "value": 0.6, "quote": "..."}
{"type": "confirm", "bucket": "events", "id": "ev_east_rainstorm", "quote": "对，那几天确实在下雨"}
{"type": "retire", "bucket": "mechanisms", "id": "mech_x", "reason": "已经不成立了", "slot": "...", "run": {...}}
{"type": "confirm_metric", "metric": "per_id", "quote": "分母按订单数",
 "denominator": "id_count"}
```

`confirm_metric` 在首次使用前确认一条仍是 proposed 的公式（可改分母）。
用户自己说的条目存成 `source: {kind: user, date, quote}`、`status: confirmed`。
从别处找到的（比如一条新闻链接）保留你给的 `source`，默认 `status: proposed`。

## 3. 回归题检查什么

| 类型 | 从此必须一直成立 |
|---|---|
| 带 `slot` 的 `add_mechanism`、`add_event` | 那一块引用了这条新记录 |
| `add_action` | 运行结果里列出了这个动作 |
| `add_alias` | 这个别名能认到那个实体 |
| `set_priority` | 第一刀切的是新顺序里的第一个维度 |
| `set_param` | 这个门槛是新的值 |
| `confirm`、`retire` | 这条记录是新的状态；作废的记录在 `slot` 上不再被引用 |
| `confirm_metric` | 该指标为 `confirmed`（若写了分母则分母一致） |

记完之后，再跑一次这个问题，让用户看到变化；然后跑 `regress`，告诉用户通过了几道。

## 4. 这条记录能不能解释这次的变化（0.2）

两个可选字段说明一条记录能不能解释变化。不确定就问用户，不要猜：

- `start` / `end`（事件用；机制也可以用），或者 `period: both`，表示一直成立。两期都成立的事，解释不了两期之间的变化。
  每条引用都带 `explains`：`change`、`why_mix_matters`（说明了占比变化为什么会拉动这个数，没说明占比为什么变）、
  `cannot_explain_change` 或 `term_mismatch`。只有 `change` 才能让一处算已解释。
- `acts_on: structure | rate`：它改变的是各组的占比，还是各组自己的水平？说的那一项和实际变的那一项对不上，就是 `term_mismatch`。

所以用户给出一个原因时，再问一句「从什么时候开始的？」。「新客第一单总是买得小」是真的，但回答不了今年客单价为什么降了。
把它记成 `period: both`，再问这段时间发生了什么。

## 5. 发现与候选

呈现报告之后，用 `record-finding --workspace <目录> --from <run_dir> --file findings.yaml` 把**发现**
追加进 `world.yaml`：每条需要 `observation`（中/英）和 `numbers`（标签 → 该次运行 `record.json` 里的路径）。
命令会拒绝未解析的路径和被拦住的运行。来源为 `outside_network`、`post_card` 的条目不会自动升格为事实；用户须用 `correct` 的 `confirm`。

探查过的运行还会把 `outside_network.top` 合并成**候选**（在 `world.yaml` 里按**维度键**去重；同一候选 id 下汇总多次 `seen_in`）。候选保持 `proposed`，直到用户在假设卡上回答或用 `correct` 升格。

`record.json` 里的 `revise_card_suggested` 只是报告正文里的**提示**（网络外格子单独量比网络内那一块动得更大时）。它**不是**一条发现，`record-finding` 不会写入它。
