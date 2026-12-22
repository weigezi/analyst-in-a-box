# Decision log

[中文](decisions.zh.md)

This file records the direction agreed before work on analyst-in-a-box began. Each entry states what was decided and why.
When an entry is later overturned, the original text stays; a note below it says "Overturned", what replaced it, and why.

Decision date: 2026-10-30. Decided by: the project maintainer.

## 1. The question this project answers

**"Why did this number move, and who should do what next?"**

Business performance analysis only. Experiment analysis (A/B tests) is solved very differently and is kept out.

Users range from large companies to sole traders: anyone with data who runs a business meets this question.

## 2. Where the value is

In performance analysis, the arithmetic can be handed to a program. Two things are hard:

1. **Business context**: which slice is naturally different, what counts as a normal swing, which dimension to look at first, when to stop.
2. **Self-improvement**: once the user corrects it, it does not make the same mistake again.

The point of this project is to turn those two into a structure other people can pick up and use, and that grows as it is used.

## 3. Form

- The core is a skill folder (Agent Skills format). Drop it into your own AI tool; scripts run locally and data never leaves your machine.
- A demo page lets people see what it can do before they invest effort. It tells one case first, then opens the full graph.
  - **Overturned (2026-11-01): it now leads with how you get there and what you get.** Why: after reading the case-first home page the maintainer said the page should show how a user can generate this in one go, and that the case it led with was thin, fictional and not very interesting. The demo shop is invented and its causes were planted along the skill's own way of breaking numbers down, so leading with it proves little. The home page now leads with the route (drop in a few tables, answer multiple-choice questions, get a metric tree and a first report) and the real output behind each capability; the case is one entry among several.
- The skill and each company's knowledge live apart: the skill is generic; a company's metric tree, world description and corrections live in the user's own workspace. Upgrading the skill never overwrites the user's knowledge.

## 4. Data access

Every company keeps data somewhere different: Excel, databases, online spreadsheets, exports from various systems.
Data access is a replaceable entry point; changing the source does not change the skill. Version 1 supports CSV, Excel, SQLite and DuckDB.

## 5. First use

1. The user loads a dataset.
2. The skill reads the columns and drafts a metric tree and dimensions.
3. Multiple-choice questions confirm what each column means. **Field meaning is never guessed from the column name**; this step cannot be skipped.
4. It immediately runs a first-order attribution and tells the user one thing they did not know.

Business knowledge is **not asked up front**. When an answer gets stuck, it asks one question at that point, records the answer, and never asks again; user corrections are recorded too.
If documents exist, it reads them first and answers what it can; anything extracted is marked "to confirm".

## 6. Method layer: four layers

| Layer | Contents |
|---|---|
| Layer 0 | Metric breakdown: from the north-star metric down, by identities. E.g. gross profit = revenue × margin; revenue = orders × average order value |
| Layer 1 | Dimensions and priority: which cut to try first for each metric. Priority is only "try this first"; the system suggests, the user confirms, and it is **never adjusted automatically** |
| Layer 2 | Order: the order equals how many comparisons are made (see section 7) |
| Layer 3 | Methods, stop conditions and known traps. Stop conditions are a decision table, one rule per row, with a fallback row |

Built-in industry starters **contain formulas only** (e.g. the identities of e-commerce or subscription businesses), never priorities or thresholds, and are all marked "draft, to confirm".
Formulas are mathematics, not guesses; priorities and thresholds are business judgement and can only come from the user.
## 7. Order equals the number of comparisons

| Order | Comparisons | Example |
|---|---|---|
| First | One metric compared once, usually this period vs a base period | Revenue fell 7% year on year last week. What caused it? |
| Second | Two first-order results compared again. The second comparison can be across two time windows or across the two sides of a dimension | Time windows: why was Q3 growth lower than Q2? Two sides: why did offline grow faster than online? |
| Third | A second-order result compared once more | Why is the online–offline growth gap wider this quarter than last? |

Version 1 goes up to second order; third order is left configurable.

A divergence between two terms of the same formula, such as "visitors up, conversion down", is **not second order**: one breakdown by the formula answers it, so it belongs to layer 0.

The mathematics of second order comes from public methods: Kitagawa decomposition (demography, 1955) and shift-share analysis (regional economics).
Both show that comparing two points in time and comparing two groups use exactly the same algorithm.

## 8. The layer that describes the world

It describes **only the part of the world that explains the numbers**, and it only reads data, never writes it. Five kinds:

| Kind | Contents | Example |
|---|---|---|
| Entity | Shops, products, suppliers, channels, stores, upstream factories; also outside parties such as platforms, competitors, weather | "East region store no. 3" |
| Relation | Belongs to, supplies, goes through | A store belongs to a region; a factory supplies a distributor |
| Mechanism | Why a slice's numbers are naturally different | Offline sales pay commission, so offline margin is lower |
| Event | What happened, when, and who did it, with start and end dates | On 12 October a channel partnership changed |
| Action and owner | Who can do what once a problem is found | The channel owner negotiates to restore traffic |

How it joins the metric tree: every dimension value is an entity; relations decide where a breakdown can go; mechanisms and events explain a contribution; actions and owners close the report.

When a slice needs explaining, it cites an entry if one exists. If none does, it writes "the data shows this change; the reason is waiting for your confirmation" and records a gap.

### Its scope

It is complete for one question only, "why did this number move, and who should act next": every entity is a dimension value on the metric tree, every explanation carries a source, a status and a refutation condition, and it is cheap to build. It does not do general concept reasoning, does not write back to business systems, and does not handle permissions or large-scale data governance. That is how it is described in public too.

Structurally it keeps to these rules: one canonical name per thing, other names kept as aliases; "business reasons" kept apart from "this run's hypotheses", each hypothesis stating what data would refute it; every entry carries a source and a status.

### Where it comes from: not only by asking people

| Source | What it gives | Reliability |
|---|---|---|
| The data itself | Hierarchies and relations (a store only ever appears under one region → it belongs to that region); a sudden jump on some day → something may have happened | The structure is fact, but field meaning needs a person; a jump cannot say what happened |
| Business system records | Price changes, campaign calendars, listings, stock-outs | High; just connect them |
| The user's documents | Weekly reports, post-mortems, org charts, supplier lists | Medium; extracted entries are marked "to confirm" |
| General industry knowledge | Supply chains, sales-season rhythms | Low; drafts only |
| Asking a person | Mechanisms, and the "why" behind events | Highest; asked only when stuck |

## 8b. External signals

Moves often come from outside the company: travel watches holidays and world events, a florist watches the weather, a factory watches demand, industry output and exchange rates.
None of this is in the user's data, the data is not the user's, and it can only show that timing matches, not that one caused the other. Three kinds:

