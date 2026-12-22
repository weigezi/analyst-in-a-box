# Continuous landing: research-first reading guide

[中文](landing.zh.md)

## Positioning

**Continuous landing** applies when the workspace already contains `landing.json`.
The workflow is: register materials read-only → research them in depth on your own →
ask people only with evidence in hand → write an open knowledge dossier with sources →
derive temporary run parameters per question.

Workspaces without landing.json keep the existing intake questionnaire flow
unchanged (see [intake.md](intake.md)). Do not mix the two paths.

## Workflow

1. **Register materials (read-only).** List warehouse tables, local samples, SQL files,
   and business documents in the workspace. Do not rewrite source files.
2. **Autonomous deep research.** Read for the five cognitive goals below. Write what
   you can settle from materials straight into the dossier, tagged with a source.
3. **Ask with evidence.** Only when materials are silent or conflict: ask one concrete
   question, attach workspace evidence, and do not re-ask items already confirmed.
4. **Write a sourced open knowledge dossier.** Prefer the recommended source labels
   in the hard guardrails; other spellings still go into the dossier and are shown.
5. **Per-question temporary run parameters.** For each analysis question, derive the
   metric, windows, cuts and filters from the dossier for that run only; do not treat
   them as a permanent single default for the whole workspace.
6. **Tiny unrelated secondary tables (reading advice).** A secondary table that is
   only a tiny sample and shares no intersection with the current core tables:
   record it under open and ask later when a related question arises — do not
   force-ask in the first round. If linked to a core table, or needed by the current
   analysis question, research as usual; must not skip all secondary tables
   wholesale. This is reading advice, not a hard always-skip rule.

## Five cognitive goals (research reading guide)

These are a **research reading guide**, **not a fixed questionnaire**. Whatever you can
read yourself goes into the dossier with a source. Ask a person only when you cannot
read it, or when materials conflict.

### 1. Table role and grain

What one row represents; primary keys and join keys; whether the table is a full
population or a sample. Prefer distinct-key counts over raw row counts.

### 2. Date conventions

Which date columns exist, what each means, coverage, and common habits in SQL and
reports. Do **not** force a single default date for the whole workspace.

### 3. Metric formulas

How business names map to columns and algorithms; numerators and denominators;
year-on-year or period comparison columns when present.

### 4. Common cut dimensions

Choose cuts by business meaning (channel, region, product family), not by a hard
cap on distinct value count alone.

### 5. Unusualness thresholds

Recover the scale of “unusual” from the user’s own words and from past reports.
Do not invent a threshold or force a blank “what counts as unusual?” survey item.

## Four ways to read materials

All examples below are **neutral and fictional**. Never paste real company table
names, column names or business jargon into this guide.

### 1. Warehouse tables (e.g. Hive)

Start with **metadata**, not a full-table export:

- table schema and headers;
- partition fields such as `dt=` / `p_date=` and whether they mean a snapshot or an
  incremental load;
- naming prefixes and suffixes such as `net_`, `_yoy`, `_cnt`;
- field comments and table descriptions.

Then check with a **small sample** and light aggregates: row counts, distinct keys,
enum distributions, cross-tabs, and same-family column contrasts. Do **not** rely on
dumping the whole table to scan it.

Fictional sketch: a Hive table `demo_fact_line` partitioned by `dt=`, with columns
`net_amount`, `amount_yoy`, `line_cnt` and comments that say what each measures.

### 2. Local sample tables (CSV / Excel)

- Judge table role and grain from keys and dates.
- Cross-check status and validity-flag distributions.
- Compare same-family numeric columns row by row where useful.
- Scan date columns for blanks and dirty string values such as `"null"`; record them
  as data pitfalls.
- Identify cut dimensions by business meaning, not by a value-count ceiling alone.

Fictional sketch: `sample_orders.csv` with `order_key`, `booked_at`, `ship_at`,
`status_code`, `is_valid`, `net_amount`, `list_amount`.

### 3. Historical SQL

- From `FROM` / `JOIN`: table relationships and join keys.
- From `WHERE`: filters that define the analysis population.
- From `SELECT`: metric aggregations and divisions.
- From `GROUP BY`: common dimensions and date habits.

Extract frequent patterns and note the **file path and line number** in the dossier.

Fictional sketch: a saved query that joins `demo_fact_line` to `demo_dim_channel`
on `channel_key`, filters `dt` ranges, and groups by `channel_name` and week of
`booked_at`.

### 4. Business documents and past reports

Read business terms and metric mappings, and the scale at which people call a move
unusual. Cross-check against table data and SQL. Collect **conflicts** (doc vs SQL,
SQL vs sample) as the evidence for later questions.

## Four hard guardrails

1. **Do not ask people what you can look up yourself.**
2. **Every question must attach workspace evidence**, and must not re-ask items
   already confirmed.
3. **Recommended source labels** (preferred wording, not a reject gate):
   `user_confirmed` (user confirmation + their exact words),
   `material` (material extraction + citation: file, table, line),
   `data_inferred` (data inference + marked “to confirm”).
   Other label spellings or older wordings still record into the dossier and present
   as usual — do not reject, drop, or block an entry only because it is not one of
   these three strings.
4. **Unconfirmed conventions must stay transparently marked** until a person confirms
   them.

## What this retires

For workspaces with `landing.json`, continuous landing **retires**:

- the fixed ~49-question intake checklist as the primary way in;
- opening by requiring the user to name the **main table** before any research;
- forcing a **single default date** for every later question.

Those rules remain part of the **legacy** intake path for workspaces without
`landing.json` (see [intake.md](intake.md)); they are simply not how continuous
landing starts.
