"""Answering conversion_denominator=none must not fall back to a records column.

When visits and records both exist and the user explicitly skips conversion,
build_metrics must not copy records into the visits slot. Neutral invented
tables only; no employer data.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import draft, intake


def _write_tables(folder: Path, frames: dict[str, pd.DataFrame]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, df in frames.items():
        df.to_csv(folder / f"{name}.csv", index=False)
    return folder


def _base_answers(**extra):
    a = {
        "date_column": "day",
        "order_id": "order_id",
        "template": "orders",
        "dimensions": [],
        "north_star": "amount",
        "single_point_share": 0.5,
        "reversal_column": "none",
        "unit_price": "none",
        "sum_columns": [],
    }
    a.update(extra)
    return a


def _confirm(ws, answers, confirm_fn=None):
    """confirm, answering agg: follow-ups so the denominator question can surface."""
    fn = confirm_fn or intake.confirm
    ans = dict(answers)
    for _ in range(8):
        try:
            return fn(ws, ans)
        except intake.NeedsAnswers as need:
            only_agg = all(i.startswith("agg:") for i in need.ids)
            if only_agg:
                for qid in need.ids:
                    ans[qid] = "additive"
                continue
            raise
    raise AssertionError("too many agg follow-ups")


def _daily(n=60, **cols):
    data = {
        "day": pd.date_range("2024-01-01", periods=n),
        "order_id": range(1, n + 1),
        "amount": [12.5 + (i % 7) for i in range(n)],
    }
    data.update(cols)
    return pd.DataFrame(data)


def _load_model(ws: Path) -> dict:
    return yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))


def _assert_no_conversion(model: dict) -> None:
    assert "conversion" not in model["metrics"]
    assert not any(
        "conversion" in (ident.get("id") or "") or "conversion" in (ident.get("factors") or [])
        for ident in model.get("identities") or []
    )


def _assert_reask(need) -> None:
    assert need.value.ids == ["conversion_denominator"]
    assert not any(i == "TypeError" for i in need.value.ids)


def _draft_base(**roles):
    ans = {
        "date_column": "day",
        "order_id": "order_id",
        "template": "orders",
        "north_star": "amount",
        "dimensions": [],
        "single_point_share": 0.5,
        "role:order_id": "skip",
        "role:amount": "amount",
    }
    ans.update(roles)
    return ans


# --------------------------------------------------------------------------- intake.confirm: visits + records, answer none


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_intake_dual_visits_and_records_none_skips_conversion(tmp_path, lang):
    tables = _write_tables(tmp_path / "tables", {
        "orders": _daily(
            web_visits=[700 + (i % 5) * 9 for i in range(60)],
            app_visits=[500 + (i % 4) * 7 for i in range(60)],
            records=[40 + (i % 3) for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang=lang)
    base = _base_answers(
        measure_columns=["amount", "web_visits", "app_visits", "records"],
        measure_roles={
            "amount": "amount",
            "web_visits": "visits",
            "app_visits": "visits",
            "records": "records",
        },
    )
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, base)
    _assert_reask(need)
    _confirm(ws, {**base, "conversion_denominator": "none"})
    model = _load_model(ws)
    _assert_no_conversion(model)
    assert "web_visits" in model["metrics"] and "app_visits" in model["metrics"]
    assert "records" in model["metrics"]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_intake_clicks_only_and_records_none_skips_conversion(tmp_path, lang):
    tables = _write_tables(tmp_path / "tables", {
        "orders": _daily(
            clicks=[200 + (i % 4) * 3 for i in range(60)],
            records=[40 + (i % 3) for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang=lang)
    base = _base_answers(
        measure_columns=["amount", "clicks", "records"],
        measure_roles={"amount": "amount", "clicks": "visits", "records": "records"},
    )
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, base)
    _assert_reask(need)
    _confirm(ws, {**base, "conversion_denominator": "none"})
    model = _load_model(ws)
    _assert_no_conversion(model)
    assert "clicks" in model["metrics"] and "records" in model["metrics"]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_intake_cross_table_same_name_and_records_none_skips_conversion(tmp_path, lang):
    n = 40
    tables = _write_tables(tmp_path / "tables", {
        "orders": pd.DataFrame({
            "day": pd.date_range("2024-01-01", periods=n),
            "order_id": range(1, n + 1),
            "amount": [15.0 + (i % 5) for i in range(n)],
            "channel": (["web", "app"] * (n // 2)),
            "visits": [10 + (i % 3) for i in range(n)],
        }),
        "traffic": pd.DataFrame({
            "day": pd.date_range("2024-01-01", periods=n),
            "channel": (["web", "app"] * (n // 2)),
            "visits": [900 + (i % 6) * 8 for i in range(n)],
            "records": [50 + (i % 4) for i in range(n)],
        }),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang=lang, main="orders")
    base = _base_answers(
        main_table="orders",
        date_column="day",
        measure_columns=["amount", "visits"],
        measure_roles={"amount": "amount", "visits": "visits"},
        dimensions=["channel"],
        **{
            "kind:traffic": "business",
            "link:orders.channel>traffic.channel": "yes",
            "role:traffic.visits": "visits",
            "role:traffic.records": "records",
        },
    )
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, base)
    _assert_reask(need)
    _confirm(ws, {**base, "conversion_denominator": "none"})
    model = _load_model(ws)
    _assert_no_conversion(model)
    assert any(mid.endswith("visits") or mid == "visits" for mid in model["metrics"])
    assert any(mid.endswith("records") or mid == "records" for mid in model["metrics"])


# --------------------------------------------------------------------------- draft.confirm: visits + records, answer none


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_draft_dual_visits_and_records_none_skips_conversion(tmp_path, lang):
    data = tmp_path / "orders.csv"
    _daily(
        web_visits=[700 + (i % 5) * 9 for i in range(60)],
        app_visits=[500 + (i % 4) * 7 for i in range(60)],
        records=[40 + (i % 3) for i in range(60)],
    ).to_csv(data, index=False)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang=lang)
    base = _draft_base(**{
        "role:web_visits": "visits",
        "role:app_visits": "visits",
        "role:records": "records",
    })
    with pytest.raises(intake.NeedsAnswers) as need:
        draft.confirm(ws, base)
    _assert_reask(need)
    draft.confirm(ws, {**base, "conversion_denominator": "none"})
    model = _load_model(ws)
    _assert_no_conversion(model)
    assert "web_visits" in model["metrics"] and "app_visits" in model["metrics"]
    assert "records" in model["metrics"]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_draft_clicks_only_and_records_none_skips_conversion(tmp_path, lang):
    data = tmp_path / "orders.csv"
    _daily(
        clicks=[200 + (i % 4) * 3 for i in range(60)],
        records=[40 + (i % 3) for i in range(60)],
    ).to_csv(data, index=False)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang=lang)
    base = _draft_base(**{"role:clicks": "visits", "role:records": "records"})
    with pytest.raises(intake.NeedsAnswers) as need:
        draft.confirm(ws, base)
    _assert_reask(need)
    draft.confirm(ws, {**base, "conversion_denominator": "none"})
    model = _load_model(ws)
    _assert_no_conversion(model)
    assert "clicks" in model["metrics"] and "records" in model["metrics"]


# --------------------------------------------------------------------------- counterexample: no visits, records still stand in


def test_intake_records_as_visits_unchanged_without_visits_and_without_none(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "orders": pd.DataFrame({
            "day": pd.date_range("2024-01-01", periods=40),
            "order_id": range(1, 41),
            "amount": [20.0 + i for i in range(40)],
            "channel": (["web", "app"] * 20),
        }),
        "events": pd.DataFrame({
            "day": pd.date_range("2024-01-01", periods=40),
            "channel": (["web", "app"] * 20),
            "event_key": range(1000, 1040),
        }),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en", main="orders")
    _confirm(ws, _base_answers(
        main_table="orders",
        date_column="day",
        measure_columns=["amount"],
        measure_roles={"amount": "amount"},
        dimensions=["channel"],
        **{"kind:events": "business", "link:orders.channel>events.channel": "yes",
           "role:events.event_key": "records", "agg:events.event_key": "distinct_count"},
    ))
    model = _load_model(ws)
    assert "conversion" in model["metrics"]
    assert model["metrics"]["conversion"]["denominator"] == "event_key"
    assert "conversion_denominator" not in {
        q["id"] for q in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]
    }


def test_draft_records_as_visits_unchanged_without_visits_and_without_none(tmp_path):
    data = tmp_path / "orders.csv"
    _daily(records=[40 + (i % 3) for i in range(60)]).to_csv(data, index=False)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang="en")
    draft.confirm(ws, _draft_base(**{"role:records": "records"}))
    model = _load_model(ws)
    assert "conversion" in model["metrics"]
    assert model["metrics"]["conversion"]["denominator"] == "records"


# --------------------------------------------------------------------------- non-string answers re-ask, no TypeError


@pytest.mark.parametrize("bad", [["none"], {"value": "none"}])
def test_intake_non_string_conversion_answer_reasks(tmp_path, bad):
    tables = _write_tables(tmp_path / "tables", {
        "orders": _daily(
            web_visits=[700 + (i % 5) * 9 for i in range(60)],
            app_visits=[500 + (i % 4) * 7 for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    base = _base_answers(
        measure_columns=["amount", "web_visits", "app_visits"],
        measure_roles={"amount": "amount", "web_visits": "visits", "app_visits": "visits"},
    )
    with pytest.raises(intake.NeedsAnswers):
        _confirm(ws, base)
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, {**base, "conversion_denominator": bad})
    _assert_reask(need)
    assert not (ws / "model.yaml").exists()


@pytest.mark.parametrize("bad", [["none"], {"value": "none"}])
def test_draft_non_string_conversion_answer_reasks(tmp_path, bad):
    data = tmp_path / "orders.csv"
    _daily(
        web_visits=[700 + (i % 5) * 9 for i in range(60)],
        app_visits=[500 + (i % 4) * 7 for i in range(60)],
    ).to_csv(data, index=False)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang="en")
    base = _draft_base(**{"role:web_visits": "visits", "role:app_visits": "visits"})
    with pytest.raises(intake.NeedsAnswers):
        draft.confirm(ws, base)
    with pytest.raises(intake.NeedsAnswers) as need:
        draft.confirm(ws, {**base, "conversion_denominator": bad})
    _assert_reask(need)
    assert not (ws / "model.yaml").exists()


# --------------------------------------------------------------------------- clicks_only English copy


def test_clicks_only_english_ask_has_no_custom_denominator_wording(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "orders": _daily(clicks=[200 + (i % 4) * 3 for i in range(60)]),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, _base_answers(
            measure_columns=["amount", "clicks"],
            measure_roles={"amount": "amount", "clicks": "visits"},
        ))
    q = need.value.questions[0]
    blob = " ".join(str(q.get(k, "")) for k in ("ask", "ask_en", "ask_zh")).lower()
    assert "custom denominator" not in blob
    stored = {x["id"]: x for x in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]}
    stored_blob = str(stored["conversion_denominator"]).lower()
    assert "custom denominator" not in stored_blob
    unit = draft.conversion_denominator_question(
        [{"metric_id": "clicks", "column": "clicks", "source": "orders", "total": 12000.0, "kind": "click"}],
        "en",
        reason="clicks_only",
    )
    unit_blob = (str(unit["ask"]) + " " + str(unit["ask_en"])).lower()
    assert "custom denominator" not in unit_blob
    assert "do not build conversion rate" in unit_blob
