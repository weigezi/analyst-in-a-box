# 理解评估（C7）

[English](understanding-eval.en.md)

`tests/fixtures/understanding/` 下的合成表对入职（E0–E2）做端到端演练：交表、E1 探查、E2 方向确认，再跑一道分析题。夹具**不**代表任何真实业务，只用来衡量产品是否认对结构、门控运行、做网络外扫描，并诚实拆分残差集合。

## 衡量什么

每张冻结表记录：

- **关系核验** — 对 CSV 检查 inferred 的 `same` 等关系；不成立的条目 **retired** 并保留 `check` 码。
- **键 / 粒度** — 卡片声称键唯一但数据有重复时，exploration 标 `grain_suspect`。
- **必答题 vs 未答** — explore 后仍为 default 或未答的必答题数量。
- **埋设的网格外列** — `expected.yaml` 中的维度出现在 `outside_network.top`；埋设取值的 share_of_change 与夹具对比（与 P2 同一套扫描候选逻辑）。
- **残差** — 按 `layer0_dimension` 固定下钻顺序时，集合 A–C、闭合与 ΔT 须与生成器一致；部分表在扫描 top-1 网格外格不是埋设格时，对 D/E/d 放宽。
- **混合表**（5、7、10）— layer-0 切分的基期与本期构成发生位移。
- **报告** — 英文报告含 “Checked outside the network”；结论不点名埋设列。

## 不衡量什么

- 上线门槛式的通过/不通过（CLI 只打数字）。
- 真人改卡率、错锁率（`tools/eval_understanding.py` 留空位供手工录入）。
- P3 叙述原因是否“说对了”。
- 多列组合的网络外核对（C4 延后）。

## 运行

```bash
uv run --frozen python -m pytest tests/test_understanding_eval.py
uv run --frozen python tools/eval_understanding.py
```

无 E1/E2 的 legacy 金标仍由 `tests/test_legacy_equivalence.py` 单独守护。