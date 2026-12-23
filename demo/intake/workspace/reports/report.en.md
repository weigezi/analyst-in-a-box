# Demo shop: revenue change, 2026-10-19 to 2026-10-25 (against the same weekdays a year earlier)

## The week in numbers

Revenue for 2026-10-19 to 2026-10-25 was CNY 404,137.65, against CNY 447,296.44 in the same weekdays a year earlier (2025-10-20 to 2025-10-26): a change of CNY -43,158.79 (-9.65%). By channel: app CNY +1,193.04; marketplace CNY -79,168.03; web CNY +34,816.20.

![Revenue change by channel](charts/en/s0_c0.svg)

## By category and customer type

By category: bouquet CNY -20,937.17; fruit_basket CNY +15,275.79; gift_box CNY -13,410.13; plant CNY -24,087.28. By customer type: new CNY +11,312.62; returning CNY -54,471.41.

| Category | Change (CNY) | Contribution | Abs. change share |
|---|---|---|---|
| bouquet | -20,937.17 | 48.51% | 28.40% |
| fruit_basket | +15,275.79 | -35.39% | 20.72% |
| gift_box | -13,410.13 | 31.07% | 18.19% |
| plant | -24,087.28 | 55.81% | 32.68% |

![Revenue change by customer type](charts/en/s1_c0.svg)

## Average order value

Average order value (revenue / orders) moved from CNY 201.48 to CNY 193.55, a change of -7.93: structure +0.48, rate -8.31, interaction -0.10.

## Checks

- Channel changes add up to the total change (reconcile): want=-43158.79000000004; got=-43158.790000000095; gap=-5.820766091346741e-11; closed=True
- Every breakdown closes (every-decomposition-closes): want=0.0; got=0.0; gap=0.0; closed=True
- Channel contributions add up to 100% (contribution-shares): want=1.0; got=0.9999999999999997; gap=-3.3306690738754696e-16; closed=True
- Main chart steps add up to the net change (main-chart): want=-43158.79000000004; got=-43158.79000000002; gap=1.4551915228366852e-11; closed=True
