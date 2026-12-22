"""Old workspaces keep init/confirm/report text; new-route confirm points at free learning and answering.

Neutral tables only: orders with day, region, amount.
"""

from __future__ import annotations

import json
from pathlib import Path

from aib import cli

OLD_INIT_NEXT_EN = (
    "ask every question as multiple choice (show the suggested answer and its evidence), then run confirm; "
    "run explore --workspace <dir> --file exploration.yaml [--depth full|minimal], then confirm-card for E2"
)
OLD_INIT_NEXT_ZH = (
    "ask every question as multiple choice (show the suggested answer and its evidence), then run confirm; "
    "运行 explore --workspace <目录> --file exploration.yaml [--depth full|minimal]；再 confirm-card 完成 E2"
)
OLD_CONFIRM_NEXT_EN = (
    "run explore --workspace <dir> --file exploration.yaml [--depth full|minimal], then confirm-card for E2"
)
OLD_FIRST_CONFIRM_NEXT = (
    "ask these questions as multiple choice, add the answers to the same answers file, then run confirm again"
)

# Captured on main 3908b8f for this fictional table. The definitions-version line hashes
# yaml that stores today's date, so that one line is compared after stripping.
OLD_REPORT_EN = """# Amount 2026-10-01~2026-10-07

## Conclusion

**Data note**: the largest 5 invoices total 120.00 now and 115.00 in the base; the period moved little, so their amount ÷ change (1200.0%) is only a reference — not how much they contributed. This changes how to read these numbers.

**Amount** (2026-10-01~2026-10-07 vs 2026-09-01~2026-09-07) was up 10 on the base (+4.2%, 240.00 → 250.00).

This is a general change. Of the net change, east +50%, west +50%; residual 0% remains.

This is a general change: no explanation cell clears contribution, excess multiple, and share change together. Distribution and residual are shown; no main cause is invented.
Distribution: east +5.00, west +5.00.
Residual (0 groups not listed separately): +0.00 (0.0% of movement).

Ruled out: the cut by Region (not drilled: the largest group carries 50.0% of all movement, but did not pass every test for a single point).

## Is it unusual?

Not enough history (0 periods) to say whether this period is unusual.

## Breakdown

### 1. Region

| Segment | Base | Current | Change | Share of net change |
|---|---|---|---|---|
| east | 85.00 | 90.00 | +5.00 | 50.0% |
| west | 155.00 | 160.00 | +5.00 | 50.0% |

The top group is too small to name (7 rows, threshold 30).

**What led**: general change: no explanation cell cleared contribution, excess multiple, and share change; the single-point threshold is not used to name a main cause.

![Region](charts/cut1.en.svg)

![From base to current](charts/waterfall.en.svg)

![Day by day](charts/daily.en.svg)

**Per-dimension details (not the main conclusion)**

![Region](charts/waterfall_detail_0.en.svg)

## Why

The top group is too small to name (7 rows, threshold 30).

## What this report did not check

- Used: the sum of `amount` in `orders` (dated by `day`).
- The number is those columns taken as they are, so it is gross unless the column itself or a removal rule below already leaves refunds and returns out. The numbers come only from the tables listed above.
- Cut by: Region (`region`).
- No rule removes cancelled or reversed rows, so any such rows are counted in every number.
- No blank values in the cut columns (`region`).
- No outside event (a campaign, a holiday, a price change) was checked against this change.
- No market or peer figures were compared.
- 11 pre-delivery checks ran; none failed. Data notes raised: 1.

## Who should act

No actions recorded yet.

## Appendix: what this run used

- Rules that fired: `qualify.unusual` row 2 → verdict=within usual range; `qualify.market` row 2 → verdict=no market data; `stop.cut` row 1 → action=stop, reason=top_group_too_small
- Pre-delivery checks: The workspace settings load without contradictions pass; Data quality pass; Both periods compared on equal footing pass; The base period has data pass; Every cut by dimension can be computed pass; Every term of the formula can be computed pass; Part-over-whole ratios stay within [0, 1] pass; The groups add up to the total pass; Every breakdown adds up to the total change pass; The shares of each breakdown add up to 100% pass; The main chart steps add up to the net change pass
- Evidence checks (do not stop the report): Every place the change sits either has a cause or is flagged as not having one pass; Every cited cause can explain this change pass; Outside events are not stated as fact pass; Every decision to go on or stop followed rules written down beforehand pass
Hypothesis card: no onboarding exploration; the analysis skipped the direction check in Confirm the map.
matches suggestion 3 / chosen by hand 0
"""


def _invoke(capsys, *argv):
    try:
        rc = cli.main(list(argv))
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1
    cap = capsys.readouterr()
    payload = json.loads(cap.out) if cap.out.strip() else None
    return rc, payload, cap.err


def _write_orders(path: Path) -> Path:
    amounts = [10, 20, 10, 20, 15, 25, 15, 25]
    lines = ["day,region,amount"]
    i = 0
    for month, days in (("2026-09", range(1, 15)), ("2026-10", range(1, 15))):
        for day in days:
            for region in ("east", "west"):
                lines.append(f"{month}-{day:02d},{region},{amounts[i % len(amounts)]}")
                i += 1
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


