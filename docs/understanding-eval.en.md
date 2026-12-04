# Understanding evaluation (C7)

[中文](understanding-eval.zh.md)

Synthetic tables under `tests/fixtures/understanding/` exercise onboarding (入职) E0–E2 end to end: intake, E1 explore, E2 approve direction, then one analysis run. The fixtures are **not** about any real business; they exist only to score whether the product recognises shape, gates runs, scans outside the network, and splits residual sets honestly.

## What it measures

Per frozen table the evaluation records:

- **Relations judged** — inferred `same` / other relation kinds are checked on the CSV; failures are **retired** with a `check` code.
- **Key / grain** — when the card claims a unique key but duplicates exist, `grain_suspect` is set on exploration.
- **Must-answer vs unknown** — counts of ranked must-answer items still default or unanswered after explore.
- **Planted outside column** — the dimension named in `expected.yaml` appears in `outside_network.top`; share of change for the planted value is compared to the fixture (via the same scan candidate logic as P2).
- **Residual** — with a fixed drill order aligned to `layer0_dimension`, sets A–C, closure, and ΔT must match the generator; some tables relax D/E/d when the scan top-1 outside cell is not the planted cell.
- **Mix tables** (5, 7, 10) — composition of the layer-0 cut shifts between base and current windows.
- **Report** — English report includes “Checked outside the network”; the conclusion does not headline the planted column.

## What it does not measure

- Pass/fail thresholds for production readiness (the CLI prints counts only).
- Real-user edit rate or wrong-lock rate (placeholders in `tools/eval_understanding.py` for hand-recorded studies).
- Whether causes in P3 are narratively correct.
- Multi-column outside pairs (deferred in C4).

## Running

```bash
uv run --frozen python -m pytest tests/test_understanding_eval.py
uv run --frozen python tools/eval_understanding.py
```

Legacy golden workspaces (no E1/E2) are still checked separately via `tests/test_legacy_equivalence.py`.