| Kind | Examples | How it is used |
|---|---|---|
| Calendar | Autumn break, Lunar New Year, sale days | Mainly to **align the base period**: when this year's and last year's holidays fall in different weeks, year-on-year figures rise or fall artificially; remove that first, then attribute |
| Continuous external data | Weather, exchange rates, industry output, raw-material prices, industry benchmarks | Treated as external metrics; a mechanism states how it affects internal numbers and with what lag |
| News events | Wars, policy, competitor sales | **Hypotheses only**, never conclusions |

Two rules:

1. **Compare with the market first, then look for causes.** Shift-share analysis already splits a change into "moved with the market" and "your own". If the whole industry fell 10% and you fell 10%, the main cause is outside; if the industry held and you fell, break down internally.
2. **An external factor enters the conclusion only after three checks**: timing matches (the event precedes the change); the affected slice matches (a war should hit orders to that place, not everything); the size is plausible. Otherwise write "timing matches, not proven" and state what data would refute it.

Version 1: calendars and continuous data are replaceable sources, like data access, starting with file import.
News is looked up by the user's AI tool with its own web search, within the days of the change, and comes back with links as hypotheses. Nothing to configure; the demo store runs offline.

## 9. Self-improvement

Each correction is written to a file and turned into a regression case; the next similar question reads it.
Every analysis leaves a run record: which definitions version was used, which rules fired, which hypotheses were produced.
A coverage figure is tracked: of the places in a conclusion that need a business explanation, how many can cite an entry. Its rise with use is the evidence that it "learns".

## 10. Arithmetic belongs to programs

Every decomposition is computed by a script; the model never does mental arithmetic. Every algorithm is tested so that its terms sum to the total change.
Thresholds are never hard-coded; they come from the user's or the example's configuration.

## 11. How to prove it is generic

A person who was not involved follows only the getting-started flow, in two stages:

1. **First time**: after loading data and confirming the metric tree, they get an attribution that is arithmetically correct and tells them one thing they did not know.
2. **After a while, and some corrections from them**: the same kind of mistake does not recur, and they judge it close to their own analysts.

Public datasets have no answer key, so they only prove "it loads and it runs". The demo therefore carries two datasets:

- a fictional shop whose data is generated with known causes planted, the demo ending with "what it found" beside "what was planted";
- one public real dataset whose licence has been checked.

## 12. Writing rules

- Every document exists in Chinese and English, section for section.
- No jargon such as "ontology" in user-facing text; plain words instead. One exception: the GitHub topic list keeps `ontology`, because it is only there to be found by search and appears in no page text (decided 2026-11-03; the `kpi` and `duckdb` topics were left out on purpose).
- Every number has a source; facts, estimates and guesses are written apart.
- Ideas are borrowed from an earlier internal project; code and text are written from scratch, and no business content is carried over.

## 13. Not in version 1

- Multi-person collaboration (who approves, who gets mentioned in a group chat): needs a team and a collaboration tool; version 1 is for one person.
- Automatic adjustment of dimension priority: priority is guidance, not a rule.
- Model fine-tuning: all knowledge lives in files.
- Publishing to the public internet or a public repository: needs the maintainer's approval.

## 13b. Waiting for the maintainer

- **The licence.** Not chosen yet; the README says "to be decided".

  Decided 2026-10-30 by the maintainer: Apache-2.0, chosen over MIT for its explicit patent grant. The
  public dataset keeps its own CC BY 4.0 licence.
- **When to publish to the public internet or a public repository.** Before that, confirm that the design
  ideas borrowed from the earlier internal project may be shared; that is a question of company policy, not
  of technology.

## 14. Next things to research

- **How to bring news in properly** (raised by the maintainer, 2026-10-30): version 1 relies on the web search built into the user's AI tool. Next, research dedicated news sources: which exist, their licence terms, how to filter by time window and region, and how to judge that a news item relates to a particular change.

## 15. Version 0.2 (2026-10-31)

Version 0.1 answered the planted demo questions correctly but did not behave like a careful analyst on dirty
data. An audit showed it attributing a fall to an event when two days of data were simply missing, and drilling
into pure noise. These are the decisions taken to fix that. Earlier sections stay as written. Where 0.2
replaces a 0.1 rule, the rule is named here.

### Check the data before explaining it

A data-quality step runs before any breakdown: whole days missing (closing days excluded), repeated order ids,
days with far more or fewer rows than usual, a day's total several times the usual, the two periods' row
counts, a single row carrying the change, and a value that vanished while another appeared. The thresholds are
params in `rules.yaml`, each with its source.

The old check "identities hold on the data" was a tautology: a ratio is defined as one factor divided by the
other, so the product always matches. It is renamed `identities_computable` and says it only proves that every
factor can be computed. A real reconciliation (`segments_add_up_to_total`) replaces it in the list of checks.

### Tell noise from a cause

A cut names a single point only when the top group carries clearly more of the movement than its share of the
base, and when its own change is far from its own past swings. The two-group bias is gone: with 0.1's
"top share ≥ 50%" rule, the top group of a two-value dimension always qualified. When the whole number is
within its usual range, the run reports and does not drill, unless one group stands far out (see the decisions
below).

A three-day event inside a week is diluted by four ordinary days. Each group's evidence is therefore the
stronger of two calibrated tests: the week as a whole, and the strongest run of 2 to 4 days, each judged
against the same statistic on past periods (Naus 1965; Kulldorff 1997). This was found on unseen seeds, not by
lowering a threshold.

### Choose the dimension; report one cause once

Every layer scores the candidate dimensions by explanatory power × surprise (Adtributor, Bhagwan et al. 2014).
A confirmed priority still decides the first cut. A drill path counts as one cause, and the run checks it from
the other side.

### A record must be able to explain the change

Every cited mechanism or event says whether it can explain the change: did it differ between the two periods,
and does it act on mix or on each group's level? Something true in both periods cannot explain a change.
0.1's demo correction ("new customers buy a smaller first order") was such a record, and coverage still rose
from 50% to 100%; that rise was false. The demo correction is now the October offer that changed the mix.

### The market comparison is an estimate

"Following the market" now means the market's growth plus this business's usual gap to it (median over the same
past periods), in the spirit of shift-share analysis taking the lasting difference out first
(Esteban-Marquillas 1972). Both numbers are kept; the report uses the adjusted one and calls it an estimate.

### Periods that line up

Calendar months compare with calendar months; a single day compares with the same weekday a week earlier.
Unequal lengths compare daily averages, automatically when the rule chose them and on request otherwise.
History follows the same rule as the question. A past period whose two sides held different holidays is left
out of the history and named.

### Decided by the maintainer (2026-10-31)

