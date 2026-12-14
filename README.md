# analyst-in-a-box

[中文](README.zh.md) · [Live demo](https://weigezi.github.io/analyst-in-a-box/en/) · [Install](#install) · [Trial guide](docs/trial.en.md)

<p align="center">
  <img src="site/assets/hero.en.svg" width="100%" alt="analyst-in-a-box: hand over a few tables and the AI learns your business; ask why a number moved and it finds the cause, names who should act, and writes a report.">
</p>

Hand over a few tables and the AI learns your business. Then ask why a number moved: it breaks the change down, finds the cause, says who should act, and writes a report.

<details>
<summary>Full architecture diagram (click to open)</summary>

![Four intake steps: name tables, link tables, name fields, build metrics](site/assets/arch_full.intake.en.png)

![Six steps, and the back-to-question loop (partial)](site/assets/arch_full.steps.en.png)

![Four loops: back to the question, correction, ask when needed, documents to confirm](site/assets/arch_full.loops.en.png)

![The self-evolution loop is still planned](site/assets/arch_full.plan.en.png)

[Open the full diagram as one image](site/assets/arch_full.en.png)

</details>

**The aim is to use an analysis architecture to develop an existing AI into something like an analyst, at very low cost.**

Put tables such as orders, products, traffic and campaigns in one folder, answer the multiple-choice questions the scripts list, and a ready-made AI tool can finish one analysis of why a number moved and who should act next: **onboarding** once per workspace (Hand over tables → Q&A probe → Confirm the map), then the six solving steps on each question (Clarify the question → Data health check → Break it down → Reality check → Actions & owners → Report). It does not train a new model. Very low cost is a goal, not yet shown.

## Two starting assumptions

- **Basics.** The knowledge an analyst already has before starting a job.
- **Joining.** What they go through and learn when they enter a new business or company.

## Three layers of knowledge

For someone to go from zero to finishing an analysis like this, knowledge comes from three places:

1. **What the skill ships with.** General facts and methods, plus scripts and checks.
2. **What a person must provide.** Data, the meaning and definitions of each column, the business world, and who is responsible.
3. **What grows with use.** Corrections, rules and regression checks, written into the workspace of this company or business over time. Tying question choice, scoring and further improvement into a loop is still planned.

**Onboarding, not a fourth analysis stage:** **Hand over tables** (`init` + `confirm`: name tables, link tables, name fields, build metrics) → **Q&A probe** (`explore`: probing questions, slice families, one hypothesis card, industry options mid-probe) → **Confirm the map** (`confirm-card` with `card: approve_direction`: **one confirmation for direction**, not for every inferred line; industry packs apply only after the user selects an industry; unset = no pack). Nothing is written until the person confirms at each gate.

**Six solving steps, per question.** Clarify the question, Data health check, Break it down (this step uses the Confirm the map network as a **high-priority route, not a boundary**), Reality check, Actions & owners, Report.

**Two hard rules.** Scripts compute every number; the AI explains and proposes, never invents arithmetic. Column names are not definitions: Q&A probe may draft hypotheses on the card as `inferred` / `proposed`; they do not become metrics, filters or thresholds until the user confirms in Confirm the map (`ACCEPT_ALL_CONFIRMS=false` is locked: approving the whole card still only confirms direction).

**Outside the network.** On explored workspaces each run checks single columns the route did not cut, records residual sets A–E, and always includes “Checked outside the network”. The headline and conclusion name only in-network cuts; outside numbers stay labelled “outside the network, definitions unverified”.

**Four loops.** Back to Clarify the question (partial), correction, ask when needed (partial), and documents to confirm. The partial ones are skill rules that no script enforces.

**Self-evolution.** Auto-selecting questions, scoring, and improving is still planned. The architecture is explained on the [project site](https://weigezi.github.io/analyst-in-a-box/en/).

**Status marks.** *Present*: documented, and a script does it or checks it. *Partial*: only in part, or a skill rule that no script enforces. *Planned*: not in the repository yet. *Unverified*: no matching account found. Tags: Script, AI, Person say who does the step.

## Why we think this can work

**These are reasons in the design, not effects that have already been shown.** The four points below are a draft.

- **Scripts compute.** Every number in the report is computed by a script. The skill tells the AI not to do the arithmetic itself; there is currently no check that verifies this.
- **Parts add up.** The parts of a breakdown add up to the total change; if they do not, the report is blocked.
- **Causes are sourced.** Every cause is a record with a source; a place without a cause is flagged.
- **Corrections leave checks.** When a person makes a correction, a regression check is written, so a later run can tell whether what it was taught is still there.


<a id="install"></a>
## Install

You need:

- An AI tool that can load Agent Skills (a folder with a `SKILL.md`) and can use a terminal;
- Python 3.10 or later. If `pandas`, `pyyaml` or `openpyxl` is missing, the AI tool will install it; reading DuckDB files also needs `duckdb`.

Install:

```bash
npx skills add weigezi/analyst-in-a-box
```

If you do not have `npx`, copy the `skills/analyst-in-a-box/` folder into your AI tool's skills directory.

For the first use, give the AI tool the path to an orders table (CSV, Excel, SQLite or DuckDB, with at least one date column and one amount column) and ask:

> Here is our orders table (path). Why did revenue fall last week?

It will ask what each column is, and will stop to ask when it is unsure whether a column can be added up. After you answer, it gives a first report in the same conversation, and leaves a metric tree, a business world description and correction records in the workspace.

To try it without your own data, clone the repository and give the AI tool `demo/public/data/invoices.csv.gz` (invoices from a UK online shop, 2010–2011, UCI Online Retail, CC BY 4.0), and ask: "Why did revenue change in the week of 3 October 2011?"

From the terminal:

```bash
python3 skills/analyst-in-a-box/scripts/aib_cli.py init your-data.csv --workspace ./aib-workspace
```

If the default `python3` is older than 3.10 (macOS ships 3.9), run this from `skills/analyst-in-a-box/`: `uv run --python 3.10 --with-requirements scripts/requirements.txt python scripts/aib_cli.py ...`.

## Reproduce

The repository tests and the demo site need Python 3.11 or later, run with [uv](https://docs.astral.sh/uv/):

```bash
git clone --depth 1 https://github.com/weigezi/analyst-in-a-box
cd analyst-in-a-box
uv run --frozen pytest -q
```

`--frozen` leaves `uv.lock` unchanged.

To reproduce only the evaluation files and see the summary lines:

```bash
uv run --frozen pytest -q -s tests/test_demo_store.py tests/test_adversarial.py tests/test_heldout.py tests/test_public.py
```

When the tests pass, the terminal prints how many held-out seeds (seeds the rules were not tuned on) found the planted causes, and the false-alarm and miss rates on the trap cases. The current tests record: six untuned seeds, five questions each, all 30 planted causes found; 15 trap cases, 0 false alarms and 0 misses.

Delivery check `base_has_data` means a comparison window itself is empty (no rows, or a ratio denominator of 0). It always checks current and base; with `previous: true`, also the previous period and that period’s base. When both current and base are empty, the lead names both. A single dimension that cannot be cut is `cut_errors` instead (shown as skipped when the base window is empty), so the report does not claim the whole base is empty when appendix tables still show base values. Empty-window reports keep the data-quality sentence (for example monthly source vs weekly window) in the body.

Files for each evaluation:

| What is tested | Files | Notes |
|---|---|---|
| Five planted-cause questions on the demo shop | `demo/store/planted.yaml`, `demo/store/answer_key.py`, `tests/test_demo_store.py` | Data is generated by `demo/store/generate.py` (seed 20261030) |
| Held-out seeds (not used for tuning; they check that the rules do not only hold on the shop they were tuned on) | `tests/test_heldout.py` | Seeds 101–106, six shops regenerated, the five questions re-run |
| 15 trap cases | `tests/test_adversarial.py`, `tests/synth.py` | 12 with no planted cause, 3 with one |
| Public data | `tests/test_public.py`, `demo/public/` | Checks that a run completes and the report passes its own checks; there is no answer key |

Build the demo site from live run results:

```bash
uv run --frozen python site/build.py
```

After changing the demo site, also run `node tools/browser-check/check.mjs` and `node tools/design-check/run.mjs`. To check that Chinese and English documents have matching sections: `uv run --frozen python tools/bilingual_check.py`.

## Licence

Code and documentation are released under Apache-2.0; see [`LICENSE`](LICENSE). The data under `demo/public/` comes from UCI Online Retail (Chen, D. (2015), https://doi.org/10.24432/C5BW33) and keeps its own licence, CC BY 4.0. The preparation steps and attribution are in `demo/public/README.md`.

## Boundaries

- This project only does business analysis, answering why a number moved and who should act next. The decision log says it does not do A/B experiments.
- It does not train or fine-tune a model. Knowledge lives in the user's own workspace (`world.yaml`, `model.yaml`, `rules.yaml`, `corrections.jsonl`, `regressions/`), as files the user can read and edit.
- It has only been tested on program-generated demo data and one public dataset. Nobody outside the project has tried it on their own business yet. The public dataset has no answer key, so it shows that real data can be loaded and that a report can pass the built-in checks, not that the answer is right.
- Quiet periods are not cost-free: in 300 weeks of pure noise, revenue was still broken down as if one group stood out in 15 weeks (5.0%), and average order value in 7 weeks (2.3%).
- What counts as one group standing out, and what counts as unusual, is for the user to decide. On a first run with no actions or owners registered, the report only lists the slices that carry the change; it does not invent an owner. The workspace formed in the intake demo has 0 actions.
- **Ratio metrics built automatically (average order value, conversion rate, margin) have status `proposed` with a `status_reason` until a person confirms them.** The reason says whether the grain is compatible, unknown, or problematic (e.g. denominator from a downstream detail table).
- Scripts run on your computer, and your AI tool will read what they print. Confirm you accept that before you give a third-party AI tool real business data.
