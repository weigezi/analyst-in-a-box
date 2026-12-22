# amount

## Conclusion

**Amount** (2026-10-01~2026-10-30 vs 2026-09-01~2026-09-30) was up 1,500 on the base (+250.0%, 600.00 → 2,100).

Of the net change, k1 +80%; residual 20% remains.

The explanation cell that clears the gates is **Kind=k1**: +1,200; on its own it changed +400.0% on the base.
The last weeks (Amount as a whole / "Kind=k1"): 09-10~10-09 +483.3% / +633.3%, 09-17~10-16 +337.5% / +487.5%, 09-24~10-23 +280.4% / +430.4%, 10-01~10-30 +250.0% / +400.0%.
> The data shows a change in "Kind=k1"; the reason is waiting for you. Tell me the reason and I will record it and not ask again.

## Is it unusual?

Not enough history (0 periods) to say whether this period is unusual.

## Breakdown

### 1. Kind (Region=west / Channel=app)

| Segment | Base | Current | Change | Share of net change |
|---|---|---|---|---|
| k1 | 300 | 1,500 | +1,200 | 80.0% |
| k2 | 300 | 600 | +300 | 20.0% |

Single point; drilling into: **k1**

**What led**: concentrated in "k1": what it moved beyond the others is 60.0% of all movement.

![Kind](charts/cut1.en.svg)

![From base to current](charts/waterfall.en.svg)

![Day by day](charts/daily.en.svg)

**Per-dimension details (not the main conclusion)**

![Kind](charts/waterfall_detail_0.en.svg)

## Why

**Kind=k1**

- The data shows a change in "Kind=k1"; the reason is waiting for you. Tell me the reason and I will record it and not ask again.

## What this report did not check

- Used: the sum of `amount` in `orders` (dated by `day`).
- The number is those columns taken as they are, so it is gross unless the column itself or a removal rule below already leaves refunds and returns out. The numbers come only from the tables listed above.
- Cut by: Kind (`kind`).
- Could be cut by but was not: Channel (`channel`), Region (`region`).
- No rule removes cancelled or reversed rows, so any such rows are counted in every number.
- No blank values in the cut columns (`kind`).
- No outside event (a campaign, a holiday, a price change) was checked against this change.
- No market or peer figures were compared.
- 11 pre-delivery checks ran; none failed. Data notes raised: 0.

## Who should act

The movement sits here: Kind=k1 +1,200. No owner and no action is recorded for these yet. Tell me who owns it and I will record it and not ask again.

## Waiting for you

- The data shows a change in "Kind=k1"; the reason is waiting for you. Tell me the reason and I will record it and not ask again.

## Appendix: what this run used

Places that need a business explanation: 0 of 1 can cite a record (coverage 0.0%).

- Definitions version: project.yaml `963c6658af4b`, model.yaml `c3512980303d`, rules.yaml `44ee4913c528`, world.yaml `11eb84488ee6`
- Rules that fired: `qualify.unusual` row 2 → verdict=within usual range; `qualify.market` row 2 → verdict=no market data; `stop.cut` row 6 → action=drill, reason=single_point_without_history
- Pre-delivery checks: The workspace settings load without contradictions pass; Data quality pass; Both periods compared on equal footing pass; The base period has data pass; Every cut by dimension can be computed pass; Every term of the formula can be computed pass; Part-over-whole ratios stay within [0, 1] pass; The groups add up to the total pass; Every breakdown adds up to the total change pass; The shares of each breakdown add up to 100% pass; The main chart steps add up to the net change pass
- Evidence checks (do not stop the report): Every place the change sits either has a cause or is flagged as not having one pass; Every cited cause can explain this change pass; Outside events are not stated as fact pass; Every decision to go on or stop followed rules written down beforehand pass
Hypothesis card: no onboarding exploration; the analysis skipped the direction check in Confirm the map.
