# Amount 2026-10-01~2026-10-30

## Conclusion

**Amount** (2026-10-01~2026-10-30 vs 2026-09-01~2026-09-30) was up 1,740 on the base (+72.5%, 2,400 → 4,140).

Of the net change, west +93%, app +3%, k1 +2%; residual 2% remains.

The explanation cell that clears the gates is **Channel=app → Region=west → Kind=k1**: +1,200; on its own it changed +400.0% on the base.
The last weeks (Amount as a whole / "Channel=app → Region=west → Kind=k1"): 09-10~10-09 +305.8% / +633.3%, 09-17~10-16 +160.0% / +487.5%, 09-24~10-23 +102.9% / +430.4%, 10-01~10-30 +72.5% / +400.0%.
> The data shows a change in "Channel=app → Region=west → Kind=k1"; the reason is waiting for you. Tell me the reason and I will record it and not ask again.
Combination landing **Channel=app × Region=west**: share of all cross movement 86.2%, share of the total change 86.2%, same direction (sides Channel=app share of that side 89.7%, Region=west share of that side 93.1%). From the main cause. Business reason not yet confirmed.
Combination landing **Channel=app × Kind=k1**: share of all cross movement 70.7%, share of the total change 70.7%, same direction (sides Channel=app share of that side 89.7%, Kind=k1 share of that side 75.9%). From the main cause. Business reason not yet confirmed.

## Is it unusual?

Not enough history (0 periods) to say whether this period is unusual.

## Breakdown

### 1. Channel

| Segment | Base | Current | Change | Share of net change |
|---|---|---|---|---|
| app | 1,200 | 2,760 | +1,560 | 89.7% |
| web | 1,200 | 1,380 | +180 | 10.3% |

Single point; drilling into: **app**

**What led**: concentrated in "app": what it moved beyond the others is 79.3% of all movement.

![Channel](charts/cut1.en.svg)

### 2. Region (Channel=app)

| Segment | Base | Current | Change | Share of net change |
|---|---|---|---|---|
| west | 600 | 2,100 | +1,500 | 96.2% |
| east | 600 | 660 | +60 | 3.8% |

Single point; drilling into: **west**

**What led**: concentrated in "west": what it moved beyond the others is 92.3% of all movement.

![Region](charts/cut2.en.svg)

### 3. Kind (Channel=app / Region=west)

| Segment | Base | Current | Change | Share of net change |
|---|---|---|---|---|
| k1 | 300 | 1,500 | +1,200 | 80.0% |
| k2 | 300 | 600 | +300 | 20.0% |

Single point; drilling into: **k1**

**What led**: concentrated in "k1": what it moved beyond the others is 60.0% of all movement.

![Kind](charts/cut3.en.svg)

### 4. Region (Channel=app / Kind=k1)

| Segment | Base | Current | Change | Share of net change |
|---|---|---|---|---|
| west | 300 | 1,500 | +1,200 | 97.6% |
| east | 300 | 330 | +30 | 2.4% |

Checked from the other side: **west**, cutting the other way points to the same group, so the two layers describe one cause.

**What led**: concentrated in "west": what it moved beyond the others is 95.1% of all movement.

![Region](charts/cut4.en.svg)

### 5. Kind (Channel=app)

| Segment | Base | Current | Change | Share of net change |
|---|---|---|---|---|
| k1 | 600 | 1,830 | +1,230 | 78.8% |
| k2 | 600 | 930 | +330 | 21.2% |

Not a single point: the largest group did not pass every test (share, excess over the others, size against its own swings), so the analysis stops here.

**What led**: "k1" carries 78.8% of all movement, above your single-point threshold of 50.0%, but it is not drilled: it has no history to judge its own swings against.

![Kind](charts/cut5.en.svg)

![From base to current](charts/waterfall.en.svg)

![Day by day](charts/daily.en.svg)

**Per-dimension details (not the main conclusion)**

![Channel](charts/waterfall_detail_0.en.svg)

![Region](charts/waterfall_detail_1.en.svg)

![Kind](charts/waterfall_detail_2.en.svg)

## Why

**Channel=app → Region=west → Kind=k1**

- The data shows a change in "Channel=app → Region=west → Kind=k1"; the reason is waiting for you. Tell me the reason and I will record it and not ask again.

## What this report did not check

- Used: the sum of `amount` in `orders` (dated by `day`).
- The number is those columns taken as they are, so it is gross unless the column itself or a removal rule below already leaves refunds and returns out. The numbers come only from the tables listed above.
- Cut by: Channel (`channel`), Region (`region`), Kind (`kind`).
- No rule removes cancelled or reversed rows, so any such rows are counted in every number.
- No blank values in the cut columns (`channel`, `region`, `kind`).
- No outside event (a campaign, a holiday, a price change) was checked against this change.
- No market or peer figures were compared.
- 11 pre-delivery checks ran; none failed. Data notes raised: 0.

## Who should act

The movement sits here: Channel=app → Region=west → Kind=k1 +1,200. No owner and no action is recorded for these yet. Tell me who owns it and I will record it and not ask again.

## Waiting for you

- The data shows a change in "Channel=app → Region=west → Kind=k1"; the reason is waiting for you. Tell me the reason and I will record it and not ask again.

## Appendix: what this run used

Places that need a business explanation: 0 of 1 can cite a record (coverage 0.0%).

- Definitions version: project.yaml `963c6658af4b`, model.yaml `6ffe74e12a03`, rules.yaml `44ee4913c528`, world.yaml `11eb84488ee6`
- Rules that fired: `qualify.unusual` row 2 → verdict=within usual range; `qualify.market` row 2 → verdict=no market data; `stop.cut` row 6 → action=drill, reason=single_point_without_history; `stop.cut` row 6 → action=drill, reason=single_point_without_history; `stop.cut` row 6 → action=drill, reason=single_point_without_history; `stop.cut` row 6 → action=drill, reason=single_point_without_history; `stop.cut` row 7 → action=stop, reason=spread or noise
- Pre-delivery checks: The workspace settings load without contradictions pass; Data quality pass; Both periods compared on equal footing pass; The base period has data pass; Every cut by dimension can be computed pass; Every term of the formula can be computed pass; Part-over-whole ratios stay within [0, 1] pass; The groups add up to the total pass; Every breakdown adds up to the total change pass; The shares of each breakdown add up to 100% pass; The main chart steps add up to the net change pass
- Evidence checks (do not stop the report): Every place the change sits either has a cause or is flagged as not having one pass; Every cited cause can explain this change pass; Outside events are not stated as fact pass; Every decision to go on or stop followed rules written down beforehand pass
Hypothesis card: no onboarding exploration; the analysis skipped the direction check in Confirm the map.
