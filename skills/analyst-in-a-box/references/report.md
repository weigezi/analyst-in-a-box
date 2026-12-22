# Presenting a report

[中文](report.zh.md)

## 1. Order

The report is already in the order a reader needs; keep it:

1. **Conclusion**: the change, the main source, and one thing the user may not know.
2. **Is it unusual**: against its own history, against the market, holiday alignment.
3. **Breakdown**: formula first, then each cut, with the decision that ended it.
4. **Why**: for every single point, what explains it, with source and status.
5. **What this report did not check**: the tables and columns used, the cuts made and not made, the rule (if any) that removes cancelled rows with the count removed, how exact copies were counted, blank values in the cut columns, whether any outside event or market figure was compared, and how many checks ran. Built only from facts the run holds; a line is left out when the run does not know the fact.
6. **Who should act**: owners and actions recorded for those points. When none is recorded (always so on a first run), name the slices that carry the movement with their change, say plainly that no owner is recorded for them, and invite the user to say who owns it. When the run stopped at the first cut (a quiet week), name the largest movers of that cut the same way. Never invent an owner or an action.
7. **Waiting for you**: gaps and entries to confirm. Turn these into questions.

On an explored run, the breakdown is followed by network coverage, what was checked outside the network, an alternative, and the residual (section 7). A legacy run, one with no families and no exploration, has none of those sections.

In conversation, lead with the conclusion in two or three sentences, then offer the rest.

## 2. Wording that is easy to get wrong

- **Shares.** The report never shows a share above 100% or one whose sign is opposite to the change. Tables
  show each group's share of all movement (0 to 100%), and the sign is in the amount. The conclusion speaks in
  amounts: the main group's change, its own growth, and "without it, the rest changed X; it usually changes Y".
  Do not compute a share yourself.
- **Estimates.** "Following the market" uses this business's usual gap to its market; the report says it is an
  estimate and also gives the plain number. Repeat both, and say which is which.
- **When it started.** If the report names a start date, compare it with the events it lists. Starting the
  same day as an event is strong evidence; starting before it argues against it.
- **Structure-led vs rate-led** (ratios). Structure-led: the mix of groups moved (more cheap orders);
  rate-led: groups' own levels moved (every group got cheaper). Say which, and in which dimension it was measured.
- **Mix vs performance** (two sides). Mix: the sides sell different things. Performance: the same thing grew
  differently on each side.
- **Spread, no single point.** The change is distributed; the analysis stopped on purpose. Do not pick a
  "biggest" segment to sound decisive.
- **Hypotheses.** An outside event that passed all three checks is "a hypothesis supported by timing, slice
  and size", never "the cause". One that did not is "timing matches, not proven". Read out the refutation condition.
- **Within the usual range.** Say so plainly; the breakdown is still useful, but it is not an anomaly.
- **A blocked report** ("wrong" tier failure). When a "wrong" tier pre-delivery check failed (arithmetic invariants: segments add up, contributions sum to 100%, ratios within bounds), the page speaks with one voice: the first block says what failed in plain words and that no number below is a finding yet. The tables stay, labelled as computed from the data as loaded; the main cause, ruled-out list, what led, the drill sentences, owners and questions are left out, and Why and Who say the check failed. Do not read a blocked page's numbers out as conclusions.
- **The `ratios_within_bounds` check.** A count/count "part over whole" ratio (conversion rate and the like) must stay in [0, 1] for every period and segment the run expands in the metric tree. A value outside that range is a "wrong" tier failure and blocks the report with a plain-language sentence (zh and en).
- **A suspect report** ("data" tier failure). When a "data" tier check failed (unequal windows, missing base period, data quality issues), the report proceeds but the first line flags it as suspect. All conclusions are marked suspect. While data is in doubt, no cause may be called "data-verified".
- **Evidence tier failures.** Checks in the "evidence" tier are informational: every slot explained or flagged, outside events labelled. These do not block or suspect the report; they appear as evidence tier annotations on each cause.
- **Direction words.** "Rose", "fell", "up" and "down" follow the sign of the unrounded change. When both values print the same at the precision shown, the report says there is no visible change at this precision and gives both values with enough digits to tell them apart.
- **A big group that was not drilled.** When the largest group carries at least the single-point share the user set but the analysis did not drill into it, the report gives the share, the threshold and the test it failed (the total within its usual range, in step with the others, or within its own swings). It does not also say that no group moved clearly.
- **A combination landing.** Once the script has computed a clear combination cell on any dimension, the conclusion and the block landing stay on that cell. Writing the combination in the body and then closing on the single dimension above it is the mistake.
- **An offsetting item.** Once any dimension report has marked a clear offset, including an offsetting combination, the closing summary keeps it. Folding it into "the rest is normal fluctuation" because another dimension was cut as one block is the mistake.

## 3. Numbers

Use the numbers in the report as they are. Do not round differently, convert units, or add your own
percentages. If the user wants a number the report does not have, run again with a different config.

## 4. Gaps

A gap is the most valuable line in the report: it is where the skill can learn. Ask about it in plain words,
one gap at a time, and record the answer with `correct`.

## 5. Data for drawing

`record.json` holds everything the charts are drawn from, so a page can draw them again:

