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

Contents: 1 Command · 2 What is drawn · 3 Trust tiers · 4 Using the page · 5 Limits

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

## 3. Trust tiers

The tier of a card or link comes only from `source.kind` and `status` of its own record.
There is one trust scale. Additive fields such as `confidence`, `check`, `edge`, `origin` and
`numbers_resolved` do not change a tier.

| Tier | Rule | Look |
|---|---|---|
| Fact | `source.kind` is `user`, `system_record`, `data` or `formula`, and `status` is `confirmed` | solid outline, blue fill, tick |
| To confirm | `status` is `proposed`, or `source.kind` is `document` or `default` | dashed outline, "to confirm" badge, the quoted sentence in the panel |
| AI inference | `source.kind` is `general_knowledge`, `demo_setting` or `inferred` | dotted outline, light fill, "inference" badge |
| Retired | `status` is `retired` (wins over the others) | grey, struck through |
| No source recorded | a metric that no formula record names; there is no claim for a person to confirm | neutral grey dash-dot outline, "no source" badge |

How new onboarding (入职 E0–E2) items land in those tiers:

| What the item is | `source.kind` | `status` | Tier |
|---|---|---|---|
| An exploration item the AI proposed, untouched | `inferred` | `proposed` | AI inference |
| Same item, the user confirmed or edited it | `user` (with quote) | `confirmed` | fact |
| An unanswered threshold or choice | `default` | `proposed` | to confirm |
| An outside-network candidate or a finding, not yet answered | `inferred` | `proposed` | AI inference |
| Same, the user confirmed it | `user` (with quote) | `confirmed` | fact |
| Anything retired | any | `retired` | retired |
| An exploration item that failed its data check | `inferred` | `retired` (failed `check` kept) | retired |

Inference stays inference even when marked `confirmed` (that sentence is about records whose kind is still an inference kind). A record with no usable source is shown as "to confirm", never
as a fact. A metric has no source of its own: it takes the weakest tier of the formulas it appears in, and says so. A metric that appears in no formula is "no source recorded": the model uses it, but no record says where it came from.
A dimension takes the weakest tier of the cut orders that name it. The legend explains the tiers and a switch hides AI inference.

`ACCEPT_ALL_CONFIRMS` is false: passing the whole hypothesis card only confirms direction; items the user did not edit or individually tick stay `inferred` / `default`. A `bulk_accept` answer (when the user asked to accept all suggestions) is stored the same way. The visible check is a count: the report footer and `intake.html` show **matches suggestion N / chosen by hand M** over questions that have a suggested answer (N = `bulk_accept` or answer equals the suggestion; M = the rest). `_via` is never listed as an extra answer on the intake page.

A demo workspace's settings (`demo_setting`) are shown as AI inference on purpose, until a person confirms them.

## 4. Using the page

- Drag a card to move it; the layout warms up for a moment and settles again. Drag the background to pan, wheel or pinch to zoom.
- Click a card or a link, or Tab to a card and press Enter: the panel shows the label, kind, source (with the quote and
  date when the record has them), status, and "what data would refute it" when `refuted_by` is set.
- Hovering or focusing a card dims everything except its neighbours. In the metric tree this is also how the cut links appear; they are hidden otherwise, so the formula tree reads cleanly. The panel lists the cut order ("1 Region, 2 Channel") for a metric, and for a dimension the metrics it cuts with its position in each. Esc closes the panel.
- With `prefers-reduced-motion` the settled layout is drawn at once.

## 5. Limits

The page shows the records as they are. It does not check them against the data; use `check` for that. Long sentences
are cut to two lines on the card and shown whole in the panel.
