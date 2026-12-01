# analyst-in-a-box

[中文](README.zh.md) · [Live demo](https://weigezi.github.io/analyst-in-a-box/en/) · [Install](#install) · [Trial guide](docs/trial.en.md)

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![ci](https://github.com/weigezi/analyst-in-a-box/actions/workflows/ci.yml/badge.svg)](https://github.com/weigezi/analyst-in-a-box/actions/workflows/ci.yml)

## Turn the few tables you have into an AI analyst that answers questions, in one go.

Ask why a number moved. Get the cause, who should act, and a breakdown that adds up to the total.

<p align="center"><img src="docs/assets/session.en.png" width="720" alt="A session: 'Revenue fell year on year last week. Why?' Data health 7 checks, 9 pre-delivery self-checks and 4 evidence checks all pass, then the answer: revenue down 9.6%, the marketplace lost 79 thousand, the website gained 35 thousand, and a cause on record from 12 October."></p>
<p align="center"><sub>Demo shop with generated data. <a href="docs/assets/demo.mp4">Watch the 76-second film</a> (on-screen text is in Chinese).</sub></p>

**12 published attribution methods &nbsp;·&nbsp; 7 data-health checks (P1) &nbsp;·&nbsp; 9 pre-delivery + 4 evidence checks (P5, three tiers) &nbsp;·&nbsp; every run writes a traceable HTML report &nbsp;·&nbsp; 30 of 30 planted causes found on shops it was never tuned on &nbsp;·&nbsp; 466 tests**

<a id="install"></a>

```bash
npx skills add weigezi/analyst-in-a-box
```

Needs an AI tool that loads Agent Skills and can run a terminal, and Python 3.10 or later (it installs `pandas`, `pyyaml` and `openpyxl` if they are missing). If your default `python3` is older (macOS ships 3.9), ask the tool to run the scripts with `uv run --python 3.10 --with-requirements scripts/requirements.txt python scripts/aib_cli.py ...`. Running this repository's tests and building the demo site need Python 3.11 or later.

Then ask your AI tool:

> Here is our order table (path). Why did revenue fall last week?

It asks what each column means instead of guessing from names, then answers in the same conversation. When it cannot tell whether a column can be summed directly (for example daily visitor counts), it stops and asks, and records the answer as user-provided.

## Several breakdowns, one total

Revenue fell 43,159. The skill splits that several ways and each adds up to it: by formula (conversion rate −35,366, order value −17,084, visits +9,291), by channel (marketplace −79,168, website +34,816, app +1,193), and by category into volume, price and mix (volume −26,596, price −3,339, mix −13,223). It keeps cutting only where one group stands out, and stops where the groups moved together.

<p align="center"><img src="docs/assets/split.en.png" width="460" alt="Breakdown tree from the total change of −43,159 down to the marketplace, with the cause on record and the channel manager's next step."></p>

Scripts do all the arithmetic. They use methods published elsewhere (BEA contributions for sums, LMDI-I and Shapley for products, Kitagawa for ratios, among 12 in all), each with its citation in [`operators.md`](skills/analyst-in-a-box/references/operators.md).

Keep the two check sets apart:

- **7 data-health checks (P1):** can this period's numbers be trusted (`quality.checks`).
- **13 pre-delivery checks (P5):** three tiers — 6 Wrong (arithmetic; a failure blocks the report), 3 Data (a failure marks the report suspect), 4 Evidence (reference only; never block).

## Every step is visible

Every `run` also writes an offline HTML report (`report.zh.html` / `report.en.html`) alongside the Markdown reports. The page has two layers:

- **Case layer (this run):** one-line conclusion, full report, seven-cell flow (intake → P0–P5), process and trace, provenance for every key number.
- **Structure layer (workspace):** metric tree, knowledge graph, measure additivity, corrections and regressions, source counts, versions — reused for every question.

Click a number to see `file · field path`.

<p align="center"><img src="docs/assets/report.en.png" width="720" alt="HTML report “This run” tab: one-line conclusion, check counts, coverage, fingerprint."></p>
<p align="center"><img src="docs/assets/workspace.en.png" width="720" alt="HTML report “Workspace” tab: source counts, measure additivity, knowledge graph."></p>

## A cause is a record, not a restated result

"The marketplace fell" is where the money went. It does not say why. A cause has to be a dated record with a source, and the scripts test whether it can explain this change:

- it differs between the two periods;
- it starts on the day the change started;
- without it, the other channels look normal (+10.8% against a usual +7.7%).

In the demo, the record reads: from 12 October the marketplace changed its fee terms and our listing lost its placement (source: partner contract log, confirmed). That workspace was written by hand, so it also names an owner (the channel manager) and a next step. A workspace formed automatically from the tables and a weekly report reaches the same main cause, marks it "to confirm", and leaves the owner empty until you fill it in.

## It says when the data is wrong

Three tiers of pre-delivery checks:

| Tier | What it checks | What happens when one fails |
|------|----------------|----------------------------|
| **Wrong** | Arithmetic invariants (segments add up, contributions sum to 100%, ratios within bounds) | Report **blocked**; the page shows which check failed; no conclusions delivered |
| **Data** | Data quality (enough days, no duplicate ids, and similar) | Report proceeds but first line flags **Data in doubt**; conclusions marked in doubt |
| **Evidence** | Explanation quality (every slot explained or flagged, outside events labelled) | Informational; each cause carries its evidence tier |

Unequal windows are not treated as in doubt: they are compared on daily averages automatically, and the first line states each period's day count. An empty base period is separate: the first line says the base has no data and cannot be compared, no change figures are printed, and no causes or owners are named.

Two missing days, or an order file loaded twice, and the report flags it at the top instead of a story. Broken arithmetic stops the report outright. A quiet week is reported as quiet. This was tested on 15 trap cases: 12 with nothing planted (0 false alarms) and 3 with a real cause planted (0 misses).

Pure noise is not free: over 300 noise-only weeks it still drilled into a single point 15 times for revenue (5.0%) and 7 times for order value (2.3%).

## Tell it once, it remembers

Say "from 1 October, new customers get a greeting card with a fruit basket". It stores your sentence as a dated record with your words as the source, uses it the next time that question comes up, and writes a regression check. The share of the order-value change it could explain went from 0 to 100%. Delete the record and the check fails (1/1 becomes 0/1).

<p align="center"><img src="docs/assets/learn.en.png" width="760" alt="Before and after a correction: the same report without and with the user's sentence, and the explained share going from 0/1 to 1/1."></p>

What it keeps is sorted by confidence. Facts are what you said, records from your systems, and what the data shows. AI inference is what was read from documents, general industry knowledge, and guesses, and it stays a draft until a person confirms it.

## Orders, products, traffic and campaign tables grow into a business knowledge graph

Give it what a shop's systems export (the orders table, a product list, a city lookup, traffic, the campaign calendar, the price-change log, holidays, weather and a market index) plus a weekly report. The scripts work out the main table, the lookups, how the tables join and which hold events; every guess comes back to you as a multiple-choice question. In the demo, nine tables (226,814 orders) became a workspace in about 3 seconds of script time once the shop owner's answers were in. It has two parts: a **metric tree** (what breaks down into what, and in which order each metric is cut) and a **business world description** (entities, mechanisms, dated events, actions and owners, each with a source and what would overturn it). Items still waiting for your confirmation are drawn dashed. Each confirm round refreshes this picture as `intake.html`; the successful round also writes `knowledge.html`.

<p align="center"><img src="docs/assets/world.en.png" width="760" alt="The business world description of the demo shop: events on a timeline, mechanisms, entities by dimension, metrics, and actions with owners."></p>

## Who does what

- **You** check that it understood your business (the tables, columns and joins it recognised, the causes it read from your documents) and correct a few spots.
- **The scripts** recognise tables, columns and joins, compute every number and run every check. The run follows the two-phase, six-step skeleton in [`AGENTS.md`](AGENTS.md).
- **The AI** understands the question, writes the explanation in plain words and proposes candidate causes from your documents.

## Measured

All of this was measured on generated data or one public dataset, not on a real business.

| What | Result |
|---|---|
| Planted causes found, 6 generated shops never tuned on, 5 questions each | 30 of 30 |
| Trap cases (12 with nothing planted, 3 with a cause planted) | 0 false alarms, 0 misses |
| Every breakdown sums to the total change | 466 tests pass, and the same check runs before each report |
| Script time per question, Apple Silicon Mac | median 0.31 s (AI reading and writing time not included) |

## Try it

- Questions that work on the demo shop: why revenue fell; why the east region fell more than the rest; why order value dropped; whether June grew by selling more or charging more; why the app grew slower than the web.
- Orders, products, traffic and the like: put them in one folder, with a weekly report if you have one.
- No data of your own? Clone the repository (`git clone --depth 1 https://github.com/weigezi/analyst-in-a-box`), then ask your AI tool: "Here is `demo/public/data/invoices.csv.gz`, a UK online retailer's invoices from 2010 to 2011 (UCI Online Retail, CC BY 4.0). Why did revenue change in the week of 3 October 2011?" This retailer's weekly revenue swings between −57% and +85%, so most weeks, including this one (+51%), come out as "within the usual range, nothing stands out". That is a result too: it tells you a change is not worth chasing. After the run, open `report.en.html` to see every step and provenance. The data has no answer key, so it shows that real data loads and gives a checked report, not that the answer is right.
- From a terminal: `python3 skills/analyst-in-a-box/scripts/aib_cli.py init your_data.csv --workspace ./aib-workspace`
- Build the demo site from real runs: `uv run python site/build.py`. Run the tests: `uv run --frozen pytest`

## Documentation

- [Purpose and design](AGENTS.md): what it is for, how we know it works, the seven pillars. Read this first.
- [Trial guide](docs/trial.en.md): trying it on your own business, and what to send back.
- [Decisions](docs/decisions.en.md): why it is built this way.
- [Several tables to a workspace](demo/intake/README.md) and [the public dataset](demo/public/README.md).
- [Contributing](CONTRIBUTING.md) and [security](SECURITY.md).

## Status

First public release. Tested on a generated demo shop, six more generated shops, the trap cases, and one public dataset (UCI Online Retail, CC BY 4.0). That dataset shows real data loads and yields a checked report; it has no answer key, so it does not show the answers are right. Nobody outside the project has tried it on their own business yet; the [trial guide](docs/trial.en.md) is how that changes. Not done yet: third-order questions, and news sources other than your own web search.

Found a bug, or tried it on your data? Open an issue. Licence: [Apache-2.0](LICENSE); the data in `demo/public` keeps its own licence.
