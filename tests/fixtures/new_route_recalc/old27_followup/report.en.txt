# Amount 2026-10-01~2026-10-30

## Conclusion

**Amount** (2026-10-01~2026-10-30 vs 2026-09-01~2026-09-30) was up 1,200 on the base (+400.0%, 300.00 → 1,500).

No cut was made in this run, so there is no breakdown.

## Is it unusual?

Not enough history (0 periods) to say whether this period is unusual.

## Breakdown

![Day by day](charts/daily.en.svg)

## Why

No breakdown was computed, so no cause is named.

## What this report did not check

- Used: the sum of `amount` in `orders` (dated by `day`).
- The number is those columns taken as they are, so it is gross unless the column itself or a removal rule below already leaves refunds and returns out. The numbers come only from the tables listed above.
- No cut was made.
- Could be cut by but was not: Channel (`channel`), Kind (`kind`), Region (`region`).
- No rule removes cancelled or reversed rows, so any such rows are counted in every number.
- No outside event (a campaign, a holiday, a price change) was checked against this change.
- No market or peer figures were compared.
- 11 pre-delivery checks ran; none failed. Data notes raised: 0.

## Who should act

No actions recorded yet.

## Appendix: what this run used

- Definitions version: project.yaml `963c6658af4b`, model.yaml `c3512980303d`, rules.yaml `44ee4913c528`, world.yaml `11eb84488ee6`
- Rules that fired: `qualify.unusual` row 2 → verdict=within usual range; `qualify.market` row 2 → verdict=no market data
- Pre-delivery checks: The workspace settings load without contradictions pass; Data quality pass; Both periods compared on equal footing pass; The base period has data pass; Every cut by dimension can be computed pass; Every term of the formula can be computed pass; Part-over-whole ratios stay within [0, 1] pass; The groups add up to the total pass; Every breakdown adds up to the total change pass; The shares of each breakdown add up to 100% pass; The main chart steps add up to the net change skipped
- Evidence checks (do not stop the report): Every place the change sits either has a cause or is flagged as not having one pass; Every cited cause can explain this change pass; Outside events are not stated as fact pass; Every decision to go on or stop followed rules written down beforehand pass
Hypothesis card: no onboarding exploration; the analysis skipped the direction check in Confirm the map.