- **Whole number within its usual range, one group stands far out: drill into it.**

  Waiting for the maintainer (raised at the 0.2 checkpoint): the average-order-value question needs this
  default, but in pure noise it fires on groups with a robust z of 4 to 7 about once in 30 weeks.

  Decided: keep it. Params `drill_quiet_total_when_group_stands_out` (true) and `group_stands_out_z` (3.5),
  source "maintainer decided 2026-10-31".
- **What happens when a data check fails.**

  Waiting for the maintainer: the checkpoint version stopped the report on any failed check.

  Decided: two levels, a param per check (`quality_check_levels`). Checks that would make the numbers wrong
  stop the report: repeated order ids, whole days missing outside closing days, a period with almost no rows
  to compare. The others are named at the top of the report and the conclusions are given: a sudden jump in a
  day's row count, a value that looks renamed, one order carrying a large share. The skill placed
  `daily_value_steady` (a day's total several times the usual, as after a unit change) with "stop", because it
  changes every amount after it. That placement is the skill's, not the maintainer's, and one param changes it.
- **Saturdays in the public dataset.**

  Waiting for the maintainer: all 53 Saturdays in the data have no invoice, and UCI does not say which days the
  retailer traded.

  Decided: treat Saturdays as closed, and say this is an assumption drawn from the data. The workspace records
  it with source "inferred from data" and status "to confirm", and the report says so.

### The run-of-days test pays for being a second test (2026-10-31)

**Decided.** The weekly test stays the main evidence, unchanged. The "strongest run of 2 to 4 days" test replaces
a group's z only when it is still stronger after a two-test Bonferroni correction: its p-value is doubled, turned
back into a z, and then compared with the weekly one.

**Why.** Running two tests per group and keeping the stronger gives noise two chances, so false alarms rise. The
correction takes the extra chance back. Sources: C. E. Bonferroni (1936); O. J. Dunn (1961), "Multiple
comparisons among means", *JASA* 56(293).

**Measured.** Ten pure-noise shops × 30 weeks = 300 weeks. Revenue drilled into 17 weeks without the
correction and 15 with it. `tests/test_search.py` now runs these ten seeds × 30 weeks and allows at most 15.
The demo questions on unseen seeds: 30/30 found.

**Why the weekly test is not corrected too.** Correcting both gave 10/300, but lost a real cause: one channel
in one region losing 80% of its orders, whose weekly z went from −2.19 to −1.90, below the 2.0 bar. The weekly
test is the one that is done anyway; only the extra test should pay for being extra.

## 16. Intake: from several tables to a workspace (2026-10-31)

The maintainer: "What makes this skill strong is not only how it presents; it should do the gathering too."
Before this, `init` read one table and the demo shop's world was written by hand, so nothing showed the
workspace being formed.

### Inferred from shape only; every inference asked

`init` takes a folder or several files. The main table, the lookup tables, the links between tables, event
records, calendars and daily series are inferred from the shape of the data, never from column names
(section 5). Every inference is a multiple-choice question with its suggested answer and the evidence: row
counts, which column is never after which, a link's coverage. Nothing enters the workspace before `confirm`,
and a link not answered "yes" is not made.

### Links by coverage

A column whose values are found in another column is a candidate link. Coverage is the share of rows that
match. Below 50% the pair is not asked about; from 50% to 95% the suggested answer is "no"; from 95% "yes".
Links are many-to-one lookups only (one row per key on the right), so a main-table row stays one row. The
thresholds are constants in `intake.py`: rules of intake, not business thresholds.

### Each row of an event table is an event to confirm

Each row of a campaign calendar or a price log becomes a world event: source "system record", status "to
confirm". The user confirms what the table is, but nobody has vouched for each row yet.

### Documents are read by the AI tool; the script checks the sentence

The script does not read prose: pulling causes out of sentences by rule is guessing too. So the user's AI
tool reads the document and proposes mechanisms or events. `propose` checks one thing: the quoted sentence is
in the document, word for word. Whitespace and Markdown emphasis are ignored; every other character must match,
and a quote under 8 characters is refused. A quote that does not match is refused. Accepted entries keep the
document path and the sentence, with status "to confirm".

### A record to confirm is not counted as explained (changes a 0.2 rule)

In 0.2 as first written, an internal record that fitted the change counted as explained whatever its status.
Now an internal record must be confirmed. One still to confirm makes the slot a hypothesis, and the report says
"possible cause, from a document (or a system record), to confirm", with the sentence. Outside events are
unchanged: they are still judged by the three checks against outside data. Every internal record the demo shop
cites is confirmed, so the four demo answers did not change.

### The demo: the same shop, both ways

`demo/intake/` splits the demo shop's data into nine tables plus one weekly report, runs the whole intake, and
writes a formation report that compares the result with the hand-written workspace, part by part.
`demo/store/` is not changed. What cannot be formed is listed as such: readable names for codes, mechanisms
such as the marketplace commission, actions and owners, comparisons, a confirmed cut order, price-volume-mix.

## 17. A readable name for every column (added 2026-10-31)

Intake and reports used to show column names as they are (`order_id`, `channel`), which a business reader cannot use.
Now:

- after reading the columns, the getting-started flow gives each column a readable name in both languages, from the
  words in the column name (`order_id` → 订单编号 / Order ID), and writes it into `draft.json`, `project.yaml` and the
  labels and dimension names of `model.yaml`;
- **these are names, not meanings**: what a column means is still asked as a multiple-choice question and never taken
  from its name;
- the person answering can override any name with `name:<column>`; words it does not know are kept as they are;
- the raw column name stays in the data and in a hover tooltip, and is not shown as text on a page.

## 18. Outside design checks; the font becomes IBM Plex (2026-11-02)

Why: our own browser check passed all 177 items, but it checks whether pages are correct (contrast, overflow,
internal words), not whether they look machine-made. The maintainer pointed at four design skills; two of them ship
checkers with fixed rules and no model. On our 22 pages impeccable found 128 findings, hallmark 271 floor
findings and 175 habitual defaults.

What was decided:

- After a build, run `node tools/design-check/run.mjs`: impeccable pinned at 4.8.0; hallmark's checker copied
  unchanged into the repository with its MIT licence and source commit (`4f6a46c`).
- Every impeccable finding and hallmark's floor and reflex tiers block; hallmark's finish tier is only reported.
- A finding may stay only if `accepted.json` names it with a reason others can check. There is one: hallmark's
  rule 20 asks for the stamp its own workflow writes; this site was not made with that workflow, so the stamp
  would be a false claim.
- Font: Geist is on impeccable's overused list; replaced with IBM Plex Sans / Mono (OFL, self-hosted Latin
  subsets, about 70 KB). Chinese still uses system fonts.
