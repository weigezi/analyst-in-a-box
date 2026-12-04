# Figure 3: Sample Output Comparison

## Before (synthetic data)

```yaml
metrics:
  revenue:
    label: {en: Revenue, zh: 营收}
    measure: m_revenue
    unit: currency
    role: amount
    source: {kind: user}
    status: confirmed
  id_count:
    label: {en: Orders, zh: 订单数}
    measure: m_count
    unit: count
    source: {kind: user}
    status: confirmed
  per_id:
    label: {en: Average order value, zh: 客单价}
    kind: ratio
    numerator: revenue
    denominator: id_count
    unit: currency
    source: {kind: formula, ref: templates/formulas/orders.yaml}
    status: confirmed  # <-- Problem: not confirmed by anyone
```

## After (synthetic data)

```yaml
metrics:
  revenue:
    label: {en: Revenue, zh: 营收}
    measure: m_revenue
    unit: currency
    role: amount
    source: {kind: user}
    status: confirmed
  id_count:
    label: {en: Orders, zh: 订单数}
    measure: m_count
    unit: count
    source: {kind: user}
    status: confirmed
  per_id:
    label: {en: Average order value, zh: 客单价}
    kind: ratio
    numerator: revenue
    denominator: id_count
    unit: currency
    source: {kind: formula, ref: templates/formulas/orders.yaml}
    status: proposed  # <-- Honest: not yet confirmed
    status_reason:    # <-- New field with reason
      en: not yet confirmed by user
      zh: 尚未经人确认
```

---

# 图三：同一份虚构数据改前改后的输出对比

## 变更前（虚构数据）

```yaml
metrics:
  revenue:
    label: {en: Revenue, zh: 营收}
    measure: m_revenue
    unit: currency
    role: amount
    source: {kind: user}
    status: confirmed
  id_count:
    label: {en: Orders, zh: 订单数}
    measure: m_count
    unit: count
    source: {kind: user}
    status: confirmed
  per_id:
    label: {en: Average order value, zh: 客单价}
    kind: ratio
    numerator: revenue
    denominator: id_count
    unit: currency
    source: {kind: formula, ref: templates/formulas/orders.yaml}
    status: confirmed  # <-- 问题：没人确认过
```

## 变更后（虚构数据）

```yaml
metrics:
  revenue:
    label: {en: Revenue, zh: 营收}
    measure: m_revenue
    unit: currency
    role: amount
    source: {kind: user}
    status: confirmed
  id_count:
    label: {en: Orders, zh: 订单数}
    measure: m_count
    unit: count
    source: {kind: user}
    status: confirmed
  per_id:
    label: {en: Average order value, zh: 客单价}
    kind: ratio
    numerator: revenue
    denominator: id_count
    unit: currency
    source: {kind: formula, ref: templates/formulas/orders.yaml}
    status: proposed  # <-- 诚实：尚未确认
    status_reason:    # <-- 新字段，写明原因
      en: not yet confirmed by user
      zh: 尚未经人确认
```
