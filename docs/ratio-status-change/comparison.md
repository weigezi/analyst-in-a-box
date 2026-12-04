# Before/After Comparison: Ratio Metric Status

## Figure 1: Status and status_reason comparison for auto-built ratio metrics

| Metric | Before | After |
|--------|--------|-------|
| `per_id` (Average order value) | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |
| `margin` (Margin rate) | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |
| `conversion` (Conversion rate) | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |
| `per_unit` (Average price per unit) | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |

### Special cases

| Scenario | status_reason (English) | status_reason (Chinese) |
|----------|------------------------|------------------------|
| Same table | not yet confirmed by user | 尚未经人确认 |
| Denominator from parent table | not yet confirmed by user | 尚未经人确认 |
| Denominator from downstream detail | denominator is from a downstream detail table | 分母来自下游明细表 |
| No grain/links info available | grain cannot be determined | 粒度无法判断 |
| Records used in place of visits | denominator uses row count in place of visits | 分母用行数顶替访问数 |

---

# 前后对比：比率指标状态

## 图一：自动建出的比率指标 status 与 status_reason 对比

| 指标 | 变更前 | 变更后 |
|------|--------|--------|
| `per_id`（客单价） | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |
| `margin`（毛利率） | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |
| `conversion`（转化率） | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |
| `per_unit`（平均单价） | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |

### 特殊情况

| 情况 | status_reason（英文） | status_reason（中文） |
|------|----------------------|----------------------|
| 同一张表 | not yet confirmed by user | 尚未经人确认 |
| 分母来自父表 | not yet confirmed by user | 尚未经人确认 |
| 分母来自下游明细表 | denominator is from a downstream detail table | 分母来自下游明细表 |
| 没有粒度/关联信息 | grain cannot be determined | 粒度无法判断 |
| 用行数顶替访问数 | denominator uses row count in place of visits | 分母用行数顶替访问数 |