- Removed the small labels above headings, the arrows after link text and strings joined with middle dots; every
  colour comes from a named variable in `:root`; pure white became a slight tint of the report navy; spacing sits
  on a 4px grid.

Not done: the 46 finish-tier notes from hallmark (pages over 450 words, straight quotes in English, long labels)
were left alone. They do not block, but they say the pages still carry a lot of text.

## 19. Public names, confidence tiers, the knowledge-network page, the person's role, the promo film (2026-11-02)

This section puts together what was settled on the day; later pages and documents follow it.

**1. Public names.** The layer that describes the business is called the "business knowledge graph". It has two parts: the "metric tree" (the north star broken down by formula, each metric listing the dimensions it can be cut by and in what order) and the "business world description" (entities, relations, mechanisms, events, and actions with owners). The word ontology is not used in public, and "world description" alone is retired. The order in which dimensions are cut is itself a business fact, so it carries a source and a status like the metric tree does.

**2. The value comes from the whole design, not from one page.** Before making any piece (site, film, copy), check it against these seven things: north-star breakdown; horizontal (by formula factors) plus vertical (by dimension) breakdown; contributions computed by scripts, with the parts adding up to the total change; the two parts of the business knowledge graph; their visualisation; intake from several raw tables to a workspace; a correction remembered after one sentence.

**3. Facts and AI inference are kept apart by confidence.** What is collected falls into two layers: facts (what the user said, records from business systems, what the data itself shows) and AI inference (read from documents, general industry knowledge, guesses). AI inference is not treated as knowledge until a person confirms it. Where things stand: every record already carries a source kind and a status and is refused without them; a cause read from a document must quote its sentence word for word and is marked "to confirm"; an outside event must pass three checks. What is not done is the display: the graph only has one marker, "to confirm", so it does not show where an entry came from. It should tell apart, at a glance, what a person said, what the data showed, and what the AI read in a document.

**4. The skill generates the knowledge-network page.** Today the skill only writes linked Markdown pages; it has no page of its own, and the graph page exists only on the showcase site, with positions computed at build time. It will change: the skill generates, for the user's workspace, a moving knowledge-network page (nodes spread out on opening, can be dragged, settle after a few seconds; clicking a node shows its source, its status and what data would overturn it), with two views, the metric tree and the business world description, and nodes that differ by confidence. This replaces the earlier approach of computing the showcase site's layout at build time without live force layout (that choice was recorded only in internal working notes); what was rejected before was the old site's whole look, not force layout itself. The physics constants follow the open-source d3-force defaults and our own measurements, and the look is our own light style. The showcase site shows the demo shop's copy.

**5. The person's role.** Publicly the three parties are "you", "the scripts" and "the AI", with "you" explained once at the start. You only judge: whether its understanding of your business (the tables, columns and joins it recognised, the causes it read) is right, correcting a few spots; the analysis itself runs in one go. The scripts recognise tables, columns and joins. Do not say "fully automatic" or "no human needed", and do not quote counts that change with every dataset, such as the number of questions asked.

**6. The promo film.** It talks about value and strengths and says what the product solves; it does not narrate the steps. Limits belong in documents and reports, not in the film. Only measured numbers are used; anything not measured (speed against a human analyst, "verified in real business", an unqualified "zero false alarms") is not said. One thing per shot, little and large text; show who is acting before the result; each mechanism gets one plain rule and one picture. It carries three messages: an analyst-grade explanation (contribution algorithms plus horizontal and vertical breakdown, never a result taken as a cause), orders, products, traffic and campaign tables turned into a business knowledge graph by itself, and learning more about your business the more it is used, with the measured results at the end. Length 70 to 80 seconds.

## 20. Charts that cannot mislead; an honest "who should act" on a first run (2026-11-04)

An outside reader ran the tool on a public hotel-bookings file and found three chart defects and one gap in the report.

**1. The waterfall axis starts at zero.** The old code started the axis near the smallest bar end, so a +59% change (1,137,653 to 1,809,325) was drawn with the base bar 6.9 times shorter than the current bar. A bar chart with a cut-off axis misleads, so the truncation is removed rather than flagged: the base and current bars now have the real ratio (1.59), and small steps stay thin but honest, with their signed value printed above them. A drawn zero line replaces the stray axis number.

**2. The daily chart labels every Nth date.** With 31 days, 31 dates and 31 values shared two rows and overlapped (60 overlapping pairs by a 7 px per character estimate). Dates are now spaced at least 55 px apart. With many days only the largest rise and the largest fall carry a value (the smaller one is dropped when it would touch the larger). A week or less still labels every day.

**3. A cut-chart label never contradicts its bar.** The label was the share of all movement with a plus sign, so a falling group read "+14.0%". The label is now the signed change as in the table, with the share in brackets without a sign, and the chart title says what the brackets are.