| Field | What it holds |
|---|---|
| `charts.waterfall` | main **cross-dimension** chart: `kind: cross_dimension`, `base`, `current`, `net_change`, `steps` (already-selected key members + one `residual` step; exclusive allocation so overlap is counted once — or, when the key-member set is empty, the analysis cut's dimension values as a general-change distribution + residual leftover only), `share_of_net` per step (main label; shares including residual sum to 1.0), absolute `value` secondary; `key_members` stays empty on the general-change path; residual steps have no dimension / member key; chart does not select key members |
| `charts.waterfall_details` | per-dimension detail waterfalls only (alias `charts.waterfalls`); not the main conclusion |
| `charts.daily` | `current` and `base`, each `[{day, value}]` aligned by position, `unit`, `excluded_days` |
| `charts.range` | `current_change`, `usual_range` (middle half of past changes), `unusual_below` / `unusual_above` (threshold lines, not the usual range), `history` (`window`, `base`, `change` per past period) |
| `narrative` | `decomposition_sentence` (one sentence accounting for 100% of net change; on general change says so then states the distribution — never residual-as-the-explanation; `from_chart: charts.waterfall`; P5 cites it and does not re-judge), `main` (only if an explanation cell clears contribution / excess multiple / share change), `secondary` (unused; no main/secondary boilerplate), `general_change`, `distribution`, `residual`, `explanation`, `offsets`, `ruled_out`, `rest`, `onset`, `recent_weeks`, `market`, `rebound`, optional `residual_concentrated_note` |
| `quality` | `status`, `suspect`, `failed` (block level), `warned`, `checks` (each with `status` and `level`), `notes` (including `top_rows_concentrated` when the top invoices are a large share of the change) |
| `fingerprint` | SHA-256 of the record without `created_at` / `fingerprint`, first 12 hex digits |
| `tree`, `pvm`, `growth_accounting` | the other breakdowns, when they ran |
| `outside_network` | explored runs only: `status` (`ok`, `partial`, `all_skipped`, `error`), every scanned column, `top` (at most 3), `skipped` |
| `network_coverage` | explored runs only: family order and its source, in-network dimensions, what was drilled, outside columns that were eligible, in-network share |
| `alternative` | explored runs only: the strongest outside column, its share and surprise, `d_standalone`, `revise_card_suggested` |
| `residual` | explored runs only: sets A–E, `d_standalone`, closure, `revise_card_suggested`; `unsupported` when the measure cannot be partitioned |

Colours: decrease vermillion `#D55E00`, increase blue `#0072B2`, totals grey (Okabe & Ito 2008); every change
in a chart carries its sign, with a true minus sign. On the main cross-dimension waterfall, the main step label
is the signed share of net change; absolute amount may appear secondary. The waterfall axis always starts at
zero, so bar heights keep the real ratios. The daily chart labels every Nth date and, when there are many days,
only the largest rise or fall.

## 6. HTML report

`run` also writes `report.zh.html` and `report.en.html` (same folder as the Markdown reports). Tabs: this run's
conclusion, full report, steps, process & trace, provenance | workspace (structure layer). Case layer uses blue
`#1f4e79`; structure uses teal `#0f766e`. Every key number is a `.num` with a popup `file · field path`. The page
is a single offline file (no CDN, no build). Check counts are health (P1 `quality.checks`) / self (P5 tiers
`wrong`+`data`) / evidence (P5 tier `evidence`) — do not conflate the health checks with the pre-delivery checks.
R1 (top-row concentration) is a data note only; R2 (rebound) is written when the base window itself moved outside
the usual range in the opposite direction under period-over-period history.

## 7. The network is a route

An explored run walks the network first, then always checks single columns the route did not cut. The network is not a fence: a column outside it can still be the thing that moved. Legacy runs are unchanged and do not get these sections.

**Headline.** The first line and the conclusion paragraph name only cuts whose reach is `in_network`. A cut the route did not claim, and a number from the outside scan, stay out of that paragraph. If the definition used there is still inferred, the paragraph says "definitions unconfirmed".

**Checked outside the network.** This section is always present on an explored run.

- `ok`, and at least one column was cut: "Every cut-eligible single column the route did not cut was checked."
- `ok`, and nothing sat outside: "No cut-eligible single column sat outside the network."
- `partial`: "Some cut-eligible columns outside the network were checked; others were skipped."
- `all_skipped`: "No cut-eligible column outside the network could be cut."
- `error`: "The outside-network scan did not finish. The run continued."

Each outside number in this section, in Alternative, and in Residual is labelled "outside the network, definitions unverified". This commit scans single columns only.

**Network coverage and Alternative** are always present on an explored run, even when the outside list is empty. Coverage names the family order and where it came from (confirmed, the industry pack, or the default), which dimensions are in the network, which of them were drilled, and the in-network share of the change (set A). Alternative names the strongest outside column, or says none stood out.

**Residual.** The change is split into five disjoint sets. A is the in-network cells the route claimed. B is still inside the windows and blank on an in-network dimension. C is a first-cut value seen in only one period (data quality is a pre-cut, so the first business cut is the one that counts). D is an outside cell not already claimed. E is the rest. The five add up to the change for an additive measure, and for a ratio whose numerator and denominator are additive measures on the same source and the same date. A measure that does not add, or a ratio across two sources, is unsupported: the section says so and does not invent a partition. When the outside cells, measured on their own, move more than set A, `revise_card_suggested` adds a **prompt line only** (not a finding): the hypothesis card should be revised. A scan or residual failure is recorded and the run continues; it does not by itself make the report suspect.
