# The knowledge page

[中文](network.zh.md)

`network` turns a workspace into one HTML page, `knowledge.html`: the **structure layer**. Around the moving
business knowledge graph it shows where the workspace came from (formation counts), measure additivity, cut-order
and rule-parameter counts, world-entry counts, corrections/regressions (file counts only), and definition hashes.
The graph itself still has two parts, the metric tree and the business world description. The page reads the
workspace files and draws what is in them. It adds no node and no claim.

Each `confirm` round (including when more answers are needed, exit code 3) also writes `intake.html`: answered vs
pending questions from `draft.json` and the current answers. The four yaml files are written only on the successful
round; until then the intake page is a draft-only view.

Contents: 1 Command · 2 What is drawn · 3 Source and status, as stored · 4 Using the page · 5 Limits

## 1. Command

```
python scripts/aib_cli.py network --workspace <dir> [--lang zh|en] [--out FILE]
```

Writes `<dir>/knowledge.html` and prints how many cards and links each view has. `--lang` defaults to the workspace
language. The file is self-contained: inline style, script and data, no network, no web fonts. It opens from `file://`.
Run it again after the workspace changes; the page is rebuilt from the YAML and never edited by hand.

## 2. What is drawn

| View | Cards | Links |
|---|---|---|
| Metric tree | every metric (the north star first), and every dimension named in a cut order | formulas (`identities`: a left metric to each factor, with × or ÷), always visible; cut order (`priorities`: a metric to a dimension, numbered), shown only for the card that is hovered, focused or tapped |
| Business world description | entities, mechanisms, events, actions | `relations` between entities; each mechanism, event and action to the entities it names |

Events are pulled toward a date axis by their start date. Dimensions a metric can be cut by but that have no recorded
order are listed in the detail panel, not drawn.

## 3. Source and status, as stored

The page shows the `source` and `status` of each record as they are written. It sorts nothing into tiers, ranks nothing, and has no legend, no badge and no switch that hides records.

- A card or link shows the record's own `source.kind` and `status` in the panel, with the quoted sentence and date when the record has them. A field that is empty shows "not filled in".
- The knowledge panel counts records by their `status` value exactly as written, one group per distinct value, and a separate count for records with no `status`. No value is merged into another and no list of "known" values is used.
- Additive fields such as `confidence`, `check`, `edge`, `origin` and `numbers_resolved` are shown as fields; they do not change how a record is shown.
- The structure layer's metric table shows each metric's own `source` and `status` as stored; an empty field shows "not filled in". Nothing is inherited from the formulas it appears in.
- Which records to trust, confirm or ask about is for the AI reading the page to judge; the page does not pre-judge it.

How onboarding (入职 E0–E2) items are stored:

| What the item is | `source.kind` | `status` |
|---|---|---|
| An exploration item the AI proposed, untouched | `inferred` | `proposed` |
| Same item, the user confirmed or edited it | `user` (with quote) | `confirmed` |
| An unanswered threshold or choice | `default` | `proposed` |
| An outside-network candidate or a finding, not yet answered | `inferred` | `proposed` |
| Same, the user confirmed it | `user` (with quote) | `confirmed` |
| Anything retired | any | `retired` |
| An exploration item that failed its data check | `inferred` | `retired` (failed `check` kept) |

`ACCEPT_ALL_CONFIRMS` is false: passing the whole hypothesis card only confirms direction; items the user did not edit or individually tick stay `inferred` / `default`. A `bulk_accept` answer (when the user asked to accept all suggestions) is stored the same way. The visible check is a count: the report footer and `intake.html` show **matches suggestion N / chosen by hand M** over questions that have a suggested answer (N = `bulk_accept` or answer equals the suggestion; M = the rest). `_via` is never listed as an extra answer on the intake page.

A demo workspace's settings are stored with `source.kind` `demo_setting`, on purpose, until a person confirms them; the page shows that value as written.

## 4. Using the page

- Drag a card to move it; the layout warms up for a moment and settles again. Drag the background to pan, wheel or pinch to zoom.
- Click a card or a link, or Tab to a card and press Enter: the panel shows the label, kind, source (with the quote and
  date when the record has them), status, and "what data would refute it" when `refuted_by` is set.
- Hovering or focusing a card dims everything except its neighbours. In the metric tree this is also how the cut links appear; they are hidden otherwise, so the formula tree reads cleanly. The panel lists the cut order ("1 Region, 2 Channel") for a metric, and for a dimension the metrics it cuts with its position in each. Esc closes the panel.
- With `prefers-reduced-motion` the settled layout is drawn at once.

## 5. Limits

The page shows the records as they are. It does not check them against the data; use `check` for that. Long sentences
are cut to two lines on the card and shown whole in the panel.