**4. "Who should act" on a first run.** With no recorded action the section used to say only "No actions recorded yet." It now names the slices that carry the movement (from the run's own cuts) with their change, says no owner is recorded for them, and asks the user to say who owns it. It does not invent an owner or an action.

**5. Left as it is: the "some days have 2 to 3 times the usual rows" note.** On the public file, summed by reservation-status date, the series ramps up (weekly rows: 83 in late May, 226 late June, 846 early July), so the eight-week reference median for early August is low. A test that compares with the newer half of the reference when the reference itself is rising removed only 2 of the 10 flagged August days, and changed the flags elsewhere between March 2015 and September 2017: 22 days stopped being flagged and 8 days became flagged (121 flags became 107). Six of the new ones are low-side flags in March to June 2015. That does not show a false alarm, so the check and its threshold are unchanged. What the real data does show is a series that starts thin; a person should decide whether the first weeks of a series are to be skipped.

## 21. A blocked report speaks with one voice; a "did not check" section; true direction words; honest stop sentences (2026-11-04)

Two outside reviewers ran the published tool and found five places where a report disagreed with itself or hid what it had not looked at.

**1. A blocked report.** The head said "do not use the conclusions below", while the same page said "the breakdown below is still computed" and, in a data note, "the conclusions stand", and the Conclusion named a main cause. A report whose pre-delivery check failed now has one voice: the first block says what failed in plain words (the data-quality text, or the check's own detail) and that no number below is a finding yet. The tables stay, labelled as computed from the data as loaded. Everything that reads as a finding is left out: the main cause, the ruled-out list, what led, the drill and stop sentences, the market verdict, the owner list and the questions. Why and Who should act say the check failed. Data notes in a blocked report no longer say the conclusions stand. The rule for when a check blocks is unchanged, and so is the check count (12).

**2. Direction words.** A ratio near 1e-6 printed `fell from 0.00% to 0.00% (-0.00%)`. The word now follows the sign of the unrounded change. When base and current print the same at the precision shown, the headline says "no visible change at this precision" and gives both values with just enough digits to tell them apart. An amount whose rounded change would print as 0 now prints with its decimals.

**3. A "what this report did not check" section**, just before Who should act, in both languages. It lists only what the run holds: tables, columns and aggregations from the model; cuts made and not made; the cancelled-row rule and the rows it removed in each window (counted by reading the table once without the rule, since the loader drops those rows silently); the answer about exact copies, only for a measure that depends on it; blank share of each cut column; whether any outside event or market figure was compared; how many checks ran and which failed. The measure is stated as "those columns taken as they are, gross unless the column or a removal rule leaves refunds out". When a fact is not known the line is left out, not guessed.

**4. A quiet week.** When the run stopped at the first cut, Who should act used to print only "No actions recorded yet." It now names the two largest movers of the first cut with their signed change, says no owner is recorded, and invites the user to say who owns it. When the top group was too small to name, nothing is named.

**5. A big group that was not drilled.** With the user's single-point share at 0.5, a group carrying 70.9% of all movement was printed next to "no group moved clearly beyond the others". The stop.cut table (rules unchanged) stops for three reasons, and the sentence now follows the one that applied: it gives the share and the threshold, then says the total is within its usual range, or the group moved in step with the others, or its change is within its own swings, with the numbers. The ruled-out line carries the same share.

**What went wrong on the way.** The first version of the section read `column` from every measure, and a row-count measure has none; the full suite caught it (one failure out of 390), and a regression test now covers it. My first check that the new test failed without the change removed the whole section, which proves nothing about that line; I repeated it with only the one line switched off.

**Not changed.** The label of a blank dimension value (another change owns it) and the rule that decides when a check blocks.

---

## 2026-11-27: Measure additivity and ratio bounds check

Decision date: 2026-11-27. Decided by: maintainer.

**1. Why check grain before identifier.** The old `is_identifier` only looked at "integer with ≥30% unique values", which misclassifies daily totals in a per_date table (visits per day) as identifiers. Asking first "what is one row of this table?" tells us that a per_date table's numeric columns are daily totals. This follows "read the shape of each table, never what a column is called" (AGENTS.md).

**2. Why not column names.** Names like `visits`, `count`, `id` are unreliable: a per_date `order_id` may be a daily order count; a per_event `visits` may be a session id. Shape (rows per date, uniqueness, range density) is objective; names need domain knowledge and vary by language.

**3. Measure additivity.** Each measure carries `additivity`: `additive`, `distinct_count`, or `non_additive`. Classification uses table grain:

- **per_date**: daily totals. Typical integers are additive/sure. A nearly-unique dense integer sequence is **unsure** and raises `agg:<column>` so the user chooses.
- **per_event**: may have identifiers. Dense high-uniqueness integers are identifier candidates; mid-uniqueness is unsure and asks `agg:`.

**4. Ratio bounds check.** Check #13 `ratios_within_bounds`: a count/count "part over whole" ratio cannot exceed 1. The check walks every ratio in the metric tree the run expands (`tree["identities"]` / `_expand`), not only direct factors of the asked metric. So a conversion rate under revenue → orders → conversion is caught even when the question is about revenue. An old workspace that counted visits as distinct ids (10571% conversion) is blocked by this check alone.

**5. Validation.** `additivity` must match `agg`. Missing additivity is allowed for backward compatibility.

**Known limitation.** In a one-row-per-day table, daily distinct counts (e.g. daily unique visitors) get summed as daily totals. That overcounts across the period, and the ratio check cannot catch it. Such data needs a user answer to the `agg:` question or a manual `agg: count_distinct`.

**Files changed.** `draft.py`, `intake.py` (grain, `agg:` follow-up), `validate.py`, `run.py` (tree-wide ratio check), `workspace.py`, `defaults.py`, `report.py` (zh/en check name), `site/templates/_appendix.html.j2` (minimum template change so `site/build.py` finds the new check name).

**Tests.** `tests/test_measure_additivity.py`.

---

## 2026-11-27: Six steps in the docs, phase labels in the run record, and three tiers of checks

Decision date: 2026-11-27. Decided by: maintainer.

**1. Two-phase six-step structure.** Documentation describes:
- **Input phase** (no P-number): recognise tables and build the workspace (once, reused)
- **Per-question phase**: P0 frame the question → P1 data health → P2 mathematical analysis → P3 real-world causes → P4 actions and owners → P5 report and store. If P1 finds the data insufficient or the question invalid, go back to P0.

Each analysis step in `run.py` is tagged with its phase (P0–P5) in the run record, including the final `record` step as P5.

**2. Three tiers of checks.** Pre-delivery checks are split into:
- **wrong** (blocks report): workspace_valid, identities_computable, segments_add_up_to_total, every_decomposition_closes, contribution_shares_sum_to_100pct, ratios_within_bounds
- **data** (flags data_suspect but doesn't block): data_quality, windows_same_length, base_has_data; later also cut_errors (see 2026-12-04)
- **evidence** (informational only): every_slot_explained_or_flagged, explanations_fit_the_change, outside_events_not_stated_as_fact, every_cut_went_through_a_decision_table

The `blocked` flag only triggers for `wrong` tier failures. Unknown check names default to the blocking (`wrong`) tier. `data_suspect` is a new flag for `data` tier failures.

**3. Evidence tiers for causes.** Three evidence tiers:
- Data-verified: `explained` status with citations that passed all checks
- Sourced-to-confirm: `hypothesis` status from documents or system records
- AI-inferred: defined in docs; the AI may propose a cause labelled AI-inferred, but must never make up numbers

**4. Changes to AGENTS.md rule 5.** The old rule "A cause is a sourced record, not a restated result" is replaced with: "'Where it moved' (P2) is computed by scripts; 'why it moved' (P3) is a hypothesis ranked by evidence."

**Files changed.** `AGENTS.md`, `AGENTS.zh.md`, `SKILL.md`, `SKILL.zh.md`, `run.py` (PHASES, CHECK_TIERS, phase labels, tier field, blocked/data_suspect), `report.py` (data-tier first line, suspect markers).

**Tests.** Updated `test_adversarial.py`, `test_blocked.py`, and other files that asserted `blocked` for data-tier failures.

---

## 2026-12-01: HTML report pages in two layers, no frontend build

Decision date: 2026-12-01. Decided by: maintainer (implemented in this change).

**Why an HTML report.** Markdown alone is hard to navigate for a full run: conclusion, every step (intake and P0–P5), traces, checks, and the source of each key number. A single offline HTML file lets a stranger open the result and see where every claim came from.

**Why two layers.** The workspace (metric tree, world description, rules, corrections) is reused across questions — the structure layer. One question's conclusion, traces and gaps are the case layer. Mixing them made people think the workspace was rebuilt every time.

**Why no frontend build / jinja2 in the skill.** The skill's runtime stays `pandas`, `pyyaml`, `openpyxl`. HTML is template files plus string replacement (same pattern as `netpage`). The demo site may keep Jinja2; it is not a skill dependency.

**Also:** every `confirm` round writes `intake.html`; successful confirm and `correct` refresh `knowledge.html`. Fingerprint is SHA-256 of `record.json` without `created_at` / `fingerprint`. Rebound (R2) is only for period-over-period history, not yoy.

**NoSlotError.** `followup.NoSlotError` inherits `ValueError` (not `KeyError`). Callers that only caught `KeyError` must also catch `NoSlotError` / `ValueError`. The CLI already treats `NoSlotError` specially with a bilingual message.

**Report page check cards.** The summary cards count the three delivery tiers separately (6 wrong / data / 4 evidence; data was 3 items, then 4 after cut_errors) and keep the 7 P1 data-health checks apart; they must not say “two blocking kinds”.

---

## 2026-12-04: Empty base vs a cut that cannot be computed

Decision date: 2026-12-04. Decided by: maintainer (implemented in this change).

**Problem.** `base_has_data` used to mean “no ValueError from any cut”. One dimension that could not be decomposed (for example a ratio cut whose groups have a zero denominator in the base while the whole base still has rows) made the report say the whole base was empty, fold Why and Who into “see the conclusion”, and still print base values in the appendix tables.

**Decision.** Split the two cases:

1. **`base_has_data` (data tier)** — fails only when a comparison window the run needs is empty for the metric under the current filters: row count 0 via `Workspace.group_size` on the measure, or denominator total 0 for a ratio via `Workspace.total`. Always checks current and base; with `previous: true`, also the previous period and that period’s base. Any empty window fails. Detail names which window (dates) and whether it was row count 0 or denominator 0 (Chinese and English). The conclusion lead names both current and base when both are empty.
2. **`cut_errors` (data tier, new)** — fails when `s["errors"]` has cut failures and the base window is not empty. Detail names each dimension and the error (Chinese in zh reports). When the base window is empty, the check is recorded as skipped (`status: skipped`) and the appendix / HTML checklist show “skipped” / 「跳过」, not pass. Report wording for a cut failure goes only in the data-note and Why lists; the conclusion and Why/Who still run.

**Boundary cases.** Base window empty and a cut also erred → `base_has_data` fails; `cut_errors` skipped. Base not empty but every cut failed → conclusion still shows the overall change; Why says no dimension could be cut and lists each reason in the report language; Who says to check those dimensions’ base data and run again. `identities_computable` is skipped only when the base window is empty (no longer skipped merely because one cut raised). When comparison windows are empty, the data-quality sentence (for example monthly source vs weekly window) stays in the report body under the empty-window lead.

**Tier list (data).** data_quality, windows_same_length, base_has_data, cut_errors.

**Files.** `run.py`, `report.py`, `reportpage.py`, `site/templates/_appendix.html.j2`, `docs/decisions.*`, README, `tests/test_base_vs_cut_errors.py`, new diagrams under `site/diagrams/base_vs_cut_*.py` and `cut_error_flow.py` (do not touch shared `style.py` / `design_overview`).

**Tests.** `tests/test_base_vs_cut_errors.py` (A–F, previous-window cases, denominator-zero-with-rows). Adversarial set unchanged; before/after check table in the pull request. Existing count expectations updated: `test_blocked` 13→14, `test_notchecked` 9→10, `test_reportpage` data 3→4, `test_report_v2` comment 3→4 data; `test_data_notes` keeps monthly/whole-month wording in the report body when the base is empty.

**Newly caught empty windows.** A weekly window on a month-dated source (every row on the 1st) has row count 0; `base_has_data` now fails. Previously it could pass when no cut raised ValueError. Covered in `tests/test_data_notes.py`.

---

## 2026-12-04: Appendix treats a missing check status as not skipped

Decision date: 2026-12-04. Decided by: maintainer (implemented in this change).

**Problem.** After cut_errors began writing `status: skipped`, the site appendix template read `c.status` for every gate check under Jinja2 `StrictUndefined`. `step_checks` only sets `status` when a check is skipped; every other check has no `status` key, so `site/build.py` failed on the first ordinary check.

**Decision.** Keep the data shape: only an explicit skip carries `status`. The appendix template treats a missing status the same way `report.py` and `reportpage.py` already do (`c.get("status") == "skipped"`): missing means not skipped. CI now runs `uv run --frozen python site/build.py` so a broken site build fails before merge.

**Files.** `site/templates/_appendix.html.j2`, `.github/workflows/ci.yml`, `tests/test_site_appendix.py`, `docs/decisions.*`.

---

## 2026-12-04: Onboarding E1 drafts, data checks, and user confirmation

Decision date: 2026-12-04. Decided by: maintainer (onboarding PR).

**Decision.** **E1** (`explore`) may draft families, dimensions, relations, and must-answer items from shape and evidence only (`source.kind: inferred`, `status: proposed` on the hypothesis card). The AI does not promote drafts to definitions in conversation. Scripts run **data checks** on exploration relations and key grain; failures **retire** the item with a `check` code in `model.yaml`. **E2** (`confirm-card`) is where the user confirms, edits, or marks `unknown` per item; only answered `confirm`/`edit` lines become `user` + `confirmed`. Industry choices are **options on the card mid-probe**; template **packs apply only after** the user selects an industry on confirm-card (**unset = no pack**). `ACCEPT_ALL_CONFIRMS=false` is **locked** in code.

---

## 2026-12-04: One hypothesis card, one direction confirmation (E2)

Decision date: 2026-12-04. Decided by: maintainer (onboarding PR).

**Decision.** Each explored workspace gets **one** hypothesis card (`card.yaml`, write-only). A single `card: approve_direction` records **direction**, not facts: inferred/default lines the user did not individually confirm stay drafts. `run` and `followup` require that approval (`card_approval` in `model.yaml`); CLI exit code **4** on block. `regress` passes `gate: regress` via `evolve.regress` only. Legacy workspaces without exploration markers are ungated (`card.state: absent`). Hashes come from model definition content, not from reading `card.yaml` back.

---

## 2026-12-04: P2 route, outside-network scan, and residual (C4)

Decision date: 2026-12-04. Decided by: maintainer (onboarding PR).

**Decision.** P2 uses the E2 network as a route, not a boundary. When the workspace has families and the user did not state an order, the next cut is data quality, then formula factors, then a ratio's own split, then a drill in family order (a confirmed order, else the selected industry pack, else the default). `other` and `filter_only` are not drilled. A family is skipped when the best score outside it is at least twice the best score inside it, and strictly greater; if every family is skipped, the cut falls back to the highest score. Every cut on a workspace that has families records `rule`, `reach` (`in_network`, `outside_network`, or `unsupported`), and `based_on_inferred`. A workspace with no families keeps today's pure score. Those cuts do not gain reach labels.

An explored run then scans every cut-eligible single column the route did not cut. The top three by share of change are kept, and surprise is the Jensen-Shannon distance already used to score a cut. The report always has "Checked outside the network". A scan that raises is recorded as `status: error` and the run continues; that entry does not fail `cut_errors` and does not by itself mark the report suspect. The first line and the conclusion paragraph name only `reach: in_network`. Outside numbers stay in the outside, alternative, and residual sections, with the label "outside the network, definitions unverified".

The residual splits the in-window change into five disjoint sets, A through E, by writing a transient `__residual_set` column and reading the totals back through `Workspace.total`. The column and the daily and unique caches are cleared on the way out, including when a later step raises. An additive measure, and a ratio whose parts are additive and share a source and a date, must close. A measure that does not add, or a ratio across two sources, is `unsupported`. `revise_card_suggested` is a **report prompt only** (not a finding): when outside cells measured on their own move more than set A, the Alternative/Residual sections say the hypothesis card should be revised. Multi-column outside pairs are deferred. `tests/test_understanding_eval.py` exercises these paths on frozen fixtures (C7).

---

## 2026-12-05: Four analysis-product cards (metric definition, main problem, question scope, waterfall)

Decision date: 2026-12-05. Decided by: maintainer (task cards).

**Decision.**

1. **Metric definition on first use.** When a metric with `status: proposed` is about to be computed, `run` stops (`MetricDefinitionNeeded`, CLI exit 3) and asks how it is defined — especially the denominator — before any main decomposition uses that formula. Already-confirmed definitions are reused. Approving analysis direction does not confirm every formula. A formula pack may suggest a default denominator but must list every other count-like metric in the workspace (and an "other" option); the rule is not "always use quantity". Confirm with `correct` type `confirm_metric`.

2. **What counts as a main problem.** Explanation cells are judged with three separate numbers — contribution, excess multiple (contribution share ÷ base-period share), and share change — never one combined score. High contribution that is expected (few values with excess near 1, or a large base share with excess near 1) is not a finding. If nothing passes, the report says general change, shows distribution and residual, and does not invent a main cause or a main/secondary boilerplate pair. Data-quality placement or a first cut does not replace this judgment. Few values may still pass when excess multiple and share change are clearly large. Thresholds are named example params and are **not calibrated** in this change.

3. **Question-stated filters define scope.** Filters from the question (or `--filter` / named scope) set `question_scope`. Later cuts and outside scans happen inside that range; those dimensions are never cut again or reported as findings. Other dimensions are still decomposed inside the range.

4. **Contribution waterfall as a general method.** After choosing a dimension, the change is split across main enum values plus a separate residual step so shares add to 100%. Residual is never folded into the top item or dropped. Multiple dimensions may each get a waterfall (`charts.waterfalls`) for comparison. The method is taught with abstract counterexamples, not a specific past chart or case story.

## 2026-12-05: Cross-dimension waterfall accounts for 100% of net change

Decision date: 2026-12-05. Decided by: maintainer (task outcome).

**Decision.** The outward P2 result after a completed decomposition is:

1. **One accounting sentence** that covers 100% of the net change: how much comes from which already-selected key members, how much offsets, how much remains (`narrative.decomposition_sentence`). Built from the same main chart; P5 cites it and does not re-select or re-judge members.
2. **One cross-dimension contribution waterfall** (`charts.waterfall`, `kind: cross_dimension`) with those key members together and a residual step that is always present. Main labels are signed shares of the net change; absolute amounts may be secondary. Shares including residual sum to 1.0. Overlapping contribution across dimensions is allocated once (incremental / mutually exclusive).
3. **Selection stays the three-gate AND** from explanation-cell judgment, with the existing example default thresholds unchanged in this change. The chart places already-selected members; it does not decide who is a key member. Failures stay in residual / general-change distribution and are not promoted to fill the chart. A concentrated residual may get a note only.
4. **Per-dimension waterfalls** (`charts.waterfall_details`, alias `charts.waterfalls`) are details only — not the main conclusion and not one-main-chart-per-dimension.

Out of scope here: full vac-ba grid-table pipeline, drill-down budget selection, outlier-order exclusion/recompute.

## 2026-12-05: Residual is never the decomposition or the main finding

Decision date: 2026-12-05. Decided by: maintainer (task outcome).

**Decision.** Residual is an accounting leftover after a real split — not a dimension, not a dimension value, and not the main finding.

1. When the key-member set is empty (nothing passed the three gates), the main waterfall still decomposes the net change with the analysis cut already computed. That cut's dimension values are shown as the distribution of a **general change** (offsets visible; shares still sum to 1.0). Residual on that chart is only groups not listed — never the entire net change relabeled as Residual / 余差.
2. Members that failed the gates are not promoted into key members / main causes to fill the chart. Showing them as that general-change distribution is allowed; calling them key members or main causes is not.
3. The one accounting sentence (`narrative.decomposition_sentence`) says this is a general / spread change and then states that distribution. It must not use wording like "no key members; residual 100% remains" / "无过关关键成员；余差 100%为剩余". P5 still cites the sentence and does not re-judge.
4. The outward draft must not name two conflicting main-reason rules: when three-gate judgment says general change, the breakdown must not also cite the single-point / 50% dominance line as what led. Do not retune three-gate or single-point thresholds.
5. Tests stay abstract (empty key-member set → no lone residual-100% main step; residual steps have no dimension / member key; sentence does not treat residual as the explanation). Do not encode any particular week's members or shares as a gold standard.

Three-gate thresholds are unchanged.

## 2026-12-06: General-change report charts and CI browser check

Decision date: 2026-12-06. Decided by: maintainer (task card S-16).

**Problem.** After residual rows became `kind: "others"` on the main waterfall, the general-change marketing template (`_r_general.html.j2`) still lacked `data-others`, so `charts.js` crashed on `.replace` when drawing East-last-week (zh/en). The same template also had no daily/onset chart slot, so browser-check rule 8 failed even after the crash was fixed. CI only built the site and never opened a browser.

**Decision.**

1. Keep residual as its own waterfall step. Align the general-change template with the script: add `data-others`, and add a daily chart slot that draws existing `*.daily` site-data. Do not relax browser-check rule 8.
2. The accounting sentence uses human segment labels (not raw `dimension=key` codes) so case HTML stays within the browser-check ban on ascii engine codes.
3. Site generation runs intake in a temp workspace and does not rewrite tracked demo/intake capture files.
4. CI runs `tools/browser-check` after site build (npm install under that folder; Chromium/Chrome on the runner via `CHROME` or discovered paths).

**Files.** `site/templates/_r_general.html.j2`, `site/assets/charts.js`, `skills/.../narrative.py`, `skills/.../waterfall.py`, `demo/intake/run_intake.py`, `site/sitedata.py`, `.github/workflows/ci.yml`, `docs/decisions.*`.

## 2026-12-07: Ratio cross-dimension waterfall closes; main chart is checked

Decision date: 2026-12-07. Decided by: maintainer (task card S-19).

**Problem.** For ratio metrics, the cross-dimension waterfall treated each member's own rate change as its contribution to the total rate change. Nested members then hit 0/0 (NaN); even finite steps were wrong. Self-checks never read the main chart, so they still passed. String filter keys against int columns could miss rows; `0` and `"0"` shared a cache entry. `sources.aggregate()` had the same type gap.

**Decision.**

1. **Ratio main chart:** partition rows into mutually exclusive blocks (member order by |standalone|, then dimension, then `key_str`), run one `divisive.decompose`, and use each block's total contribution as the step. Empty blocks (no rows in either period) are dropped from steps, kept in `blocks` with `dropped: true`, and named without numbers in the accounting sentence. Additive metrics keep exclusive row allocation (`method: exclusive_additive`).
2. **Non-additive ratio parts** (numerator or denominator not additive by day): do not draw a cross-dimension main chart; say so in plain words; `main_chart_adds_up` skips.
3. **No cut this run:** do not invent a distribution and do not print "no key members; residual 100% remains". Sentence and chart slot: no cut was made, so there is no breakdown. Key-member steps only use dimensions that appear in `s["cuts"]`.
4. **New check `main_chart_adds_up` (wrong tier):** reads `charts.waterfall` only; finite steps; steps close to net; shares sum to 1. Skips when `base_has_data` failed or there is no main chart (`pass=True`, `status=skipped`). Failure clears the numeric accounting sentence.
5. **Write gate:** before writing record/Markdown/HTML/SVG, replace non-finite floats with null/`—`; `record.json` uses `allow_nan=False`. Further non-finite finds re-fail `main_chart_adds_up` (no second check name).
6. **Type matching (from #15, verbatim in `workspace.py`):** `_coerce_to_series` / `_cache_key_value`; apply in `_apply_slice_filters`, `_daily_frame` cache keys, and `group_size`. Also coerce in `sources.aggregate()` via delayed import. `key_str()` unchanged. Missing-column silent skip in `_apply_slice_filters` is from #15's text, not a new choice here.

**Not in this PR (from #15):** pending empty Why/owners, `chart_matches_text`, `actions_and_owners_recorded`, `nunique_in_scope`, "absorbed" wording, and the route/narrative/report changes and count asserts that go with those.

**Files.** `skills/.../waterfall.py`, `ops/divisive.py`, `workspace.py`, `sources.py`, `narrative.py`, `run.py`, `report.py`, `reportpage.py`, `site/graphdata.py`, `site/templates/_appendix.html.j2`, `references/operators.md` / `operators.zh.md`, `tools/browser-check/check.mjs`, `tests/test_ratio_waterfall.py`, `tests/test_type_matching.py`, check-count asserts, `docs/decisions.*`.

## 2026-12-08: Scalar exclude normalisation; offset = negative share of net

Decision date: 2026-12-08. Decided by: maintainer (task card A1 + A3).

**Problem (A1).** `_with_run_exclude` built `merged = {k: list(v) ...}`. A scalar scope exclude such as `{device_type: "mobile"}` became `list("mobile")` → `['m','o','b','i','l','e']`, so while an exclusive waterfall step ran the exclusion silently stopped applying (even with no prior members). The same exclude as a list did not. An integer exclude raised `TypeError`. Ratio exclusive partitions use the same helper.

**Problem (A3).** `decomposition_sentence_payload` treated a step as an offset when `share * net < 0`. `share_of_net` is already signed relative to the total (positive = same direction). When net < 0 that product is negative for every same-direction group, so they were labelled "offsets" and true offsets were not.

**Decision.**

1. **A1:** Normalise every exclude value with `workspace._as_filter_values` before merging prior members (list/tuple/set stay sequences; anything else is a one-element list). Compare prior members by value so an already-excluded value is not added twice. Restore the original `ws.run_exclude` object exactly afterward. Harden `workspace._apply_slice_filters` exclude coercion the same way. Do not retune thresholds or the three gates.
2. **A3:** A group is an offset only when `share_of_net < 0`. One named helper `moves_against_total(step)` sits next to `_attach_share_of_net` and is the only share-sign rule for the accounting sentence. Negative shares keep U+2212 via `_signed_pct`. `narrative.build`'s `value * sign < 0` on raw segment values is a different (already-correct) rule for the older offsets list; leave it.
3. **Not in this PR:** A2 (headline cut choice).

**Files.** `skills/.../waterfall.py`, `workspace.py`, `tests/test_fix_a1a3.py`, `docs/decisions.*`.

## 2026-12-22: Ratio bounds need aggregation-error evidence; landing assemble hands profiles to the model

Decision date: 2026-12-22. Decided by: maintainer (landing L3 hardening / code review).

**Overturned (part of 2026-11-27 §4).** The old `ratios_within_bounds` rule treated every count/count ratio as a part-over-whole proportion that must stay in [0, 1]. That guessed from units. A legal ratio such as orders per guest can exceed 1; blocking on that alone was wrong. The `proportion: true` flag is also not a gate.

**Decision.**

1. **Delete the count/count guess.** `_is_proportion_ratio` always returns false. Ratio > 1 alone is a hint on `notes`, never a block.
2. **Block only with independent aggregation-error evidence** on a ratio in the expanded tree: for example a volume-role measure (`visits` / amount / …) using `count_distinct` on a column that is not a declared source key (the old visits-as-ids bug), summing a source key, or knowledge that says `sum(col)` while the measure uses `count_distinct`. When evidence fires, the detail still quotes the observed totals (so `test_old_visits_count_is_blocked` keeps its 10571% assert) without relying on the deleted guess.
3. **Landing assemble does not decide id or date columns for the model.** No about-list stuffing into `date_columns`. Emit `column_profiles` (sample, nunique, field description). Missing date column → `AssembleError`. Asked dims keep knowledge-declared business columns; only the declared source key is dropped. Source kind/status are soft presentation labels. `landing.json` counts as new route for `sources_used` / `recalc`.

**Files.** `run.py`, `assemble.py`, `explore.py`, `validate.py`, `workspace.py`, `tests/test_landing_l3_hardening.py`, `docs/decisions.*`.
