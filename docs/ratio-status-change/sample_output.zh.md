# 图三：示例输出对比

[English](sample_output.en.md)

"变更前"部分是手写的模拟数据，重现旧的行为。
"变更后"部分由 `docs/ratio-status-change/generate_sample.py` 从实际 `build_metrics` 输出生成。

## 变更前（手写模拟旧行为）

```yaml
metrics:
  revenue:
    label:
      en: Revenue
      zh: 营收
    measure: m_revenue
    unit: currency
    role: amount
    source:
      kind: user
    status: confirmed
  id_count:
    label:
      en: Orders
      zh: 订单数
    measure: m_count
    unit: count
    source:
      kind: user
    status: confirmed
  per_id:
    label:
      en: Average order value
      zh: 客单价
    kind: ratio
    numerator: revenue
    denominator: id_count
    unit: currency
    source:
      kind: formula
      ref: templates/formulas/orders.yaml
    status: confirmed
```

## 变更后（build_metrics 的实际输出）

```yaml
metrics:
  revenue:
    label:
      zh: revenue
      en: revenue
    measure: m_revenue
    unit: currency
    role: amount
    source:
      kind: user
    status: confirmed
  id_count:
    label:
      en: Orders
      zh: 订单数
    measure: m_count
    unit: count
    source:
      kind: user
    status: confirmed
  per_id:
    label:
      en: Average order value
      zh: 客单价
    kind: ratio
    numerator: revenue
    denominator: id_count
    unit: currency
    source:
      kind: formula
      ref: templates/formulas/orders.yaml
    status: proposed
    status_reason:
      en: not yet confirmed by user
      zh: 尚未经人确认
```

关键区别：`per_id` 现在是 `status: proposed`，并包含 `status_reason` 说明原因。
