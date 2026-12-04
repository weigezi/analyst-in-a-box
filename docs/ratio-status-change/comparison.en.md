# Before/After Comparison: Ratio Metric Status

[中文](comparison.zh.md)

## Figure 1: Status and status_reason comparison for auto-built ratio metrics

| Metric | Before | After |
|--------|--------|-------|
| `per_id` (Average order value) | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |
| `margin` (Margin rate) | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |
| `conversion` (Conversion rate) | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "grain cannot be determined", "zh": "粒度无法判断"}` |
| `per_unit` (Average price per unit) | `status: "confirmed"` | `status: "proposed"`, `status_reason: {"en": "not yet confirmed by user", "zh": "尚未经人确认"}` |

### Special cases

| Scenario | status_reason (English) | status_reason (Chinese) |
|----------|------------------------|------------------------|
| Same table | not yet confirmed by user | 尚未经人确认 |
| Denominator from parent table | not yet confirmed by user | 尚未经人确认 |
| Denominator from downstream detail | denominator is from a downstream detail table | 分母来自下游明细表 |
| No grain/links info available | grain cannot be determined | 粒度无法判断 |
| Records used in place of visits | denominator uses row count in place of visits | 分母用行数顶替访问数 |