ANSWERS_FIRST = {
    "main_table": "orders",
    "date_column": "day",
    "measure_columns": ["amount"],
    "north_star": "amount",
    "dimensions": ["region"],
    "single_point_share": 0.5,
    "reversal_column": "none",
}
ANSWERS_FULL = {**ANSWERS_FIRST, "measure_roles": {"amount": "amount"}}


def _strip_definition_hashes(text: str) -> str:
    lines = [ln for ln in text.splitlines() if not ln.startswith("- Definitions version:")]
    return "\n".join(lines).rstrip() + "\n"


def _new_route_next_ok(text: str) -> bool:
    low = text.lower()
    zh = ("自由学习" in text and "直接答题" in text)
    en = (("free" in low and "learn" in low) and ("answer" in low or "question" in low))
    return zh or en


def test_old_init_without_flag_does_not_write_marker_and_keeps_next(tmp_path, capsys):
    data = _write_orders(tmp_path / "orders.csv")
    ws = tmp_path / "ws"
    rc, payload, err = _invoke(capsys, "init", str(data), "--workspace", str(ws), "--lang", "en")
    assert rc == 0, err
    assert payload["next"] == OLD_INIT_NEXT_EN
    assert not (ws / "new_route.json").exists()
    rc, payload, err = _invoke(capsys, "init", str(data), "--workspace", str(tmp_path / "wszh"), "--lang", "zh")
    assert rc == 0, err
    assert payload["next"] == OLD_INIT_NEXT_ZH


def test_old_first_confirm_and_success_confirm_keep_next(tmp_path, capsys):
    data = _write_orders(tmp_path / "orders.csv")
    ws = tmp_path / "ws"
    rc, _, err = _invoke(capsys, "init", str(data), "--workspace", str(ws), "--lang", "en")
    assert rc == 0, err
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps(ANSWERS_FIRST), encoding="utf-8")
    rc, first, err = _invoke(capsys, "confirm", "--workspace", str(ws), "--answers", str(answers))
    assert rc == 3, err
    assert first["next"] == OLD_FIRST_CONFIRM_NEXT
    answers.write_text(json.dumps(ANSWERS_FULL), encoding="utf-8")
    rc, done, err = _invoke(capsys, "confirm", "--workspace", str(ws), "--answers", str(answers))
    assert rc == 0, err
    assert done["next"] == OLD_CONFIRM_NEXT_EN
    assert not (ws / "new_route.json").exists()


def test_old_workspace_same_question_report_matches_baseline(tmp_path, capsys):
    data = _write_orders(tmp_path / "orders.csv")
    ws = tmp_path / "ws"
    rc, _, err = _invoke(capsys, "init", str(data), "--workspace", str(ws), "--lang", "en")
    assert rc == 0, err
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps(ANSWERS_FULL), encoding="utf-8")
    # first confirm asks measure_roles; second writes the workspace
    rc, first, err = _invoke(capsys, "confirm", "--workspace", str(ws), "--answers",
                             str(_write_answers(tmp_path / "a1.json", ANSWERS_FIRST)))
    assert rc == 3, err
    rc, done, err = _invoke(capsys, "confirm", "--workspace", str(ws), "--answers", str(answers))
    assert rc == 0, err
    out = tmp_path / "run"
    rc, ran, err = _invoke(
        capsys, "run", "--workspace", str(ws), "--metric", "amount",
        "--current", "2026-10-01", "2026-10-07", "--base", "2026-09-01", "2026-09-07",
        "--out", str(out),
    )
    assert rc == 0, err
    report = (out / "report.en.md").read_text(encoding="utf-8")
    assert _strip_definition_hashes(report) == OLD_REPORT_EN
    assert ran["blocked"] is False


def _write_answers(path: Path, obj: dict) -> Path:
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def test_new_route_init_next_points_to_free_learning_and_answering(tmp_path, capsys):
    data = _write_orders(tmp_path / "orders.csv")
    ws = tmp_path / "ws"
    rc, payload, err = _invoke(
        capsys, "init", str(data), "--workspace", str(ws), "--lang", "zh", "--new-route"
    )
    assert rc == 0, err
    assert (ws / "new_route.json").exists()
    assert _new_route_next_ok(payload["next"])
    assert "explore --workspace" not in payload["next"]


def test_new_route_confirm_next_points_to_free_learning_and_answering(tmp_path, capsys):
    data = _write_orders(tmp_path / "orders.csv")
    ws = tmp_path / "ws"
    rc, _, err = _invoke(
        capsys, "init", str(data), "--workspace", str(ws), "--lang", "zh", "--new-route"
    )
    assert rc == 0, err
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps(ANSWERS_FIRST), encoding="utf-8")
    rc, first, err = _invoke(capsys, "confirm", "--workspace", str(ws), "--answers", str(answers))
    assert rc == 3, err
    answers.write_text(json.dumps(ANSWERS_FULL), encoding="utf-8")
    rc, done, err = _invoke(capsys, "confirm", "--workspace", str(ws), "--answers", str(answers))
    assert rc == 0, err
    assert _new_route_next_ok(done["next"])
    assert "explore --workspace" not in done["next"]
